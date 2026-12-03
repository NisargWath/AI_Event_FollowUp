"""Generate, verify and store one follow-up email draft per conversation. Nothing is ever sent."""
import json
import logging

from pydantic import ValidationError

from ..errors import ApiError
from . import conversation_service, extraction_service, note_service
from .draft_builder import assemble_email, greeting_name, select_facts, template_paragraphs
from .draft_prompt import PROMPT_VERSION, SYSTEM_INSTRUCTION, build_user_prompt
from .draft_schema import DraftBody
from .draft_verifier import unsupported_terms, verify_body
from .gemini_client import (
    GeminiNotConfiguredError,
    GeminiRequestError,
    GeminiResponseError,
    GeminiTransientError,
)

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 2  # the first draft, plus one rewrite when it breaks a rule
PROTECTED_STATUSES = ("approved", "sent")
MODES = ("gemini", "template")


class DraftUnavailable(ApiError):
    """Gemini is rate limited or down. Nothing was stored; try again later."""


def _short(exc, limit: int = 200) -> str:
    return " ".join(str(exc).split())[:limit]


def _present(row) -> dict:
    return {
        "id": row["id"],
        "conversation_id": row["conversation_id"],
        "subject": row["subject"],
        "body": row["body"],
        "status": row["status"],
        "priority_score": row["priority_score"],
        "priority_reason": row["priority_reason"],
        "grounding": json.loads(row["grounding_json"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def get_draft(conn, conversation_id: int) -> dict:
    conversation_service.get_conversation(conn, conversation_id)  # 404 if the conversation is missing
    row = conn.execute(
        "SELECT * FROM followup_drafts WHERE conversation_id = ?", (conversation_id,)
    ).fetchone()
    if row is None:
        raise ApiError("This conversation has no draft yet.", 404)
    return _present(row)


def edit_draft(conn, conversation_id: int, subject: str, body: str, review_note: str) -> dict:
    """Update a draft and audit the human edit."""
    current = conn.execute(
        "SELECT * FROM followup_drafts WHERE conversation_id = ?",
        (conversation_id,),
    ).fetchone()

    if current is None:
        raise ApiError("This conversation has no draft yet.", 404)

    if current["status"] != "draft":
        raise ApiError(
            f"This draft is {current['status']} and cannot be edited.",
            409,
        )

    if not isinstance(subject, str) or not subject.strip():
        raise ApiError("A non-empty subject is required.")

    if not isinstance(body, str) or not body.strip():
        raise ApiError("A non-empty body is required.")

    if not isinstance(review_note, str) or not review_note.strip():
        raise ApiError("A review note is required.")

    old_value = {
        "subject": current["subject"],
        "body": current["body"],
    }
    new_value = {
        "subject": subject.strip(),
        "body": body.strip(),
    }

    with conn:
        conn.execute(
            """
            UPDATE followup_drafts
            SET subject = ?, body = ?,
                updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
            WHERE id = ? AND status = 'draft'
            """,
            (new_value["subject"], new_value["body"], current["id"]),
        )

        conn.execute(
            """
            INSERT INTO review_decisions (
                entity_type, entity_id, action, old_value, new_value, note
            )
            VALUES ('draft', ?, 'edit', ?, ?, ?)
            """,
            (
                current["id"],
                json.dumps(old_value),
                json.dumps(new_value),
                review_note.strip(),
            ),
        )

    return get_draft(conn, conversation_id)



def list_drafts(conn, event_id: int) -> list[dict]:
    note_service.get_event(conn, event_id)  # 404 if the event is missing
    rows = conn.execute(
        "SELECT d.* FROM followup_drafts d JOIN conversations c ON c.id = d.conversation_id "
        "WHERE c.event_id = ? ORDER BY d.conversation_id",
        (event_id,),
    ).fetchall()
    return [_present(row) for row in rows]


def _context(conn, conversation: dict) -> dict:
    event = note_service.get_event(conn, conversation["event_id"])
    contact = None
    if conversation["contact_id"] is not None:
        contact = conn.execute(
            "SELECT full_name, email FROM contacts WHERE id = ?", (conversation["contact_id"],)
        ).fetchone()
    written_name = None
    for note_id in conversation["facts"]["note_ids"]:
        record = extraction_service.latest_record(conn, note_id)
        name = (record["extraction"] or {}).get("person_name") if record else None
        if name:
            written_name = name
            break
    opportunities = []
    if conversation["account_id"] is not None:
        rows = conn.execute(
            "SELECT name, stage, product_interest, value_amount, currency, expected_close_date "
            "FROM opportunities WHERE account_id = ? ORDER BY id",
            (conversation["account_id"],),
        ).fetchall()
        opportunities = [dict(r) for r in rows]
    return {
        "event": event,
        "contact_name": contact["full_name"] if contact else None,
        "contact_email": contact["email"] if contact else None,
        "written_name": written_name,
        "opportunities": opportunities,
    }


def _write_body(selected: dict, event_name: str, gemini, mode: str):
    """Return (paragraphs, info). Gemini writes, code verifies, the template is the fallback."""
    if mode == "template" or not (selected["promises"] or selected["requests"]):
        return template_paragraphs(selected), {
            "method": "template", "attempts": 0, "first_attempt_violations": [], "final_violations": [],
        }

    attempts_log: list[list[str]] = []
    previous = None
    for _ in range(MAX_ATTEMPTS):
        try:
            raw = gemini.generate_json(
                SYSTEM_INSTRUCTION, build_user_prompt(selected, event_name, previous), DraftBody
            )
            body = DraftBody.model_validate_json(raw)
        except GeminiNotConfiguredError as exc:
            raise ApiError(str(exc), 503)
        except GeminiRequestError as exc:
            raise ApiError(f"Gemini rejected the request: {exc}", 502)
        except GeminiTransientError as exc:
            raise DraftUnavailable(str(exc), 502)
        except (GeminiResponseError, ValidationError) as exc:
            problems = [f"the response was not a valid draft: {_short(exc)}"]
        else:
            paragraphs = [p.model_dump() for p in body.paragraphs]
            problems = verify_body(paragraphs, selected, event_name)
            if not problems:
                return paragraphs, {
                    "method": "gemini", "attempts": len(attempts_log) + 1,
                    "first_attempt_violations": attempts_log[0] if attempts_log else [],
                    "final_violations": [],
                }
        attempts_log.append(problems)
        previous = problems

    logger.warning("Draft fell back to the template: %s", attempts_log[-1])
    return template_paragraphs(selected), {
        "method": "template_fallback", "attempts": MAX_ATTEMPTS,
        "first_attempt_violations": attempts_log[0], "final_violations": attempts_log[-1],
    }


def generate_draft(conn, conversation_id: int, gemini, mode: str = "gemini") -> dict:
    if mode not in MODES:
        raise ApiError(f"mode must be one of: {', '.join(MODES)}.")
    conversation = conversation_service.get_conversation(conn, conversation_id)  # 404 if missing
    if not conversation["followup_required"]:
        raise ApiError("This conversation does not need a follow-up, so no draft is generated.", 409)
    existing = conn.execute(
        "SELECT status FROM followup_drafts WHERE conversation_id = ?", (conversation_id,)
    ).fetchone()
    if existing and existing["status"] in PROTECTED_STATUSES:
        raise ApiError(f"This draft is already {existing['status']} and cannot be regenerated.", 409)

    ctx = _context(conn, conversation)
    event_name = ctx["event"]["name"]
    selected = select_facts(conversation["facts"], ctx["event"]["event_date"])
    paragraphs, info = _write_body(selected, event_name, gemini, mode)

    greeting = greeting_name(ctx["contact_name"], ctx["written_name"])
    subject, body = assemble_email(event_name, greeting, paragraphs)

    warnings = []
    if info["method"] == "gemini":
        terms = unsupported_terms(" ".join(p["text"] for p in paragraphs), selected, event_name)
        if terms:
            warnings.append("Words not found in the facts (check them): " + ", ".join(terms))
    if conversation["contact_id"] is None and ctx["written_name"]:
        warnings.append("The contact is not confirmed, so the greeting uses the name as written in the note.")
    if not (selected["promises"] or selected["requests"]):
        warnings.append("No customer-facing facts were found, so this draft is only a skeleton.")

    review_reasons = conversation["facts"]["review_reasons"]
    checklist = dict(selected["checklist"])
    checklist["crm_opportunities"] = ctx["opportunities"]
    grounding = {
        **info,
        "model": getattr(gemini, "model", None) if info["method"] in ("gemini", "template_fallback") else None,
        "prompt_version": PROMPT_VERSION,
        "facts": {"promises": selected["promises"], "requests": selected["requests"]},
        "paragraphs": paragraphs,
        "withheld": selected["withheld"],
        "rep_checklist": checklist,
        "recipient": {
            "name": ctx["contact_name"] or ctx["written_name"],
            "email": ctx["contact_email"],
            "email_missing": not ctx["contact_email"],
            "contact_confirmed": conversation["contact_id"] is not None,
        },
        "gated": conversation["needs_human_review"],
        "gate_reasons": review_reasons,
        "warnings": warnings,
    }
    with conn:
        conn.execute(
            "INSERT INTO followup_drafts (conversation_id, subject, body, status, grounding_json) "
            "VALUES (?, ?, ?, 'draft', ?) "
            "ON CONFLICT(conversation_id) DO UPDATE SET subject = excluded.subject, "
            "body = excluded.body, status = 'draft', grounding_json = excluded.grounding_json, "
            "updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')",
            (conversation_id, subject, body, json.dumps(grounding)),
        )
    return get_draft(conn, conversation_id)


def generate_event(conn, event_id: int, gemini, mode: str = "gemini", force: bool = False) -> dict:
    """One draft per conversation that needs a follow-up, one at a time.

    Existing drafts are kept unless force is set; approved or sent drafts are never touched.
    The run stops early when Gemini is rate limited or down, so the quota is not hammered.
    """
    note_service.get_event(conn, event_id)  # 404 if the event is missing
    conversations = conversation_service.list_conversations(conn, event_id)
    if not conversations:
        raise ApiError("This event has no conversations yet. Build them first.", 409)

    counts = {
        "created": 0, "fallback": 0, "reused": 0,
        "skipped_no_followup": 0, "skipped_protected": 0, "not_attempted": 0,
    }
    results, stopped = [], False
    for conversation in conversations:
        cid = conversation["id"]
        if not conversation["followup_required"]:
            counts["skipped_no_followup"] += 1
            results.append({"conversation_id": cid, "status": "skipped_no_followup"})
            continue
        if stopped:
            counts["not_attempted"] += 1
            results.append({"conversation_id": cid, "status": "not_attempted"})
            continue
        existing = conn.execute(
            "SELECT status FROM followup_drafts WHERE conversation_id = ?", (cid,)
        ).fetchone()
        if existing and existing["status"] in PROTECTED_STATUSES:
            counts["skipped_protected"] += 1
            results.append({"conversation_id": cid, "status": "skipped_protected"})
            continue
        if existing and not force:
            counts["reused"] += 1
            results.append({"conversation_id": cid, "status": "reused"})
            continue
        try:
            draft = generate_draft(conn, cid, gemini, mode)
        except DraftUnavailable:
            stopped = True
            counts["not_attempted"] += 1
            results.append({"conversation_id": cid, "status": "not_attempted"})
            continue
        method = draft["grounding"]["method"]
        counts["created"] += 1
        counts["fallback"] += method == "template_fallback"
        results.append({"conversation_id": cid, "status": "created", "method": method})
    return {"event_id": event_id, "stopped_early": stopped, **counts, "results": results}