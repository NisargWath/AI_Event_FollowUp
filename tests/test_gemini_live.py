import json
import os

import pytest

from backend import create_app
from backend.config import Config

pytestmark = [
    pytest.mark.gemini,
    pytest.mark.skipif(
        os.getenv("RUN_GEMINI_TESTS") != "1" or not Config.GEMINI_API_KEY,
        reason="needs RUN_GEMINI_TESTS=1 and GEMINI_API_KEY",
    ),
]

NOTES = {
    "promise_with_deadline": (
        "Met Rahul Mehta (Northwind Logistics) at booth. Wants fleet telematics demo for "
        "Pune depot. Promised to send demo slots by Friday. Very keen, wants to close this qtr."
    ),
    "clipped_deadline": "Met Rahul Mehta at Northwind booth. Send demo slots by",
    "no_followup": "Kavi from Saffron Retail - just browsing, no budget this year. said no need to follow up.",
}


def test_live_smoke_three_notes(tmp_path):
    app = create_app({
        "TESTING": True,
        "UPLOAD_FOLDER": str(tmp_path / "uploads"),
        "DATABASE_PATH": str(tmp_path / "live.db"),
    })
    client = app.test_client()
    event_id = client.post("/api/events", json={"name": "Live smoke"}).get_json()["id"]

    results = {}
    for key, text in NOTES.items():
        note_id = client.post(
            f"/api/events/{event_id}/notes", json={"notes": [text]}
        ).get_json()["notes"][0]["id"]
        res = client.post(f"/api/notes/{note_id}/extract")
        assert res.status_code == 200, res.get_json()
        results[key] = res.get_json()["extraction"]
        print(f"\n--- {key} ---\n{json.dumps(results[key], indent=2)}")

    promise = results["promise_with_deadline"]
    assert "rahul" in (promise["person_name"] or "").lower()
    assert any("friday" in (a["deadline_phrase"] or "").lower() for a in promise["action_items"])

    # The note stops mid-sentence: the deadline must stay null, never "Friday".
    assert all(a["deadline_phrase"] is None for a in results["clipped_deadline"]["action_items"])

    assert results["no_followup"]["follow_up"] == "no"