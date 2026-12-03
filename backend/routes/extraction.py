from flask import Blueprint, current_app, jsonify, request

from ..db import get_db
from ..errors import ApiError
from ..services import extraction_service, note_service

extraction_bp = Blueprint("extraction", __name__)


def _force() -> bool:
    return request.args.get("force") == "1"




@extraction_bp.post("/api/notes/<int:note_id>/extraction/edit")
def edit_extraction_route(note_id):
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        raise ApiError("Request body must be a JSON object.")

    record_id = data.get("record_id")
    if isinstance(record_id, bool) or not isinstance(record_id, int) or record_id <= 0:
        raise ApiError("'record_id' must be a positive integer.")

    result = extraction_service.edit_extraction(
        get_db(),
        note_id,
        record_id,
        data.get("extraction"),
        data.get("note"),
    )
    return jsonify(result)


@extraction_bp.post("/api/notes/<int:note_id>/extract")
def extract_note_route(note_id):
    result = extraction_service.extract_note(
        get_db(), note_id, current_app.extensions["gemini"], force=_force()
    )
    record = result.record
    if record["status"] == "failed":
        raise ApiError(f"Extraction failed: {record['error_message']}", 502)
    return jsonify(record)


@extraction_bp.get("/api/notes/<int:note_id>/extraction")
def get_extraction_route(note_id):
    conn = get_db()
    note_service.get_note(conn, note_id)  # 404 if the note does not exist
    record = extraction_service.latest_record(conn, note_id)
    if record is None:
        raise ApiError("No extraction exists for this note yet.", 404)
    return jsonify(record)


@extraction_bp.post("/api/events/<int:event_id>/extract")
def extract_event_route(event_id):
    summary = extraction_service.extract_event(
        get_db(), event_id, current_app.extensions["gemini"], force=_force()
    )
    return jsonify(summary)