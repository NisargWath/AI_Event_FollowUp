from backend import load_samples
from backend.db import connect


def count(conn, sql, params=()):
    return conn.execute(sql, params).fetchone()[0]


def test_loads_all_sample_events_and_notes(tmp_path):
    db = str(tmp_path / "s.db")
    assert load_samples.load(db) == {"events": 2, "notes": 34, "skipped_events": 0}
    conn = connect(db)
    try:
        assert count(conn, "SELECT COUNT(*) FROM event_notes") == 34
    finally:
        conn.close()


def test_rerun_skips_existing_events(tmp_path):
    db = str(tmp_path / "s.db")
    load_samples.load(db)
    assert load_samples.load(db) == {"events": 0, "notes": 0, "skipped_events": 2}
    conn = connect(db)
    try:
        assert count(conn, "SELECT COUNT(*) FROM event_notes") == 34
        assert count(conn, "SELECT COUNT(*) FROM event_sessions") == 2
    finally:
        conn.close()


def test_every_loaded_note_has_normalized_text(tmp_path):
    db = str(tmp_path / "s.db")
    load_samples.load(db)
    conn = connect(db)
    try:
        assert count(
            conn,
            "SELECT COUNT(*) FROM event_notes "
            "WHERE normalized_text IS NULL OR normalized_text = ''",
        ) == 0
        per_event = dict(conn.execute(
            "SELECT e.name, COUNT(n.id) FROM event_sessions e "
            "JOIN event_notes n ON n.event_id = e.id GROUP BY e.name"
        ).fetchall())
        assert per_event == {"TechExpo India 2026": 18, "Industry Connect Summit 2026": 16}
    finally:
        conn.close()