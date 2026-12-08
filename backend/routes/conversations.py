from flask import Blueprint, jsonify

from ..db import get_db
from ..services import conversation_service

conversations_bp = Blueprint("conversations", __name__)


@conversations_bp.post("/api/events/<int:event_id>/conversations/build")
def build_conversations(event_id):
    return jsonify(conversation_service.build_event(get_db(), event_id))

@conversations_bp.post("/api/events/<int:event_id>/conversations/sync")
def sync_conversations(event_id):
    return jsonify(conversation_service.sync_event(get_db(), event_id))

@conversations_bp.post("/api/events/<int:event_id>/conversations/refresh")
def refresh_conversations(event_id):
    return jsonify(conversation_service.refresh_event(get_db(), event_id))

@conversations_bp.get("/api/events/<int:event_id>/conversations")
def list_conversations(event_id):
    conversations = conversation_service.list_conversations(get_db(), event_id)
    return jsonify(event_id=event_id, count=len(conversations), conversations=conversations)


@conversations_bp.get("/api/conversations/<int:conversation_id>")
def get_conversation(conversation_id):
    return jsonify(conversation_service.get_conversation(get_db(), conversation_id))