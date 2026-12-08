"""Build and read conversations (one person per event) from stored extractions and matches."""
import json

from ..errors import ApiError
from . import extraction_service, note_service
from .conversation_builder import build_conversations


def _lookup(conn, table: str, column: str, row_id):
    if row_id is None:
        return None
    row = conn.execute(f"SELECT {column} FROM {table} WHERE id = ?", (row_id,)).fetchone()
    return row[0] if row else None


def _present(conn, row) -> dict:
    return {
        "id": row["id"],
        "event_id": row["event_id"],
        "contact_id": row["contact_id"],
        "contact_name": _lookup(conn, "contacts", "full_name", row["contact_id"]),
        "account_id": row["account_id"],
        "account_name": _lookup(conn, "accounts", "name", row["account_id"]),
        "topic": row["topic"],
        "followup_required": bool(row["followup_required"]),
        "has_conflict": bool(row["has_conflict"]),
        "needs_human_review": bool(row["needs_human_review"]),
        "facts": json.loads(row["facts_json"]),
        "created_at": row["created_at"],
    }


def _load_notes(conn, event_id: int):
    """Notes with a usable extraction and a CRM match, plus the ones that must be skipped."""
    usable, skipped = [], []
    for note in note_service.list_notes(conn, event_id):
        extraction = extraction_service.latest_record(conn, note["id"])
        if extraction is None or not extraction["extraction"]:
            skipped.append({"note_id": note["id"], "reason": "no extraction"})
            continue
        row = conn.execute(
            "SELECT * FROM crm_matches WHERE extracted_record_id = ? ORDER BY id DESC LIMIT 1",
            (extraction["id"],),
        ).fetchone()
        if row is None:
            skipped.append({"note_id": note["id"], "reason": "not matched yet"})
            continue
        payload = json.loads(row["candidates_json"])
        usable.append({
            "note_id": note["id"],
            "event_id": event_id,
            "extraction": extraction["extraction"],
            "match": {
                "status": row["status"],
                "contact_id": row["contact_id"],
                "account_id": row["account_id"],
                "confidence": row["confidence"],
                "decision_reason": payload.get("decision_reason") or "",
                "resolution": payload.get("resolution"),
                "candidates": payload.get("candidates", []),
            },
        })
    return usable, skipped


def list_conversations(conn, event_id: int) -> list[dict]:
    note_service.get_event(conn, event_id)  # 404 if the event does not exist
    rows = conn.execute(
        "SELECT * FROM conversations WHERE event_id = ? ORDER BY id", (event_id,)
    ).fetchall()
    return [_present(conn, row) for row in rows]


def get_conversation(conn, conversation_id: int) -> dict:
    row = conn.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
    if row is None:
        raise ApiError(f"Conversation {conversation_id} not found.", 404)
    return _present(conn, row)


def build_event(conn, event_id: int) -> dict:
    """Rebuild every conversation of an event from the current extractions and matches."""
    note_service.get_event(conn, event_id)  # 404 if the event does not exist
    drafts = conn.execute(
        "SELECT COUNT(*) FROM followup_drafts d JOIN conversations c ON c.id = d.conversation_id "
        "WHERE c.event_id = ?",
        (event_id,),
    ).fetchone()[0]
    if drafts:
        raise ApiError("This event already has drafts, so its conversations cannot be rebuilt.", 409)

    usable, skipped = _load_notes(conn, event_id)
    if not usable:
        raise ApiError(
            "No notes have both an extraction and a CRM match yet. Run extraction and matching first.", 409
        )
    built = build_conversations(usable)

    with conn:
        conn.execute("UPDATE event_notes SET conversation_id = NULL WHERE event_id = ?", (event_id,))
        conn.execute("DELETE FROM conversations WHERE event_id = ?", (event_id,))
        for conv in built:
            cur = conn.execute(
                "INSERT INTO conversations "
                "(event_id, contact_id, account_id, topic, followup_required, has_conflict, "
                "needs_human_review, facts_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    event_id, conv["contact_id"], conv["account_id"], conv["topic"],
                    int(conv["followup_required"]), int(conv["has_conflict"]),
                    int(conv["needs_human_review"]), json.dumps(conv["facts"]),
                ),
            )
            marks = ",".join("?" * len(conv["note_ids"]))
            conn.execute(
                f"UPDATE event_notes SET conversation_id = ? WHERE id IN ({marks})",
                [cur.lastrowid, *conv["note_ids"]],
            )

    conversations = list_conversations(conn, event_id)
    return {
        "event_id": event_id,
        "count": len(conversations),
        "skipped_notes": skipped,
        "conversations": conversations,
    }



def refresh_event(conn, event_id: int) -> dict:
    """Refresh existing conversations from current matches without changing IDs or drafts."""
    note_service.get_event(conn, event_id)

    usable, skipped = _load_notes(conn, event_id)
    if not usable:
        raise ApiError(
            "No notes have both an extraction and a CRM match yet. Run extraction and matching first.",
            409,
        )

    built = build_conversations(usable)

    existing_rows = conn.execute(
        "SELECT * FROM conversations WHERE event_id = ? ORDER BY id",
        (event_id,),
    ).fetchall()

    existing_by_notes = {}
    for row in existing_rows:
        note_ids = tuple(sorted(
            r["id"] for r in conn.execute(
                "SELECT id FROM event_notes WHERE conversation_id = ?",
                (row["id"],),
            ).fetchall()
        ))
        existing_by_notes[note_ids] = row

    built_by_notes = {
        tuple(sorted(conv["note_ids"])): conv
        for conv in built
    }

    if set(existing_by_notes) != set(built_by_notes):
        raise ApiError(
            "The updated CRM matches change conversation grouping. "
            "Existing drafts cannot be safely reassigned automatically.",
            409,
        )

    with conn:
        for note_ids, conv in built_by_notes.items():
            existing = existing_by_notes[note_ids]
            conn.execute(
                """
                UPDATE conversations
                SET contact_id = ?,
                    account_id = ?,
                    topic = ?,
                    followup_required = ?,
                    has_conflict = ?,
                    needs_human_review = ?,
                    facts_json = ?
                WHERE id = ? AND event_id = ?
                """,
                (
                    conv["contact_id"],
                    conv["account_id"],
                    conv["topic"],
                    int(conv["followup_required"]),
                    int(conv["has_conflict"]),
                    int(conv["needs_human_review"]),
                    json.dumps(conv["facts"]),
                    existing["id"],
                    event_id,
                ),
            )

    conversations = list_conversations(conn, event_id)
    return {
        "event_id": event_id,
        "count": len(conversations),
        "refreshed": True,
        "skipped_notes": skipped,
        "conversations": conversations,
    }



def sync_event(conn, event_id: int) -> dict:
    """Incrementally sync conversations while preserving existing IDs and drafts."""
    note_service.get_event(conn, event_id)

    usable, skipped = _load_notes(conn, event_id)
    if not usable:
        conversations = list_conversations(conn, event_id)
        return {
            "event_id": event_id,
            "count": len(conversations),
            "created": 0,
            "updated": 0,
            "skipped_notes": skipped,
            "conversations": conversations,
        }

    built = build_conversations(usable)

    existing_rows = conn.execute(
        "SELECT * FROM conversations WHERE event_id = ? ORDER BY id",
        (event_id,),
    ).fetchall()

    # Find which notes currently belong to each existing conversation.
    existing_members = {}
    for row in existing_rows:
        members = conn.execute(
            "SELECT id FROM event_notes WHERE conversation_id = ? AND event_id = ?",
            (row["id"], event_id),
        ).fetchall()
        existing_members[row["id"]] = {member["id"] for member in members}

    # Match existing conversations to newly built groups by overlapping notes.
    # Every old conversation must map to exactly one new group.
    group_to_existing = {}
    existing_to_group = {}

    for row in existing_rows:
        old_note_ids = existing_members[row["id"]]

        if not old_note_ids:
            raise ApiError(
                "An existing conversation has no linked notes. Manual review is required.",
                409,
            )

        overlapping = [
            index
            for index, conv in enumerate(built)
            if old_note_ids.intersection(conv["note_ids"])
        ]

        if len(overlapping) != 1:
            raise ApiError(
                "Existing conversation grouping has changed. "
                "Manual review is required before synchronization.",
                409,
            )

        group_index = overlapping[0]
        new_note_ids = set(built[group_index]["note_ids"])

        # Never silently remove an old note from an existing conversation.
        if not old_note_ids.issubset(new_note_ids):
            raise ApiError(
                "An existing conversation would be split or lose notes. "
                "Manual review is required.",
                409,
            )

        if group_index in group_to_existing:
            raise ApiError(
                "Multiple existing conversations would be merged. "
                "Manual review is required.",
                409,
            )

        group_to_existing[group_index] = row
        existing_to_group[row["id"]] = group_index

    created = 0
    updated = 0

    # All grouping checks are complete before any database changes.
    with conn:
        for index, conv in enumerate(built):
            existing = group_to_existing.get(index)

            if existing is not None:
                conn.execute(
                    """
                    UPDATE conversations
                    SET contact_id = ?,
                        account_id = ?,
                        topic = ?,
                        followup_required = ?,
                        has_conflict = ?,
                        needs_human_review = ?,
                        facts_json = ?
                    WHERE id = ? AND event_id = ?
                    """,
                    (
                        conv["contact_id"],
                        conv["account_id"],
                        conv["topic"],
                        int(conv["followup_required"]),
                        int(conv["has_conflict"]),
                        int(conv["needs_human_review"]),
                        json.dumps(conv["facts"]),
                        existing["id"],
                        event_id,
                    ),
                )
                conversation_id = existing["id"]
                updated += 1

            else:
                cur = conn.execute(
                    """
                    INSERT INTO conversations
                    (event_id, contact_id, account_id, topic, followup_required,
                     has_conflict, needs_human_review, facts_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event_id,
                        conv["contact_id"],
                        conv["account_id"],
                        conv["topic"],
                        int(conv["followup_required"]),
                        int(conv["has_conflict"]),
                        int(conv["needs_human_review"]),
                        json.dumps(conv["facts"]),
                    ),
                )
                conversation_id = cur.lastrowid
                created += 1

            marks = ",".join("?" for _ in conv["note_ids"])
            conn.execute(
                f"""
                UPDATE event_notes
                SET conversation_id = ?
                WHERE event_id = ? AND id IN ({marks})
                """,
                [conversation_id, event_id, *conv["note_ids"]],
            )
    conversations = list_conversations(conn, event_id)

    return {
        "event_id": event_id,
        "count": len(conversations),
        "created": created,
        "updated": updated,
        "skipped_notes": skipped,
        "conversations": conversations,
    }