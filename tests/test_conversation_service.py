"""Service-level integration: SQLite + matching + conversation building on the 34 sample notes.

Extractions are inserted from the snapshot of real Gemini output, so no API call is needed.
"""
import json

import pytest
from sample_snapshot import sample_notes

from backend.config import BASE_DIR
from backend.db import connect, init_db
from backend.errors import ApiError
from backend.services import conversation_service, matching_service

CRM = json.loads((BASE_DIR / "data" / "crm_seed.json").read_text(encoding="utf-8"))
LABELS = json.loads((BASE_DIR / "eval" / "expected_labels.json").read_text(encoding="utf-8"))["conversations"]


@pytest.fixture
def conn(tmp_path):
    path = str(tmp_path / "pipeline.db")
    init_db(path)
    c = connect(path)

    for a in CRM["accounts"]:
        c.execute(
            "INSERT INTO accounts (id, name, aliases, industry, region) VALUES (?, ?, ?, ?, ?)",
            (a["id"], a["name"], json.dumps(a["aliases"]), a.get("industry"), a.get("region")),
        )
    for k in CRM["contacts"]:
        c.execute(
            "INSERT INTO contacts (id, account_id, full_name, aliases, email, phone, job_title) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (k["id"], k["account_id"], k["full_name"], json.dumps(k["aliases"]),
             k.get("email"), k.get("phone"), k.get("job_title")),
        )
    c.execute("INSERT INTO event_sessions (id, name) VALUES (1, 'TechExpo')")
    c.execute("INSERT INTO event_sessions (id, name) VALUES (2, 'Summit')")

    for note in sample_notes(CRM["accounts"], CRM["contacts"]):
        c.execute(
            "INSERT INTO event_notes (id, event_id, source_type, raw_text, normalized_text) "
            "VALUES (?, ?, 'typed', ?, ?)",
            (note["note_id"], note["event_id"], f"note {note['note_id']}", f"note {note['note_id']}"),
        )
        c.execute(
            "INSERT INTO extracted_records (note_id, model_name, prompt_version, extraction_json, status) "
            "VALUES (?, 'snapshot', 'test', ?, 'valid')",
            (note["note_id"], json.dumps(note["extraction"])),
        )
    c.commit()
    yield c
    c.close()


def build_both(conn):
    for event_id in (1, 2):
        matching_service.match_event(conn, event_id)
        conversation_service.build_event(conn, event_id)


def partition(conn):
    rows = conn.execute("SELECT id, event_id FROM conversations ORDER BY id").fetchall()
    result = {}
    for row in rows:
        ids = [r[0] for r in conn.execute("SELECT id FROM event_notes WHERE conversation_id = ? ORDER BY id", (row["id"],))]
        result[frozenset(ids)] = row["id"]
    return result


def test_matching_counts_on_the_sample_events(conn):
    first = matching_service.match_event(conn, 1)
    second = matching_service.match_event(conn, 2)
    assert (first["auto_matched"], first["needs_review"], first["no_match"]) == (12, 6, 0)
    assert (second["auto_matched"], second["needs_review"], second["no_match"]) == (11, 3, 2)


def test_stored_conversations_match_the_labels(conn):
    build_both(conn)
    expected = {frozenset(int(n[1:]) for n in c["notes"]): c for c in LABELS.values()}
    stored = partition(conn)
    assert set(stored) == set(expected)

    for notes, conversation_id in stored.items():
        row = conversation_service.get_conversation(conn, conversation_id)
        label = expected[notes]
        assert row["followup_required"] == label["followup_required"], notes
        assert row["has_conflict"] == label["has_conflict"], notes
        assert row["needs_human_review"] == label["needs_human_review"], notes


def test_every_note_is_linked_to_a_conversation(conn):
    build_both(conn)
    unlinked = conn.execute("SELECT COUNT(*) FROM event_notes WHERE conversation_id IS NULL").fetchone()[0]
    assert unlinked == 0
    assert conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0] == 24


def test_conversation_rows_carry_names_and_facts(conn):
    matching_service.match_event(conn, 1)
    built = conversation_service.build_event(conn, 1)
    anjali = next(c for c in built["conversations"] if 3 in c["facts"]["note_ids"])
    assert anjali["contact_name"] == "Anjali Verma"
    assert anjali["account_name"] == "Helio Grid Systems"
    assert anjali["facts"]["attached_by_context"] == [9]
    unresolved = next(c for c in built["conversations"] if c["facts"]["note_ids"] == [8])
    assert unresolved["contact_id"] is None and unresolved["needs_human_review"] is True


def test_rebuild_replaces_conversations(conn):
    build_both(conn)
    before = partition(conn)
    conversation_service.build_event(conn, 1)
    after = partition(conn)
    assert set(after) == set(before)
    assert conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0] == 24
    linked = {r[0] for r in conn.execute("SELECT DISTINCT conversation_id FROM event_notes")}
    assert linked == set(after.values())  # every note points at a current conversation


def test_rebuild_is_refused_once_a_draft_exists(conn):
    build_both(conn)
    conversation_id = conn.execute("SELECT id FROM conversations WHERE event_id = 1 LIMIT 1").fetchone()[0]
    conn.execute("INSERT INTO followup_drafts (conversation_id, body) VALUES (?, 'draft')", (conversation_id,))
    conn.commit()
    with pytest.raises(ApiError) as exc:
        conversation_service.build_event(conn, 1)
    assert exc.value.status_code == 409
    assert conn.execute("SELECT COUNT(*) FROM conversations WHERE event_id = 1").fetchone()[0] > 0
    conversation_service.build_event(conn, 2)  # other events are not affected


def test_unmatched_and_unextracted_notes_are_reported_and_skipped(conn):
    matching_service.match_event(conn, 2)
    conn.execute("DELETE FROM crm_matches WHERE extracted_record_id IN "
                 "(SELECT id FROM extracted_records WHERE note_id IN (19, 20))")
    conn.execute("DELETE FROM extracted_records WHERE note_id = 20")
    conn.commit()
    built = conversation_service.build_event(conn, 2)
    skipped = {s["note_id"]: s["reason"] for s in built["skipped_notes"]}
    assert skipped == {19: "not matched yet", 20: "no extraction"}
    assert conn.execute("SELECT COUNT(*) FROM event_notes WHERE event_id = 2 AND conversation_id IS NULL").fetchone()[0] == 2


def test_build_requires_extractions_and_matches(conn):
    with pytest.raises(ApiError) as exc:
        conversation_service.build_event(conn, 1)  # extractions exist but nothing is matched yet
    assert exc.value.status_code == 409


def test_unknown_event_and_conversation_return_404(conn):
    for call in (
        lambda: conversation_service.build_event(conn, 99),
        lambda: conversation_service.list_conversations(conn, 99),
        lambda: conversation_service.get_conversation(conn, 99),
    ):
        with pytest.raises(ApiError) as exc:
            call()
        assert exc.value.status_code == 404


def test_confirmed_match_decides_the_conversation(conn):
    matching_service.match_event(conn, 1)
    # a reviewer confirms that note 8 ("Sandy") is Sandeep Kulkarni (contact 5)
    row = conn.execute(
        "SELECT m.id FROM crm_matches m JOIN extracted_records e ON e.id = m.extracted_record_id "
        "WHERE e.note_id = 8"
    ).fetchone()
    conn.execute("UPDATE crm_matches SET status = 'confirmed', contact_id = 5, account_id = 1 WHERE id = ?", (row[0],))
    conn.commit()
    built = conversation_service.build_event(conn, 1)
    sandy = next(c for c in built["conversations"] if c["facts"]["note_ids"] == [8])
    assert (sandy["contact_id"], sandy["account_id"], sandy["needs_human_review"]) == (5, 1, False)