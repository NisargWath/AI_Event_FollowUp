from flask import Blueprint, jsonify

from ..db import get_db
from ..services import matching_service

matching_bp = Blueprint("matching", __name__)


@matching_bp.post("/api/notes/<int:note_id>/match")
def match_note(note_id):
    return jsonify(matching_service.match_note(get_db(), note_id))


@matching_bp.get("/api/notes/<int:note_id>/match")
def get_match(note_id):
    return jsonify(matching_service.get_match(get_db(), note_id))


@matching_bp.post("/api/events/<int:event_id>/match")
def match_event(event_id):
    return jsonify(matching_service.match_event(get_db(), event_id))