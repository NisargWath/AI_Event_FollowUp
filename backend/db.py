"""SQLite connection helpers.

- connect()  : plain connection with foreign keys ON (used by scripts and tests)
- init_db()  : create all tables from schema.sql and add columns newer than an existing database
- get_db()   : per-request connection inside a Flask app context
"""
import sqlite3
from pathlib import Path

from flask import current_app, g

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

# Columns added after a table first shipped. CREATE TABLE IF NOT EXISTS never alters an
# existing table, so databases created earlier get these through ALTER TABLE.
COLUMN_MIGRATIONS = {
    "conversations": [
        ("needs_human_review", "INTEGER NOT NULL DEFAULT 0 CHECK (needs_human_review IN (0, 1))"),
        ("facts_json", "TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(facts_json))"),
    ],
    "extracted_records": [
        ("supersedes_record_id", "INTEGER REFERENCES extracted_records(id)"),
    ],
}

def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")  # SQLite ignores FKs unless enabled per connection
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    for table, columns in COLUMN_MIGRATIONS.items():
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        for name, definition in columns:
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def init_db(db_path: str) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect(db_path)
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        _migrate(conn)
        conn.commit()
    finally:
        conn.close()


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE_PATH"])
    return g.db


def close_db(_exc=None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_app(app) -> None:
    init_db(app.config["DATABASE_PATH"])
    app.teardown_appcontext(close_db)