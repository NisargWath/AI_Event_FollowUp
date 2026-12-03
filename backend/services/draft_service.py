"""Generate, verify and store one follow-up email draft per conversation. Nothing is ever sent."""
import json
import logging

from pydantic import ValidationError

from ..errors import ApiError
from . import conversation_service, extraction_service, note_service
from .conversation_builder import FOLLOW_UP_UNCLEAR_REASON, _follow_up_status
from .conversation_rules import detect_conflicts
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



def _approval_gate_reasons(conn, conversation):
    """Return reasons why a draft cannot be approved."""
    reasons = []
    recipient_emails = set()
    latest_notes = []
    note_ids = conversation["facts"].get("note_ids", [])

    if not note_ids:
        return ["The conversation has no linked notes."]

    for note_id in note_ids:
        record = extraction_service.latest_record(conn, note_id)

        if record is None:
            reasons.append(f"Note {note_id}: no usable extraction exists.")
            continue

        extraction = record["extraction"] or {}

        latest_notes.append({
            "note_id": note_id,
            "actions": extraction.get("action_items", []),
            "budgets": extraction.get("budget_statements", []),
            "follow_up": extraction.get("follow_up"),
        })

        match = conn.execute(
            """
            SELECT *
            FROM crm_matches
            WHERE extracted_record_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (record["id"],),
        ).fetchone()

        if match is None:
            reasons.append(
                f"Note {note_id}: latest extraction has not been CRM matched."
            )
            continue

        if match["status"] not in ("auto_matched", "confirmed"):
            reasons.append(
                f"Note {note_id}: CRM match requires human resolution."
            )
            continue




        try:
            payload = json.loads(match["candidates_json"] or "{}")
        except (json.JSONDecodeError, TypeError):
            payload = {}

        if not isinstance(payload, dict):
            payload = {}

        resolution = payload.get("resolution") or {}

        if not isinstance(resolution, dict):
            resolution = {}

        if match["status"] == "confirmed":
            if resolution.get("type") == "new_contact":
                email = resolution.get("email")

                if isinstance(email, str) and email.strip():
                    recipient_emails.add(email.strip().lower())
                else:
                    reasons.append(
                        f"Note {note_id}: confirmed new contact has no email."
                    )

            elif resolution.get("type") == "existing_contact":
                contact_id = resolution.get("contact_id")

                if contact_id != match["contact_id"]:
                    reasons.append(
                        f"Note {note_id}: confirmed contact resolution is inconsistent."
                    )
                    continue

                contact = conn.execute(
                    "SELECT email FROM contacts WHERE id = ?",
                    (contact_id,),
                ).fetchone() if contact_id is not None else None

                if contact and contact["email"] and contact["email"].strip():
                    recipient_emails.add(contact["email"].strip().lower())
                else:
                    reasons.append(
                        f"Note {note_id}: confirmed CRM contact has no email."
                    )

            else:
                reasons.append(
                    f"Note {note_id}: confirmed match has no valid resolution."
                )

        else:
            contact_id = match["contact_id"]
            contact = conn.execute(
                "SELECT email FROM contacts WHERE id = ?",
                (contact_id,),
            ).fetchone() if contact_id is not None else None

            if contact and contact["email"] and contact["email"].strip():
                recipient_emails.add(contact["email"].strip().lower())
            else:
                reasons.append(
                    f"Note {note_id}: matched CRM contact has no email."
                )

        review_reasons = extraction.get("review_reasons", [])

        for reason in review_reasons:
            if reason != FOLLOW_UP_UNCLEAR_REASON:
                reasons.append(f"Note {note_id}: {reason}")

        if extraction.get("needs_human_review") and not review_reasons:
            reasons.append(
                f"Note {note_id}: extraction is flagged for human review."
            )

    if latest_notes:
        follow_up = _follow_up_status(
            [note["follow_up"] for note in latest_notes]
        )

        conflicts = detect_conflicts(latest_notes)

        if conflicts:
            reasons.append(
                "The conversation contains unresolved conflicting facts."
            )

        if follow_up in ("unclear", "conflict"):
            reasons.append(
                "The follow-up requirement is unclear or contradictory."
            )

    if len(recipient_emails) > 1:
        reasons.append(
            "The conversation contains inconsistent recipient email addresses."
        )

    if not recipient_emails:
        reasons.append(
            "A valid recipient email is required before approval."
        )

    return reasons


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
            "SELECT full_name, email FROM contacts WHERE id = ?",
            (conversation["contact_id"],)
        ).fetchone()

    person_resolution = conversation["facts"].get("person_resolution") or {}

    if not isinstance(person_resolution, dict):
        person_resolution = {}

    written_name = None
    for note_id in conversation["facts"]["note_ids"]:
        record = extraction_service.latest_record(conn, note_id)
        name = (record["extraction"] or {}).get("person_name") if record else None
        if name:
            written_name = name
            break

    # Use manually confirmed contact details when the person is not in the CRM.
    contact_name = contact["full_name"] if contact else None
    contact_email = contact["email"] if contact else None

    if not contact and person_resolution.get("type") == "new_contact":
        contact_name = person_resolution.get("name")
        contact_email = person_resolution.get("email")

    opportunities = []
    if conversation["account_id"] is not None:
        rows = conn.execute(
            "SELECT name, stage, product_interest, value_amount, currency, expected_close_date "
            "FROM opportunities WHERE account_id = ? ORDER BY id",
            (conversation["account_id"],)
        ).fetchall()
        opportunities = [dict(r) for r in rows]

    return {
        "event": event,
        "contact_name": contact_name,
        "contact_email": contact_email,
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

    person_resolution = conversation["facts"].get("person_resolution") or {}
    manually_confirmed = (
        isinstance(person_resolution, dict)
        and person_resolution.get("type") == "new_contact"
    )

    if (
        conversation["contact_id"] is None
        and not manually_confirmed
        and ctx["written_name"]
    ):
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
            "contact_confirmed": (
    conversation["contact_id"] is not None or manually_confirmed
),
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


def _transition_draft(
    conn,
    conversation_id: int,
    *,
    expected_status: str,
    new_status: str,
    action: str,
    review_note: str,
) -> dict:
    """Apply a draft status transition and record its audit decision."""

    if not isinstance(review_note, str) or not review_note.strip():
        raise ApiError("A review note is required.")

    current = conn.execute(
        "SELECT * FROM followup_drafts WHERE conversation_id = ?",
        (conversation_id,),
    ).fetchone()

    if current is None:
        raise ApiError("This conversation has no draft yet.", 404)

    if current["status"] != expected_status:
        action_labels = {
            "approve": "approved",
            "reject": "rejected",
            "mark_sent": "marked as sent",
        }

        raise ApiError(
            f"This draft is {current['status']} and cannot be {action_labels[action]}.",
            409,
        )

    if action == "approve":
        conversation = conversation_service.get_conversation(
            conn, conversation_id
        )
        gate_reasons = _approval_gate_reasons(conn, conversation)

        if gate_reasons:
            raise ApiError(
                "Draft cannot be approved: " + " ".join(gate_reasons),
                409,
            )

    old_value = {"status": expected_status}
    new_value = {"status": new_status}

    with conn:
        cursor = conn.execute(
            """
            UPDATE followup_drafts
            SET status = ?,
                updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
            WHERE id = ? AND status = ?
            """,
            (new_status, current["id"], expected_status),
        )

        if cursor.rowcount != 1:
            raise ApiError(
                "Draft status changed during review. Please refresh.",
                409,
            )

        conn.execute(
            """
            INSERT INTO review_decisions (
                entity_type, entity_id, action,
                old_value, new_value, note
            )
            VALUES ('draft', ?, ?, ?, ?, ?)
            """,
            (
                current["id"],
                action,
                json.dumps(old_value),
                json.dumps(new_value),
                review_note.strip(),
            ),
        )

    return get_draft(conn, conversation_id)


def approve_draft(conn, conversation_id: int, review_note: str) -> dict:
    """Approve a draft only when all approval gates pass."""
    return _transition_draft(
        conn,
        conversation_id,
        expected_status="draft",
        new_status="approved",
        action="approve",
        review_note=review_note,
    )


def reject_draft(conn, conversation_id: int, review_note: str) -> dict:
    """Reject a draft and record the human review decision."""
    return _transition_draft(
        conn,
        conversation_id,
        expected_status="draft",
        new_status="rejected",
        action="reject",
        review_note=review_note,
    )


def mark_draft_sent(conn, conversation_id: int, review_note: str) -> dict:
    """Mark an approved draft as sent; this function never sends email."""
    return _transition_draft(
        conn,
        conversation_id,
        expected_status="approved",
        new_status="sent",
        action="mark_sent",
        review_note=review_note,
    )