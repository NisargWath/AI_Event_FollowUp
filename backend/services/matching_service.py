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


def confirm_match(
    conn,
    note_id: int,
    *,
    contact_id: int | None = None,
    new_contact: dict | None = None,
    note: str,
) -> dict:
    """Persist a human CRM resolution without modifying the synthetic CRM."""
    note_service.get_note(conn, note_id)

    if not isinstance(note, str) or not note.strip():
        raise ApiError("A review note is required.")

    if (contact_id is None) == (new_contact is None):
        raise ApiError(
            "Provide either contact_id or new_contact, but not both."
        )

    extraction = extraction_service.latest_record(conn, note_id)
    if extraction is None:
        raise ApiError("This note has no usable extraction yet.", 409)

    row = conn.execute(
        """
        SELECT * FROM crm_matches
        WHERE extracted_record_id = ?
        ORDER BY id DESC LIMIT 1
        """,
        (extraction["id"],),
    ).fetchone()

    if row is None:
        raise ApiError("This note has not been matched yet.", 409)

    if row["status"] not in ("needs_review", "no_match"):
        raise ApiError(
            "Only needs_review or no_match decisions can be confirmed.",
            409,
        )

    old_payload = json.loads(row["candidates_json"])
    old_value = {
        "status": row["status"],
        "contact_id": row["contact_id"],
        "account_id": row["account_id"],
        "candidates": old_payload.get("candidates", []),
    }

    if contact_id is not None:
        if isinstance(contact_id, bool) or not isinstance(contact_id, int):
            raise ApiError("'contact_id' must be an integer.")

        contact = conn.execute(
            "SELECT id, full_name, account_id FROM contacts WHERE id = ?",
            (contact_id,),
        ).fetchone()

        if contact is None:
            raise ApiError(f"CRM contact {contact_id} not found.", 404)

        resolved_contact_id = contact["id"]
        resolved_account_id = contact["account_id"]
        resolution = {
            "type": "existing_contact",
            "contact_id": contact["id"],
            "contact_name": contact["full_name"],
        }

        match_method = "exact"

    else:
        if not isinstance(new_contact, dict):
            raise ApiError("'new_contact' must be an object.")

        name = new_contact.get("name")
        company = new_contact.get("company")
        email = new_contact.get("email")

        if not isinstance(name, str) or not name.strip():
            raise ApiError("New contact 'name' is required.")

        if not isinstance(company, str) or not company.strip():
            raise ApiError("New contact 'company' is required.")

        if email is not None:
            if not isinstance(email, str) or not email.strip():
                raise ApiError("'email' must be a non-empty string or null.")
            email = email.strip()

        resolved_contact_id = None
        resolved_account_id = row["account_id"]

        resolution = {
            "type": "new_contact",
            "name": name.strip(),
            "company": company.strip(),
            "email": email,
        }

        match_method = "none"

    new_payload = {
        **old_payload,
        "resolution": resolution,
        "decision_reason": "Confirmed by human reviewer.",
    }

    new_value = {
        "status": "confirmed",
        "contact_id": resolved_contact_id,
        "account_id": resolved_account_id,
        "resolution": resolution,
    }

    with conn:
        conn.execute(
            """
            UPDATE crm_matches
            SET contact_id = ?,
                account_id = ?,
                confidence = 1.0,
                match_method = ?,
                status = 'confirmed',
                candidates_json = ?
            WHERE id = ?
            """,
            (
                resolved_contact_id,
                resolved_account_id,
                match_method,
                json.dumps(new_payload),
                row["id"],
            ),
        )

        conn.execute(
            """
            INSERT INTO review_decisions
                (entity_type, entity_id, action, old_value, new_value, note)
            VALUES ('crm_match', ?, 'confirm', ?, ?, ?)
            """,
            (
                row["id"],
                json.dumps(old_value),
                json.dumps(new_value),
                note.strip(),
            ),
        )

    updated = conn.execute(
        "SELECT * FROM crm_matches WHERE id = ?",
        (row["id"],),
    ).fetchone()

    result = _present(conn, updated, note_id)
    result["resolution"] = resolution
    result["rebuild_required"] = True
    return result


def search_contacts(conn, query: str, limit: int = 20) -> list[dict]:
    """Search CRM contacts by name, email, or company."""
    if not isinstance(query, str) or len(query.strip()) < 2:
        raise ApiError("Search query must contain at least 2 characters.")

    query = query.strip().lower()
    search_term = f"%{query}%"

    rows = conn.execute(
        """
        SELECT
            c.id AS contact_id,
            c.full_name AS contact_name,
            c.email,
            c.job_title,
            a.id AS account_id,
            a.name AS account_name
        FROM contacts c
        LEFT JOIN accounts a ON a.id = c.account_id
        WHERE
            LOWER(COALESCE(c.full_name, '')) LIKE ?
            OR LOWER(COALESCE(c.email, '')) LIKE ?
            OR LOWER(COALESCE(a.name, '')) LIKE ?
        ORDER BY c.full_name
        LIMIT ?
        """,
        (search_term, search_term, search_term, limit),
    ).fetchall()

    return [dict(row) for row in rows]