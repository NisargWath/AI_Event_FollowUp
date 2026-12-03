import csv
import io

from flask import Blueprint, current_app, jsonify, request, Response

from ..db import get_db
from ..services import draft_service, priority_service
from ..errors import ApiError
drafts_bp = Blueprint("drafts", __name__)


def _mode() -> str:
    return request.args.get("mode", "gemini")


@drafts_bp.post("/api/conversations/<int:conversation_id>/draft")
def generate_draft(conversation_id):
    draft = draft_service.generate_draft(
        get_db(), conversation_id, current_app.extensions["gemini"], _mode()
    )
    return jsonify(draft)


@drafts_bp.get("/api/conversations/<int:conversation_id>/draft")
def get_draft(conversation_id):
    return jsonify(draft_service.get_draft(get_db(), conversation_id))


@drafts_bp.put("/api/conversations/<int:conversation_id>/draft")
def edit_draft(conversation_id):
    data = request.get_json(silent=True)

    if not isinstance(data, dict):

        raise ApiError("Request body must be a JSON object.")

    draft = draft_service.edit_draft(
        get_db(),
        conversation_id,
        data.get("subject"),
        data.get("body"),
        data.get("review_note"),
    )
    return jsonify(draft)


@drafts_bp.post("/api/conversations/<int:conversation_id>/draft/approve")
def approve_draft(conversation_id):
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        raise ApiError("Request body must be a JSON object.")

    draft = draft_service.approve_draft(
        get_db(),
        conversation_id,
        data.get("review_note"),
    )
    return jsonify(draft)


@drafts_bp.post("/api/conversations/<int:conversation_id>/draft/reject")
def reject_draft(conversation_id):
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        raise ApiError("Request body must be a JSON object.")

    draft = draft_service.reject_draft(
        get_db(),
        conversation_id,
        data.get("review_note"),
    )
    return jsonify(draft)


@drafts_bp.post("/api/conversations/<int:conversation_id>/draft/mark-sent")
def mark_draft_sent(conversation_id):
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        raise ApiError("Request body must be a JSON object.")

    draft = draft_service.mark_draft_sent(
        get_db(),
        conversation_id,
        data.get("review_note"),
    )
    return jsonify(draft)

@drafts_bp.post("/api/events/<int:event_id>/drafts")
def generate_event_drafts(event_id):
    summary = draft_service.generate_event(
        get_db(), event_id, current_app.extensions["gemini"], _mode(),
        force=request.args.get("force") == "1",
    )
    return jsonify(summary)


@drafts_bp.get("/api/events/<int:event_id>/drafts")
def list_drafts(event_id):
    drafts = draft_service.list_drafts(get_db(), event_id)
    return jsonify(event_id=event_id, count=len(drafts), drafts=drafts)

@drafts_bp.get("/api/events/<int:event_id>/drafts/export")
def export_event_drafts(event_id):
    conn = get_db()
    priority_service.get_queue(conn, event_id)
    drafts = draft_service.list_drafts(conn, event_id)

    output = io.StringIO()
    fieldnames = [
        "id",
        "conversation_id",
        "subject",
        "body",
        "status",
        "priority_score",
        "priority_reason",
        "created_at",
        "updated_at",
    ]

    writer = csv.DictWriter(output, fieldnames=fieldnames)
    writer.writeheader()

    for draft in drafts:
        writer.writerow({
            field: draft.get(field, "")
            for field in fieldnames
        })

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename=event_{event_id}_drafts.csv"
        },
    )