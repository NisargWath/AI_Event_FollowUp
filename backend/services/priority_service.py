"""Rank the follow-ups of an event, with an explanation for every score."""
import json

from . import conversation_service, extraction_service, note_service
from .priority_rules import score_conversation


def _urgencies(conn, note_ids: list[int]) -> list[dict]:
    found = []
    for note_id in note_ids:
        record = extraction_service.latest_record(conn, note_id)
        extraction = (record or {}).get("extraction") or {}
        if extraction.get("urgency"):
            found.append({
                "note_id": note_id, "urgency": extraction["urgency"],
                "evidence": extraction.get("urgency_evidence"),
            })
    return found


def _written_name(conn, note_ids: list[int]):
    for note_id in note_ids:
        record = extraction_service.latest_record(conn, note_id)
        name = ((record or {}).get("extraction") or {}).get("person_name")
        if name:
            return name
    return None


def _opportunities(conn, account_id):
    if account_id is None:
        return []
    rows = conn.execute(
        "SELECT name, stage FROM opportunities WHERE account_id = ? ORDER BY id", (account_id,)
    ).fetchall()
    return [dict(r) for r in rows]


def _score(conn, conversation: dict) -> dict:
    return score_conversation(
        conversation["facts"],
        conversation["followup_required"],
        _urgencies(conn, conversation["facts"]["note_ids"]),
        _opportunities(conn, conversation["account_id"]),
    )


def get_priority(conn, conversation_id: int) -> dict:
    conversation = conversation_service.get_conversation(conn, conversation_id)  # 404 if missing
    result = _score(conn, conversation)
    return {"conversation_id": conversation_id, "followup_required": conversation["followup_required"], **result}


def get_queue(conn, event_id: int) -> dict:
    """The ranked follow-ups of an event. Scores are computed live from the stored facts and
    also written to existing drafts (priority_score, priority_reason) so exports match."""
    conversations = conversation_service.list_conversations(conn, event_id)  # 404 if the event is missing
    draft_rows = {
        r["conversation_id"]: r for r in conn.execute(
            "SELECT d.id, d.conversation_id, d.status, d.grounding_json, d.priority_score, d.priority_reason "
            "FROM followup_drafts d JOIN conversations c ON c.id = d.conversation_id WHERE c.event_id = ?",
            (event_id,),
        )
    }

    queue, not_queued = [], []
    for conversation in conversations:
        result = _score(conn, conversation)
        cid = conversation["id"]
        if not conversation["followup_required"]:
            not_queued.append({
                "conversation_id": cid, "contact_name": conversation["contact_name"],
                "written_name": _written_name(conn, conversation["facts"]["note_ids"]),
                "account_name": conversation["account_name"], "reason": result["reason"],
            })
            continue
        draft = draft_rows.get(cid)
        draft_info = None
        if draft:
            draft_info = {
                "id": draft["id"], "status": draft["status"],
                "method": json.loads(draft["grounding_json"]).get("method"),
            }
        queue.append({
            "conversation_id": cid,
            "contact_name": conversation["contact_name"],
            "written_name": _written_name(conn, conversation["facts"]["note_ids"]),
            "account_name": conversation["account_name"],
            "topic": conversation["topic"],
            "tier": result["tier"], "score": result["score"],
            "reason": result["reason"], "factors": result["factors"],
            "draft": draft_info,
            "needs_human_review": conversation["needs_human_review"],
            "blocked_by_review": conversation["needs_human_review"],
            "has_conflict": conversation["has_conflict"],
            "review_reasons": conversation["facts"]["review_reasons"],
            "note_ids": conversation["facts"]["note_ids"],
        })

    queue.sort(key=lambda item: (-item["score"], item["conversation_id"]))
    for rank, item in enumerate(queue, start=1):
        item["rank"] = rank

    with conn:
        for item in queue:
            draft = draft_rows.get(item["conversation_id"])
            if draft and (draft["priority_score"] != item["score"] or draft["priority_reason"] != item["reason"]):
                conn.execute(
                    "UPDATE followup_drafts SET priority_score = ?, priority_reason = ? WHERE id = ?",
                    (item["score"], item["reason"], draft["id"]),
                )

    tier_counts = {"high": 0, "medium": 0, "low": 0}
    for item in queue:
        tier_counts[item["tier"]] += 1
    return {
        "event_id": event_id, "queued": len(queue), "tier_counts": tier_counts,
        "not_queued": not_queued, "queue": queue,
    }