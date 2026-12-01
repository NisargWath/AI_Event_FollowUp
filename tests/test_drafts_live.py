"""Live check: real Gemini writes drafts for the 21 sample conversations that need a follow-up.

Run with:
    DRAFT_LIVE_DB=/tmp/draft_live.db RUN_GEMINI_TESTS=1 python -m pytest tests/test_drafts_live.py -v -s

With DRAFT_LIVE_DB set, the database is kept between runs, so a run that stops on the free-tier
quota can simply be repeated later: drafts already written are reused. Without it a temporary
database is used. It prints how often the first attempt broke a rule: the honest measure of how
well the model sticks to the facts without the verifier.
"""
import os

import pytest
from sample_snapshot import populate_database

from backend.config import Config
from backend.db import connect, init_db
from backend.services import conversation_service, matching_service
from backend.services.draft_builder import SKELETON
from backend.services.draft_service import generate_event, list_drafts
from backend.services.draft_verifier import verify_body
from backend.services.gemini_client import GeminiClient

pytestmark = [
    pytest.mark.gemini,
    pytest.mark.skipif(
        os.getenv("RUN_GEMINI_TESTS") != "1" or not Config.GEMINI_API_KEY,
        reason="needs RUN_GEMINI_TESTS=1 and GEMINI_API_KEY",
    ),
]


def test_live_drafts_for_all_sample_conversations(tmp_path):
    path = os.getenv("DRAFT_LIVE_DB") or str(tmp_path / "live.db")
    fresh = not os.path.exists(path)
    init_db(path)
    conn = connect(path)
    if fresh:
        populate_database(conn)
        for event_id in (1, 2):
            matching_service.match_event(conn, event_id)
            conversation_service.build_event(conn, event_id)

    gemini = GeminiClient(
        api_key=Config.GEMINI_API_KEY, model=Config.GEMINI_MODEL,
        timeout_seconds=Config.GEMINI_TIMEOUT_SECONDS, max_attempts=Config.GEMINI_MAX_ATTEMPTS,
        min_interval_seconds=Config.GEMINI_MIN_INTERVAL_SECONDS,
        max_retry_wait_seconds=Config.GEMINI_MAX_RETRY_WAIT_SECONDS,
    )
    stopped = False
    for event_id in (1, 2):
        summary = generate_event(conn, event_id, gemini)
        stopped = stopped or summary["stopped_early"]

    drafts = {d["conversation_id"]: d for e in (1, 2) for d in list_drafts(conn, e)}

    clean_first_try = rewritten = fallback = 0
    print()
    for cid, draft in sorted(drafts.items()):
        g = draft["grounding"]
        if g["method"] == "gemini" and g["attempts"] == 1:
            clean_first_try += 1
        elif g["method"] == "gemini":
            rewritten += 1
        elif g["method"] == "template_fallback":
            fallback += 1
        print(f"conv {cid:>2} | {g['method']:<17} | attempts={g['attempts']} | first-attempt violations: {g['first_attempt_violations']}")
        if g["warnings"]:
            print(f"         warnings: {g['warnings']}")
        if g["paragraphs"] != [{"text": SKELETON, "cites": []}]:
            event = draft["subject"].removeprefix("Following up from ")
            assert verify_body(g["paragraphs"], g["facts"], event) == [], cid
    print(f"\n{len(drafts)} of 21 drafts exist | clean on the first try: {clean_first_try}, "
          f"rewritten once: {rewritten}, template fallback: {fallback}")

    for cid in (1, 4, 6):
        if cid in drafts:
            print(f"\n===== conversation {cid} =====\n{drafts[cid]['subject']}\n\n{drafts[cid]['body']}")

    if 6 in drafts:
        withheld_body = drafts[6]["body"].lower()
        assert "monday" not in withheld_body and "thursday" not in withheld_body
    for cid, draft in drafts.items():
        text = draft["body"].lower()
        for forbidden in ("35k", "50k", "budget", "1200000", "1,200,000"):
            assert forbidden not in text, (cid, forbidden)

    if stopped or len(drafts) < 21:
        pytest.skip(f"Gemini quota ran out after {len(drafts)} of 21 drafts; run again to resume "
                    "(set DRAFT_LIVE_DB to keep the drafts between runs)")
    assert len(drafts) == 21