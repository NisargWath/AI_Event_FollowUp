import json
import sqlite3

import pytest

from backend import seed
from backend.config import BASE_DIR
from backend.db import connect

CRM_PATH = BASE_DIR / "data" / "crm_seed.json"
NOTES_PATH = BASE_DIR / "data" / "sample_notes.json"
LABELS_PATH = BASE_DIR / "eval" / "expected_labels.json"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


@pytest.fixture
def db_path(tmp_path):
    return str(tmp_path / "seed_test.db")


@pytest.fixture
def seeded(db_path):
    seed.run(db_path)
    conn = connect(db_path)
    yield conn
    conn.close()


# ---------- CRM seeding ----------

def test_seed_counts(seeded):
    assert count(seeded, "accounts") == 10
    assert count(seeded, "contacts") == 28
    assert count(seeded, "opportunities") == 15


def test_seed_is_idempotent(db_path):
    seed.run(db_path)
    seed.run(db_path)
    conn = connect(db_path)
    try:
        assert count(conn, "accounts") == 10
        assert count(conn, "contacts") == 28
        assert count(conn, "opportunities") == 15
    finally:
        conn.close()


def test_reset_wipes_workflow_tables_then_reseeds(db_path):
    seed.run(db_path)
    conn = connect(db_path)
    conn.execute("INSERT INTO event_sessions (name) VALUES ('Temp event')")
    conn.commit()
    conn.close()

    seed.run(db_path, reset=True)

    conn = connect(db_path)
    try:
        assert count(conn, "event_sessions") == 0
        assert count(conn, "contacts") == 28
    finally:
        conn.close()


def test_same_name_contacts_exist(seeded):
    rows = seeded.execute(
        "SELECT full_name FROM contacts GROUP BY full_name HAVING COUNT(*) > 1"
    ).fetchall()
    assert [r["full_name"] for r in rows] == ["Rahul Mehta"]


def test_near_duplicate_names_exist(seeded):
    names = {r["full_name"] for r in seeded.execute("SELECT full_name FROM contacts")}
    assert {"Priya Shah", "Priya Sheth"} <= names


def test_nickname_shared_by_two_contacts(seeded):
    n = seeded.execute(
        "SELECT COUNT(*) FROM contacts, json_each(contacts.aliases) AS j WHERE j.value = 'Sandy'"
    ).fetchone()[0]
    assert n == 2


def test_missing_fields_are_present(seeded):
    assert seeded.execute("SELECT COUNT(*) FROM contacts WHERE email IS NULL").fetchone()[0] >= 2
    assert seeded.execute("SELECT COUNT(*) FROM contacts WHERE account_id IS NULL").fetchone()[0] >= 1
    assert seeded.execute("SELECT COUNT(*) FROM opportunities WHERE value_amount IS NULL").fetchone()[0] >= 1


def test_every_price_has_a_currency(seeded):
    n = seeded.execute(
        "SELECT COUNT(*) FROM opportunities WHERE value_amount IS NOT NULL AND currency IS NULL"
    ).fetchone()[0]
    assert n == 0


def test_schema_rejects_price_without_currency(seeded):
    with pytest.raises(sqlite3.IntegrityError):
        seeded.execute(
            "INSERT INTO opportunities (account_id, name, value_amount) VALUES (1, 'Bad', 100)"
        )


def test_all_emails_use_reserved_example_domain():
    for c in load(CRM_PATH)["contacts"]:
        if c["email"] is not None:
            assert c["email"].endswith(".example"), c["email"]


# ---------- Sample notes and expected labels ----------

def test_notes_dataset_shape():
    data = load(NOTES_PATH)
    notes = data["notes"]
    ids = [n["id"] for n in notes]
    event_keys = {e["key"] for e in data["events"]}
    assert len(notes) == 34
    assert len(set(ids)) == len(ids)
    assert len(event_keys) == 2
    assert all(n["event_key"] in event_keys for n in notes)
    assert all(n["source_type"] == "typed" and n["text"].strip() for n in notes)


def test_labels_cover_every_note_exactly():
    note_ids = {n["id"] for n in load(NOTES_PATH)["notes"]}
    assert set(load(LABELS_PATH)["notes"]) == note_ids


def test_labels_reference_real_crm_rows():
    crm = load(CRM_PATH)
    contact_ids = {c["id"] for c in crm["contacts"]}
    account_ids = {a["id"] for a in crm["accounts"]}
    for note_id, label in load(LABELS_PATH)["notes"].items():
        assert label["contact_id"] is None or label["contact_id"] in contact_ids, note_id
        assert label["account_id"] is None or label["account_id"] in account_ids, note_id
        assert label["match_status"] in {"auto_matched", "needs_review", "no_match"}, note_id


def test_conversations_are_consistent():
    labels = load(LABELS_PATH)
    event_of = {n["id"]: n["event_key"] for n in load(NOTES_PATH)["notes"]}
    convs = labels["conversations"]

    assert len(convs) == 24
    assert sum(1 for c in convs.values() if len(c["notes"]) > 1) == 8

    listed = [nid for c in convs.values() for nid in c["notes"]]
    assert sorted(listed) == sorted(event_of)  # every note in exactly one conversation

    for key, conv in convs.items():
        assert len({event_of[n] for n in conv["notes"]}) == 1, f"{key} spans two events"
        for nid in conv["notes"]:
            assert labels["notes"][nid]["conversation"] == key


def test_dataset_covers_required_cases():
    labels = load(LABELS_PATH)
    all_tags = {t for n in labels["notes"].values() for t in n["tags"]}
    required = {
        "duplicate_name", "near_duplicate_name", "nickname", "misspelled_name",
        "contradiction", "no_followup", "unknown_contact", "vague_timing",
        "missing_crm_email", "explicit_deadline", "contact_without_account",
    }
    assert required <= all_tags
    convs = labels["conversations"].values()
    assert sum(1 for c in convs if not c["followup_required"]) >= 3
    assert sum(1 for c in convs if c["has_conflict"]) >= 3


def test_deadline_phrases_appear_in_source_text():
    texts = {n["id"]: n["text"].lower() for n in load(NOTES_PATH)["notes"]}
    for key, conv in load(LABELS_PATH)["conversations"].items():
        phrase = conv["deadline_phrase"]
        if phrase is not None:
            combined = " ".join(texts[n] for n in conv["notes"])
            assert phrase.lower() in combined, f"{key}: '{phrase}' not in source notes"


def test_priority_tiers_are_valid_and_all_present():
    tiers = {c["priority_tier"] for c in load(LABELS_PATH)["conversations"].values()}
    assert tiers == {"high", "medium", "low", "none"}



def test_review_flag_is_consistent_with_matches_and_conflicts():
    """A conversation needs human review when it has a conflict, or an unresolved
    uncertain match that is not confirmed by another note for the same contact."""
    labels = load(LABELS_PATH)

    for key, conv in labels["conversations"].items():
        notes = {
            n: labels["notes"][n]
            for n in conv["notes"]
        }

        confident = {
            m["contact_id"]
            for m in notes.values()
            if m["match_status"] == "auto_matched"
            and m["contact_id"] is not None
        }

        unresolved = [
            n for n, m in notes.items()
            if m["match_status"] != "auto_matched"
            and (
                m["contact_id"] is None
                or m["contact_id"] not in confident
            )
        ]

        should_review = bool(unresolved) or conv["has_conflict"]

        assert conv["needs_human_review"] == should_review, key
