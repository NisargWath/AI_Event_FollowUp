"""Reproducible offline evaluation of CRM matching, conversations and priority."""

import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

from backend.config import BASE_DIR
from backend.db import connect, init_db
from backend.services import matching_service, conversation_service, priority_service

# Reuse deterministic extraction snapshots used by regression tests.
sys.path.insert(0, str(BASE_DIR / "tests"))
from sample_snapshot import populate_database


EVAL_CASES = [
    "C01", "C03", "C04", "C05", "C06",
    "C07", "C08", "C09", "C10", "C14",
    "C15", "C17", "C18", "C23", "C24",
]

LABELS_PATH = BASE_DIR / "eval" / "expected_labels.json"
OUTPUT_PATH = BASE_DIR / "eval" / "results" / "latest.json"


def accuracy(correct, total):
    return round(correct / total * 100, 2) if total else 0.0


def record_check(checks, correct, total, field, got, want):
    passed = got == want
    checks[field] = passed
    total[field] += 1
    correct[field] += int(passed)


def main():
    labels = json.loads(LABELS_PATH.read_text(encoding="utf-8"))
    expected_notes = labels["notes"]
    expected_conversations = labels["conversations"]

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="kaboom_eval_") as temp_dir:
        db_path = str(Path(temp_dir) / "evaluation.db")
        init_db(db_path)
        conn = connect(db_path)

        try:
            populate_database(conn)

            # Run the actual application services.
            for event_id in (1, 2):
                matching_service.match_event(conn, event_id)
                conversation_service.build_event(conn, event_id)

            actual_conversations = {}
            for event_id in (1, 2):
                for conversation in conversation_service.list_conversations(conn, event_id):
                    note_keys = frozenset(
                        f"N{note_id:02d}"
                        for note_id in conversation["facts"]["note_ids"]
                    )
                    actual_conversations[note_keys] = conversation

            actual_priorities = {}
            for event_id in (1, 2):
                result = priority_service.get_queue(conn, event_id)
                for item in result["queue"]:
                    actual_priorities[item["conversation_id"]] = item["tier"]
                for item in result["not_queued"]:
                    actual_priorities[item["conversation_id"]] = "none"

            selected_note_ids = sorted({
                note_id
                for cid in EVAL_CASES
                for note_id in expected_conversations[cid]["notes"]
            })

            note_correct = Counter()
            note_total = Counter()
            note_results = []

            # Evaluate CRM matching with status-appropriate metrics.
            for note_key in selected_note_ids:
                note_label = expected_notes[note_key]
                note_id = int(note_key[1:])
                actual = matching_service.get_match(conn, note_id)

                checks = {}

                record_check(
                    checks, note_correct, note_total,
                    "match_status", actual["status"], note_label["match_status"]
                )

                candidate_ids = [
                    candidate.get("contact_id")
                    for candidate in actual.get("candidates", [])
                ]

                if actual["status"] == "auto_matched":
                    record_check(
                        checks, note_correct, note_total,
                        "auto_match_contact_id",
                        actual["contact_id"], note_label["contact_id"]
                    )
                    record_check(
                        checks, note_correct, note_total,
                        "auto_match_account_id",
                        actual["account_id"], note_label["account_id"]
                    )


                elif actual["status"] == "needs_review":
                    record_check(
                        checks, note_correct, note_total,
                        "safe_handoff",
                        actual["contact_id"], None
                    )

                    if note_label["contact_id"] is not None:
                        record_check(
                            checks, note_correct, note_total,
                            "candidate_recall",
                            note_label["contact_id"] in candidate_ids,
                            True
                        )



                note_results.append({
                    "note_id": note_key,
                    "actual": {
                        "match_status": actual["status"],
                        "contact_id": actual["contact_id"],
                        "account_id": actual["account_id"],
                        "candidate_contact_ids": candidate_ids,
                    },
                    "expected": {
                        "match_status": note_label["match_status"],
                        "contact_id": note_label["contact_id"],
                        "account_id": note_label["account_id"],
                    },
                    "checks": checks,
                    "passed": all(checks.values()),
                })

            # Evaluate conversations by exact note membership.
            conversation_correct = Counter()
            conversation_total = Counter()
            conversation_results = []

            for cid in EVAL_CASES:
                expected = expected_conversations[cid]
                key = frozenset(expected["notes"])
                actual = actual_conversations.get(key)

                if actual is None:
                    conversation_results.append({
                        "case_id": cid,
                        "expected_notes": expected["notes"],
                        "actual": None,
                        "passed": False,
                        "error": "Expected conversation grouping was not produced.",
                    })
                    conversation_total["grouping"] += 1
                    continue

                actual_tier = actual_priorities.get(actual["id"], "missing")

                comparisons = {
                    "grouping": (
                        sorted(f"N{n:02d}" for n in actual["facts"]["note_ids"]),
                        sorted(expected["notes"]),
                    ),
                    "followup_required": (
                        actual["followup_required"],
                        expected["followup_required"],
                    ),
                    "needs_human_review": (
                        actual["needs_human_review"],
                        expected["needs_human_review"],
                    ),
                    "has_conflict": (
                        actual["has_conflict"],
                        expected["has_conflict"],
                    ),
                    "priority_tier": (
                        actual_tier,
                        expected["priority_tier"],
                    ),
                }

                checks = {}
                for field, (got, want) in comparisons.items():
                    record_check(
                        checks, conversation_correct, conversation_total,
                        field, got, want
                    )

                conversation_results.append({
                    "case_id": cid,
                    "notes": sorted(expected["notes"]),
                    "actual": {
                        "followup_required": actual["followup_required"],
                        "needs_human_review": actual["needs_human_review"],
                        "has_conflict": actual["has_conflict"],
                        "priority_tier": actual_tier,
                    },
                    "expected": {
                        "followup_required": expected["followup_required"],
                        "needs_human_review": expected["needs_human_review"],
                        "has_conflict": expected["has_conflict"],
                        "priority_tier": expected["priority_tier"],
                    },
                    "checks": checks,
                    "passed": all(checks.values()),
                })

            report = {
                "evaluation": "Kaboom AI offline pipeline evaluation",
                "version": labels["version"],
                "method": (
                    "Deterministic extraction snapshots; real matching, "
                    "conversation and priority services"
                ),
                "selected_cases": EVAL_CASES,
                "case_count": len(EVAL_CASES),
                "note_count": len(selected_note_ids),
                "note_metrics": {
                    field: {
                        "correct": note_correct[field],
                        "total": note_total[field],
                        "accuracy_percent": accuracy(
                            note_correct[field], note_total[field]
                        ),
                    }
                    for field in note_total
                },
                "conversation_metrics": {
                    field: {
                        "correct": conversation_correct[field],
                        "total": conversation_total[field],
                        "accuracy_percent": accuracy(
                            conversation_correct[field],
                            conversation_total[field],
                        ),
                    }
                    for field in conversation_total
                },
                "note_results": note_results,
                "conversation_results": conversation_results,
            }

            OUTPUT_PATH.write_text(
                json.dumps(report, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

            print("\nKABOOM AI — OFFLINE EVALUATION")
            print("=" * 42)
            print(f"Selected cases: {len(EVAL_CASES)}")
            print(f"Notes evaluated: {len(selected_note_ids)}")

            print("\nCRM MATCHING")
            for field, metric in report["note_metrics"].items():
                print(
                    f"{field}: {metric['correct']}/{metric['total']} "
                    f"({metric['accuracy_percent']}%)"
                )

            print("\nCONVERSATION PIPELINE")
            for field, metric in report["conversation_metrics"].items():
                print(
                    f"{field}: {metric['correct']}/{metric['total']} "
                    f"({metric['accuracy_percent']}%)"
                )

            failures = [
                item for item in note_results + conversation_results
                if not item["passed"]
            ]

            failed_checks = sum(
                1
                for item in note_results + conversation_results
                for passed in item.get("checks", {}).values()
                if not passed
            )

            print(f"\nFailed note/conversation records: {len(failures)}")
            print(f"Failed individual checks: {failed_checks}")

            for item in failures:
                print(
                    f"- {item.get('note_id', item.get('case_id'))}: "
                    f"{item.get('error', item.get('checks'))}"
                )

            print(f"\nFull JSON report: {OUTPUT_PATH.relative_to(BASE_DIR)}")

        finally:
            conn.close()


if __name__ == "__main__":
    main()
