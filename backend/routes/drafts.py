from flask import Blueprint, current_app, jsonify, request

from ..db import get_db
from ..services import draft_service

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