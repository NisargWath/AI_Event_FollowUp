"""Load the sample events and notes through the real ingestion service.

Usage:
    python -m backend.load_samples

Events whose name already exists are skipped, so re-running is safe.
(`python -m backend.seed --reset` wipes events and notes.)
"""
import json
from pathlib import Path

from .config import BASE_DIR, Config
from .db import connect, init_db
from .services import note_service

SAMPLE_PATH = BASE_DIR / "data" / "sample_notes.json"


def load(db_path: str | None = None, path: Path = SAMPLE_PATH) -> dict:
    db_path = db_path or Config.DATABASE_PATH
    init_db(db_path)
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    result = {"events": 0, "notes": 0, "skipped_events": 0}

    conn = connect(db_path)
    try:
        existing = {r["name"] for r in conn.execute("SELECT name FROM event_sessions")}
        for ev in data["events"]:
            if ev["name"] in existing:
                result["skipped_events"] += 1
                continue
            event = note_service.create_event(conn, ev["name"], ev["event_date"], ev["location"])
            texts = [n["text"] for n in data["notes"] if n["event_key"] == ev["key"]]
            note_service.add_notes(conn, event["id"], texts)
            result["events"] += 1
            result["notes"] += len(texts)
    finally:
        conn.close()
    return result


def main() -> None:
    result = load()
    print("Loaded: " + " ".join(f"{k}={v}" for k, v in result.items()))


if __name__ == "__main__":
    main()