import sqlite3

from backend.db import connect, init_db

OLD_CONVERSATIONS = """
CREATE TABLE conversations (
    id                 INTEGER PRIMARY KEY,
    event_id           INTEGER NOT NULL REFERENCES event_sessions(id),
    contact_id         INTEGER REFERENCES contacts(id),
    account_id         INTEGER REFERENCES accounts(id),
    topic              TEXT,
    followup_required  INTEGER NOT NULL DEFAULT 1 CHECK (followup_required IN (0, 1)),
    has_conflict       INTEGER NOT NULL DEFAULT 0 CHECK (has_conflict IN (0, 1)),
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
)
"""


def columns(path):
    conn = connect(path)
    try:
        return {r["name"] for r in conn.execute("PRAGMA table_info(conversations)")}
    finally:
        conn.close()


def test_new_database_has_the_conversation_columns(tmp_path):
    path = str(tmp_path / "new.db")
    init_db(path)
    assert {"needs_human_review", "facts_json"} <= columns(path)


def test_old_database_is_migrated_without_losing_rows(tmp_path):
    path = str(tmp_path / "old.db")
    old = sqlite3.connect(path)
    old.execute(OLD_CONVERSATIONS)
    old.execute("INSERT INTO conversations (event_id, topic) VALUES (1, 'kept')")
    old.commit()
    old.close()
    assert "facts_json" not in columns(path)

    init_db(path)

    assert {"needs_human_review", "facts_json"} <= columns(path)
    conn = connect(path)
    try:
        row = conn.execute("SELECT topic, needs_human_review, facts_json FROM conversations").fetchone()
        assert tuple(row) == ("kept", 0, "{}")
    finally:
        conn.close()


def test_migration_is_idempotent(tmp_path):
    path = str(tmp_path / "twice.db")
    init_db(path)
    init_db(path)
    init_db(path)
    assert {"needs_human_review", "facts_json"} <= columns(path)