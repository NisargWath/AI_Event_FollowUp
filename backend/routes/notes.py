
from flask import Blueprint, current_app, jsonify, request

from ..services import note_processing_service
from ..services import conversation_service
from ..db import get_db
from ..errors import ApiError
from ..services import note_service
from ..services.text_utils import split_notes

notes_bp = Blueprint("notes", __name__)


def _sync_processed_conversations(conn, event_id: int, processing):
    """Sync conversations only when at least one note was successfully matched."""
    if not processing:
        return None

    successful_matches = {
        "auto_matched",
        "needs_review",
        "no_match",
        "confirmed",
    }

    has_processed_note = any(
        item.get("extraction_status") == "valid"
        and item.get("matching_status") in successful_matches
        for item in processing.get("processed", [])
    )

    if not has_processed_note:
        return None

    try:
        result = conversation_service.sync_event(conn, event_id)

        return {
            "status": "synced",
            "count": result["count"],
            "created": result["created"],
            "updated": result["updated"],
            "skipped_notes": result["skipped_notes"],
        }

    except ApiError as exc:
        return {
            "status": "needs_review",
            "code": exc.status_code,
            "message": exc.message,
        }



def _json_body() -> dict:
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ApiError("Request body must be a JSON object.")
    return body


@notes_bp.post("/api/events")
def create_event():
    body = _json_body()
    event = note_service.create_event(
        get_db(), body.get("name"), body.get("event_date"), body.get("location")
    )
    return jsonify(event), 201


@notes_bp.get("/api/events")
def list_events():
    return jsonify(events=note_service.list_events(get_db()))


@notes_bp.get("/api/events/<int:event_id>")
def get_event(event_id):
    return jsonify(note_service.get_event(get_db(), event_id))

@notes_bp.post("/api/events/<int:event_id>/notes")
def add_notes(event_id):
    body = _json_body()
    has_text, has_notes = "text" in body, "notes" in body
    if has_text == has_notes:
        raise ApiError("Provide exactly one of 'text' or 'notes'.")

    if has_text:
        if not isinstance(body["text"], str):
            raise ApiError("'text' must be a string.")
        texts = split_notes(body["text"])
    else:
        if not isinstance(body["notes"], list):
            raise ApiError("'notes' must be a list of strings.")
        texts = body["notes"]

    conn = get_db()
    notes = note_service.add_notes(conn, event_id, texts)

    processing = None

    if current_app.config["AUTO_PROCESS_NOTES"]:
        processing = note_processing_service.process_notes(
            conn, notes, current_app.extensions["gemini"]
        )
    conversation_sync = _sync_processed_conversations(
        conn, event_id, processing
    )
    return jsonify(
        event_id=event_id,
        count=len(notes),
        notes=notes,
        processing=processing,
        conversation_sync=conversation_sync,
    ), 201


@notes_bp.get("/api/events/<int:event_id>/notes")
def list_notes(event_id):
    return jsonify(event_id=event_id, notes=note_service.list_notes(get_db(), event_id))

@notes_bp.post("/api/events/<int:event_id>/uploads")
def upload_files(event_id):
    uploads = [
        (f.filename, f.read())
        for f in request.files.getlist("file")
        if f and f.filename
    ]

    conn = get_db()
    notes = note_service.ingest_files(conn, event_id, uploads)

    processing = None

    if current_app.config["AUTO_PROCESS_NOTES"]:
        processing = note_processing_service.process_notes(
            conn, notes, current_app.extensions["gemini"]
        )
    conversation_sync = _sync_processed_conversations(
        conn, event_id, processing
    )
    return jsonify(
        event_id=event_id,
        count=len(notes),
        notes=notes,
        processing=processing,
        conversation_sync=conversation_sync,
    ), 201