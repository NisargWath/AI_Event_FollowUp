from flask import Blueprint, jsonify
from ..errors import ApiError
from flask import request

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




@matching_bp.post("/api/notes/<int:note_id>/match/confirm")
def confirm_match(note_id):
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        raise ApiError("Request body must be a JSON object.")

    resolution = data.get("resolution")

    if resolution == "not_in_crm":
        if "contact_id" in data:
            raise ApiError(
                "Cannot provide contact_id when resolution is not_in_crm."
            )

        if "new_contact" not in data:
            raise ApiError("'new_contact' is required.")

        result = matching_service.confirm_match(
            get_db(),
            note_id,
            new_contact=data["new_contact"],
            note=data.get("note"),
        )

    else:
        if resolution is not None:
            raise ApiError("Invalid resolution.")

        if "new_contact" in data:
            raise ApiError(
                "Cannot provide new_contact when confirming an existing contact."
            )

        result = matching_service.confirm_match(
            get_db(),
            note_id,
            contact_id=data.get("contact_id"),
            note=data.get("note"),
        )

    return jsonify(result), 200


@matching_bp.get("/api/crm/contacts")
def search_contacts():
    query = request.args.get("q", "")

    results = matching_service.search_contacts(
        get_db(),
        query,
    )

    return jsonify({
        "count": len(results),
        "contacts": results,
    })