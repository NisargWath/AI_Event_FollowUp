"""Note -> Gemini -> schema validation -> verification -> storage."""
import json
import logging
from dataclasses import dataclass

from pydantic import ValidationError

from ..errors import ApiError
from . import note_service
from .extraction_prompt import PROMPT_VERSION, SYSTEM_INSTRUCTION, build_user_prompt
from .extraction_schema import NoteExtraction
from .extraction_verifier import verify_extraction
from .gemini_client import (
    GeminiNotConfiguredError,
    GeminiRequestError,
    GeminiResponseError,
    GeminiTransientError,
)

logger = logging.getLogger(__name__)

MAX_PARSE_ATTEMPTS = 2  # one retry when the model returns unusable output


@dataclass
class ExtractionResult:
    record: dict
    transient_failure: bool = False


def _short(exc, limit: int = 300) -> str:
    return " ".join(str(exc).split())[:limit]


def _row_to_record(row) -> dict:
    record = dict(row)
    record.pop("raw_response", None)
    record["extraction"] = json.loads(record.pop("extraction_json")) or None
    return record


def get_record(conn, record_id: int) -> dict:
    row = conn.execute("SELECT * FROM extracted_records WHERE id = ?", (record_id,)).fetchone()
    return _row_to_record(row)


def latest_record(conn, note_id: int):
    """Most recent usable (valid or human-edited) extraction for a note, or None."""
    row = conn.execute(
        "SELECT * FROM extracted_records WHERE note_id = ? AND status IN ('valid', 'edited') "
        "ORDER BY id DESC LIMIT 1",
        (note_id,),
    ).fetchone()
    return _row_to_record(row) if row else None


def edit_extraction(conn, note_id: int, record_id: int, extraction_data: dict, review_note: str) -> dict:
    """Append a human-edited extraction and audit the change."""
    note = note_service.get_note(conn, note_id)

    if not isinstance(review_note, str) or not review_note.strip():
        raise ApiError("A review note is required.")

    current = latest_record(conn, note_id)

    if current is None:
        raise ApiError("No usable extraction exists for this note.", 404)

    if current["id"] != record_id:
        raise ApiError(
            "This extraction is outdated. Fetch the latest extraction before editing.",
            409,
        )

    if not isinstance(extraction_data, dict):
        raise ApiError("'extraction' must be an object.")

    try:
        parsed = NoteExtraction.model_validate(extraction_data)
    except ValidationError as exc:
        raise ApiError(f"Invalid extraction data: {_short(exc)}") from exc

    verified = verify_extraction(parsed, note["normalized_text"])

    old_value = {
        "record_id": current["id"],
        "extraction": current["extraction"],
    }
    new_value = {
        "supersedes_record_id": current["id"],
        "extraction": verified.model_dump(mode="json"),
    }

    with conn:
        cursor = conn.execute(
            """
            INSERT INTO extracted_records (
                supersedes_record_id,
                note_id,
                model_name,
                prompt_version,
                extraction_json,
                raw_response,
                status,
                error_message
            )
            VALUES (?, ?, ?, ?, ?, NULL, 'edited', NULL)
            """,
            (
                current["id"],
                note_id,
                "human",
                current["prompt_version"],
                verified.model_dump_json(),
            ),
        )
        new_record_id = cursor.lastrowid

        conn.execute(
            """
            INSERT INTO review_decisions (
                entity_type, entity_id, action, old_value, new_value, note
            )
            VALUES ('extracted_record', ?, 'edit', ?, ?, ?)
            """,
            (
                new_record_id,
                json.dumps(old_value),
                json.dumps(new_value),
                review_note.strip(),
            ),
        )

    result = get_record(conn, new_record_id)
    result["rebuild_required"] = True
    return result



def _reusable_record(conn, note_id: int, model: str):
    row = conn.execute(
        "SELECT * FROM extracted_records WHERE note_id = ? AND status = 'valid' "
        "AND model_name = ? AND prompt_version = ? ORDER BY id DESC LIMIT 1",
        (note_id, model, PROMPT_VERSION),
    ).fetchone()
    return _row_to_record(row) if row else None


def _store(conn, note_id, model, status, extraction_json, raw, error) -> dict:
    with conn:
        cur = conn.execute(
            "INSERT INTO extracted_records "
            "(note_id, model_name, prompt_version, extraction_json, raw_response, status, error_message) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (note_id, model, PROMPT_VERSION, extraction_json, raw, status, error),
        )
    return get_record(conn, cur.lastrowid)


def extract_note(conn, note_id: int, gemini, force: bool = False) -> ExtractionResult:
    note = note_service.get_note(conn, note_id)  # 404 if missing
    if not force:
        existing = _reusable_record(conn, note_id, gemini.model)
        if existing:
            return ExtractionResult(existing)

    source_text = note["normalized_text"]
    user_prompt = build_user_prompt(source_text)
    raw = None
    last_error = "unknown error"
    transient = False

    for _ in range(MAX_PARSE_ATTEMPTS):
        try:
            raw = gemini.generate_json(SYSTEM_INSTRUCTION, user_prompt, NoteExtraction)
            parsed = NoteExtraction.model_validate_json(raw)
        except GeminiNotConfiguredError as exc:
            raise ApiError(str(exc), 503)
        except GeminiRequestError as exc:
            raise ApiError(f"Gemini rejected the request: {exc}", 502)
        except GeminiTransientError as exc:
            last_error, transient = str(exc), True
            break
        except (GeminiResponseError, ValidationError) as exc:
            last_error = f"invalid model output: {_short(exc)}"
            logger.warning("Note %s: %s", note_id, last_error)
            continue
        else:
            cleaned = verify_extraction(parsed, source_text)
            record = _store(
                conn, note_id, gemini.model, "valid", cleaned.model_dump_json(), raw, None
            )
            return ExtractionResult(record)

    record = _store(conn, note_id, gemini.model, "failed", "{}", raw, last_error)
    return ExtractionResult(record, transient_failure=transient)


def extract_event(conn, event_id: int, gemini, force: bool = False) -> dict:
    """Extract every note of an event, one at a time.

    Stops early on a persistent rate-limit or outage so the quota is not hammered.
    """
    note_service.get_event(conn, event_id)  # 404 if missing
    results = []
    counts = {"valid": 0, "failed": 0, "reused": 0, "skipped": 0}
    stopped_early = False

    for note in note_service.list_notes(conn, event_id):
        note_id = note["id"]
        if stopped_early:
            results.append({"note_id": note_id, "status": "skipped"})
            counts["skipped"] += 1
            continue
        if not force:
            existing = _reusable_record(conn, note_id, gemini.model)
            if existing:
                results.append({"note_id": note_id, "status": "reused", "record_id": existing["id"]})
                counts["reused"] += 1
                continue

        result = extract_note(conn, note_id, gemini, force=force)
        record = result.record
        results.append({
            "note_id": note_id,
            "status": record["status"],
            "record_id": record["id"],
            "error": record["error_message"],
        })
        counts[record["status"]] += 1
        if result.transient_failure:
            stopped_early = True

    return {"event_id": event_id, "stopped_early": stopped_early, **counts, "results": results}