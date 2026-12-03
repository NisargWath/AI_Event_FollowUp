from flask import Blueprint, jsonify

from ..db import get_db
from ..services import priority_service

priority_bp = Blueprint("priority", __name__)


@priority_bp.get("/api/events/<int:event_id>/queue")
def get_queue(event_id):
    return jsonify(priority_service.get_queue(get_db(), event_id))


@priority_bp.get("/api/conversations/<int:conversation_id>/priority")
def get_priority(conversation_id):
    return jsonify(priority_service.get_priority(get_db(), conversation_id))