"""Match stored extractions to the CRM and persist the decision.

crm_matches.candidates_json holds one JSON object:
{"decision_reason": str, "company_account_id": int|None, "candidates": [...]}
"""
import json

from ..errors import ApiError
from . import extraction_service, note_service
from .crm_matcher import match_person


def load_crm(conn):
    accounts = [
        {**dict(r), "aliases": json.loads(r["aliases"])}
        for r in conn.execute("SELECT id, name, aliases FROM accounts ORDER BY id")
    ]
    contacts = [
        {**dict(r), "aliases": json.loads(r["aliases"])}
        for r in conn.execute("SELECT id, account_id, full_name, aliases FROM contacts ORDER BY id")
    ]
    return accounts, contacts


def _lookup(conn, table: str, column: str, row_id):
    if row_id is None:
        return None
    row = conn.execute(f"SELECT {column} FROM {table} WHERE id = ?", (row_id,)).fetchone()
    return row[0] if row else None


def _present(conn, row, note_id: int) -> dict:
    payload = json.loads(row["candidates_json"])
    return {
        "id": row["id"],
        "note_id": note_id,
        "extracted_record_id": row["extracted_record_id"],
        "status": row["status"],
        "confidence": row["confidence"],
        "match_method": row["match_method"],
        "contact_id": row["contact_id"],
        "contact_name": _lookup(conn, "contacts", "full_name", row["contact_id"]),
        "account_id": row["account_id"],
        "account_name": _lookup(conn, "accounts", "name", row["account_id"]),
        "decision_reason": payload.get("decision_reason"),
        "company_account_id": payload.get("company_account_id"),
        "candidates": payload.get("candidates", []),
        "created_at": row["created_at"],
    }


def match_note(conn, note_id: int) -> dict:
    note_service.get_note(conn, note_id)  # 404 if the note does not exist
    extraction = extraction_service.latest_record(conn, note_id)
    if extraction is None:
        raise ApiError("This note has no usable extraction yet. Run extraction first.", 409)

    existing = conn.execute(
        "SELECT * FROM crm_matches WHERE extracted_record_id = ? ORDER BY id DESC",
        (extraction["id"],),
    ).fetchall()
    for row in existing:
        if row["status"] == "confirmed":
            return _present(conn, row, note_id)  # a human decision is never overwritten

    accounts, contacts = load_crm(conn)
    data = extraction["extraction"] or {}
    result = match_person(data.get("person_name"), data.get("company_name"), accounts, contacts)
    payload = json.dumps({
        "decision_reason": result["decision_reason"],
        "company_account_id": result["company_account_id"],
        "candidates": result["candidates"],
    })
    with conn:
        conn.execute("DELETE FROM crm_matches WHERE extracted_record_id = ?", (extraction["id"],))
        cur = conn.execute(
            "INSERT INTO crm_matches "
            "(extracted_record_id, contact_id, account_id, confidence, match_method, status, candidates_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                extraction["id"], result["contact_id"], result["account_id"],
                result["confidence"], result["match_method"], result["status"], payload,
            ),
        )
    row = conn.execute("SELECT * FROM crm_matches WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _present(conn, row, note_id)


def get_match(conn, note_id: int) -> dict:
    note_service.get_note(conn, note_id)
    extraction = extraction_service.latest_record(conn, note_id)
    if extraction is None:
        raise ApiError("This note has no usable extraction yet.", 404)
    row = conn.execute(
        "SELECT * FROM crm_matches WHERE extracted_record_id = ? ORDER BY id DESC LIMIT 1",
        (extraction["id"],),
    ).fetchone()
    if row is None:
        raise ApiError("This note has not been matched yet.", 404)
    return _present(conn, row, note_id)


def match_event(conn, event_id: int) -> dict:
    note_service.get_event(conn, event_id)  # 404 if the event does not exist
    counts = {
        "auto_matched": 0, "needs_review": 0, "no_match": 0,
        "confirmed": 0, "skipped_no_extraction": 0,
    }
    results = []
    for note in note_service.list_notes(conn, event_id):
        if extraction_service.latest_record(conn, note["id"]) is None:
            counts["skipped_no_extraction"] += 1
            results.append({"note_id": note["id"], "status": "skipped_no_extraction"})
            continue
        match = match_note(conn, note["id"])
        counts[match["status"]] += 1
        results.append({
            "note_id": note["id"],
            "status": match["status"],
            "contact_id": match["contact_id"],
            "contact_name": match["contact_name"],
            "account_id": match["account_id"],
            "confidence": match["confidence"],
        })
    return {"event_id": event_id, **counts, "results": results}