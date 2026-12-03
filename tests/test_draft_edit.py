
import json

import pytest

from backend.errors import ApiError
from backend.services.draft_service import generate_draft, edit_draft
from test_draft_service import FakeGemini, conn


def test_edit_draft_updates_content_and_creates_audit(conn):
    original = generate_draft(conn, 1, FakeGemini())

    updated = edit_draft(
        conn,
        1,
        "Updated subject",
        "Updated email body.",
        "Corrected wording after reviewing the notes.",
    )

    assert updated["id"] == original["id"]
    assert updated["subject"] == "Updated subject"
    assert updated["body"] == "Updated email body."
    assert updated["status"] == "draft"

    audit = conn.execute(
        "SELECT * FROM review_decisions WHERE entity_type = 'draft' AND entity_id = ?",
        (original["id"],),
    ).fetchone()

    assert audit["action"] == "edit"
    assert json.loads(audit["old_value"]) == {
        "subject": original["subject"],
        "body": original["body"],
    }
    assert json.loads(audit["new_value"]) == {
        "subject": "Updated subject",
        "body": "Updated email body.",
    }
    assert audit["note"] == "Corrected wording after reviewing the notes."


def test_edit_missing_draft_returns_404(conn):
    with pytest.raises(ApiError) as exc:
        edit_draft(conn, 1, "Subject", "Body", "Review note.")

    assert exc.value.status_code == 404


@pytest.mark.parametrize(
    "subject,body,note",
    [
        (" ", "Body", "Reason"),
        ("Subject", " ", "Reason"),
        ("Subject", "Body", " "),
    ],
)
def test_edit_requires_non_empty_fields(conn, subject, body, note):
    generate_draft(conn, 1, FakeGemini())

    with pytest.raises(ApiError) as exc:
        edit_draft(conn, 1, subject, body, note)

    assert exc.value.status_code == 400


@pytest.mark.parametrize("status", ["approved", "sent", "rejected"])
def test_non_draft_status_cannot_be_edited(conn, status):
    draft = generate_draft(conn, 1, FakeGemini())

    conn.execute(
        "UPDATE followup_drafts SET status = ? WHERE id = ?",
        (status, draft["id"]),
    )
    conn.commit()

    with pytest.raises(ApiError) as exc:
        edit_draft(conn, 1, "Subject", "Body", "Reason")

    assert exc.value.status_code == 409


def test_audit_failure_rolls_back_draft_edit(conn):
    original = generate_draft(conn, 1, FakeGemini())

    conn.execute(
        """
        CREATE TRIGGER fail_draft_audit
        BEFORE INSERT ON review_decisions
        WHEN NEW.entity_type = 'draft'
        BEGIN
            SELECT RAISE(ABORT, 'Simulated audit failure');
        END;
        """
    )
    conn.commit()

    with pytest.raises(Exception, match="Simulated audit failure"):
        edit_draft(conn, 1, "Changed subject", "Changed body", "Reason")

    unchanged = conn.execute(
        "SELECT subject, body FROM followup_drafts WHERE id = ?",
        (original["id"],),
    ).fetchone()

    assert unchanged["subject"] == original["subject"]
    assert unchanged["body"] == original["body"]

    audit_count = conn.execute(
        "SELECT COUNT(*) FROM review_decisions WHERE entity_type = 'draft'"
    ).fetchone()[0]

    assert audit_count == 0



