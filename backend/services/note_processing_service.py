
"""Automatically process newly created notes."""

import logging

from ..errors import ApiError
from . import extraction_service, matching_service

logger = logging.getLogger(__name__)


def process_note(conn, note_id: int, gemini) -> dict:
    """Extract a note and match it against the CRM."""

    result = extraction_service.extract_note(conn, note_id, gemini)
    record = result.record

    if record["status"] != "valid":
        return {
            "note_id": note_id,
            "extraction_status": record["status"],
            "extraction_error": record.get("error_message"),
            "matching_status": "not_processed",
        }

    match = matching_service.match_note(conn, note_id)

    return {
        "note_id": note_id,
        "extraction_status": record["status"],
        "matching_status": match["status"],
        "confidence": match["confidence"],
    }


def process_notes(conn, notes: list[dict], gemini) -> dict:
    """Process notes independently and report expected processing failures."""

    results = []

    for note in notes:
        try:
            results.append(process_note(conn, note["id"], gemini))

        except ApiError as exc:
            logger.warning(
                "Automatic processing failed for note %s: %s",
                note["id"],
                exc.message,
            )
            results.append({
                "note_id": note["id"],
                "extraction_status": "error",
                "matching_status": "not_processed",
                "error": exc.message,
                "error_code": exc.status_code,
            })

    return {
        "count": len(results),
        "processed": results,
    }
