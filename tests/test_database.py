import sqlite3

import pytest

from backend.db import connect, init_db

EXPECTED_TABLES = {
    "accounts", "contacts", "opportunities", "event_sessions", "conversations",
    "event_notes", "extracted_records", "crm_matches", "followup_drafts",
    "review_decisions",
}


@pytest.fixture
def conn(tmp_path):
    path = str(tmp_path / "schema_test.db")
    init_db(path)
    c = connect(path)
    yield c
    c.close()


def make_chain(conn):
    """Insert one complete event -> note -> extraction -> match -> conversation chain."""
    event_id = conn.execute(
        "INSERT INTO event_sessions (name, event_date) VALUES ('TechExpo 2026', '2026-09-10')"
    ).lastrowid
    account_id = conn.execute(
        "INSERT INTO accounts (name) VALUES ('Northwind Logistics')"
    ).lastrowid
    contact_id = conn.execute(
        "INSERT INTO contacts (account_id, full_name) VALUES (?, 'Priya Shah')",
        (account_id,),
    ).lastrowid
    conversation_id = conn.execute(
        "INSERT INTO conversations (event_id, contact_id, account_id, topic) "
        "VALUES (?, ?, ?, 'pricing')",
        (event_id, contact_id, account_id),
    ).lastrowid
    note_id = conn.execute(
        "INSERT INTO event_notes (event_id, conversation_id, source_type, raw_text) "
        "VALUES (?, ?, 'typed', 'Met Priya, wants pricing')",
        (event_id, conversation_id),
    ).lastrowid
    extracted_id = conn.execute(
        "INSERT INTO extracted_records (note_id, model_name) VALUES (?, 'test-model')",
        (note_id,),
    ).lastrowid
    match_id = conn.execute(
        "INSERT INTO crm_matches (extracted_record_id, contact_id, account_id, "
        "confidence, match_method, status) VALUES (?, ?, ?, 0.92, 'exact', 'auto_matched')",
        (extracted_id, contact_id, account_id),
    ).lastrowid
    return dict(
        event_id=event_id, account_id=account_id, contact_id=contact_id,
        conversation_id=conversation_id, note_id=note_id,
        extracted_id=extracted_id, match_id=match_id,
    )


def test_all_tables_created(conn):
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    assert {r["name"] for r in rows} == EXPECTED_TABLES


def test_init_db_is_idempotent(tmp_path):
    path = str(tmp_path / "twice.db")
    init_db(path)
    init_db(path)  # must not raise


def test_foreign_keys_are_enforced(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO contacts (account_id, full_name) VALUES (999, 'Ghost')")


def test_contact_without_account_is_allowed(conn):
    conn.execute("INSERT INTO contacts (full_name) VALUES ('Unaffiliated Person')")
    row = conn.execute("SELECT account_id, email FROM contacts").fetchone()
    assert row["account_id"] is None and row["email"] is None


def test_invalid_source_type_rejected(conn):
    ids = make_chain(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO event_notes (event_id, source_type, raw_text) VALUES (?, 'fax', 'x')",
            (ids["event_id"],),
        )


def test_invalid_json_rejected(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO contacts (full_name, aliases) VALUES ('Bad', 'not json')")


def test_match_confidence_must_be_between_0_and_1(conn):
    ids = make_chain(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO crm_matches (extracted_record_id, confidence, status) "
            "VALUES (?, 1.5, 'needs_review')",
            (ids["extracted_id"],),
        )


def test_invalid_draft_status_rejected(conn):
    ids = make_chain(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO followup_drafts (conversation_id, body, status) "
            "VALUES (?, 'Hi', 'auto_sent')",
            (ids["conversation_id"],),
        )


def test_only_one_draft_per_conversation(conn):
    ids = make_chain(conn)
    conn.execute(
        "INSERT INTO followup_drafts (conversation_id, body) VALUES (?, 'First')",
        (ids["conversation_id"],),
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO followup_drafts (conversation_id, body) VALUES (?, 'Second')",
            (ids["conversation_id"],),
        )


def test_draft_traces_back_to_note_and_crm_match(conn):
    ids = make_chain(conn)
    conn.execute(
        "INSERT INTO followup_drafts (conversation_id, body) VALUES (?, 'Hi Priya')",
        (ids["conversation_id"],),
    )
    row = conn.execute(
        """
        SELECT c.full_name, n.raw_text, m.confidence
        FROM followup_drafts d
        JOIN conversations cv      ON cv.id = d.conversation_id
        JOIN contacts c            ON c.id = cv.contact_id
        JOIN event_notes n         ON n.conversation_id = cv.id
        JOIN extracted_records e   ON e.note_id = n.id
        JOIN crm_matches m         ON m.extracted_record_id = e.id
        """
    ).fetchone()
    assert row["full_name"] == "Priya Shah"
    assert "pricing" in row["raw_text"]
    assert row["confidence"] == pytest.approx(0.92)