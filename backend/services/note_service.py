"""Business logic for events and notes. Routes stay thin and call these."""
import re
from dataclasses import dataclass
from datetime import date

from ..errors import ApiError
from .file_extraction import extract_text
from .text_utils import normalize_text, split_notes

MAX_NOTE_CHARS = 20_000
MAX_NOTES_PER_REQUEST = 100
MAX_FILES_PER_REQUEST = 10
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass
class NoteBatch:
    """Notes that share one source: typed text, or a single uploaded file."""
    texts: list
    source_type: str = "typed"
    source_filename: str | None = None


def _clean_text(value, field: str, max_len: int, required: bool):
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise ApiError(f"'{field}' is required.")
        return None
    if not isinstance(value, str):
        raise ApiError(f"'{field}' must be a string.")
    value = value.strip()
    if len(value) > max_len:
        raise ApiError(f"'{field}' must be at most {max_len} characters.")
    return value


def _clean_date(value):
    value = _clean_text(value, "event_date", 10, required=False)
    if value is None:
        return None
    if not _DATE_RE.match(value):
        raise ApiError("'event_date' must be in YYYY-MM-DD format.")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ApiError("'event_date' is not a valid calendar date.")
    return value


# ---------- events ----------

def create_event(conn, name, event_date=None, location=None) -> dict:
    name = _clean_text(name, "name", 200, required=True)
    event_date = _clean_date(event_date)
    location = _clean_text(location, "location", 200, required=False)
    with conn:
        cur = conn.execute(
            "INSERT INTO event_sessions (name, event_date, location) VALUES (?, ?, ?)",
            (name, event_date, location),
        )
    return get_event(conn, cur.lastrowid)


def get_event(conn, event_id: int) -> dict:
    row = conn.execute("SELECT * FROM event_sessions WHERE id = ?", (event_id,)).fetchone()
    if row is None:
        raise ApiError(f"Event {event_id} not found.", 404)
    return dict(row)


def list_events(conn) -> list[dict]:
    rows = conn.execute(
        """
        SELECT e.*, COUNT(n.id) AS note_count
        FROM event_sessions e
        LEFT JOIN event_notes n ON n.event_id = e.id
        GROUP BY e.id
        ORDER BY e.id
        """
    ).fetchall()
    return [dict(r) for r in rows]


# ---------- notes ----------

def get_note(conn, note_id: int) -> dict:
    row = conn.execute("SELECT * FROM event_notes WHERE id = ?", (note_id,)).fetchone()
    if row is None:
        raise ApiError(f"Note {note_id} not found.", 404)
    return dict(row)


def _prepare_notes(texts, prefix: str = "") -> list[tuple[str, str]]:
    """Validate and normalize. Returns (raw, normalized) pairs, or raises."""
    if not isinstance(texts, list) or not texts:
        raise ApiError(f"{prefix}At least one non-empty note is required.")
    if len(texts) > MAX_NOTES_PER_REQUEST:
        raise ApiError(f"{prefix}At most {MAX_NOTES_PER_REQUEST} notes per request.")

    prepared = []
    for i, raw in enumerate(texts, start=1):
        if not isinstance(raw, str):
            raise ApiError(f"{prefix}Note {i} must be a string.")
        if len(raw) > MAX_NOTE_CHARS:
            raise ApiError(f"{prefix}Note {i} exceeds {MAX_NOTE_CHARS} characters.")
        normalized = normalize_text(raw)
        if not normalized:
            raise ApiError(f"{prefix}Note {i} is empty.")
        prepared.append((raw, normalized))
    return prepared


def add_note_batches(conn, event_id: int, batches: list[NoteBatch]) -> list[dict]:
    """Validate every batch first, then insert everything in one transaction."""
    get_event(conn, event_id)  # 404 if the event does not exist
    if not batches:
        raise ApiError("Nothing to add.")

    prepared = []
    total = 0
    for batch in batches:
        prefix = f"{batch.source_filename}: " if batch.source_filename else ""
        pairs = _prepare_notes(batch.texts, prefix)
        total += len(pairs)
        prepared.append((batch, pairs))
    if total > MAX_NOTES_PER_REQUEST:
        raise ApiError(f"At most {MAX_NOTES_PER_REQUEST} notes per request.")

    ids = []
    with conn:
        for batch, pairs in prepared:
            for raw, normalized in pairs:
                cur = conn.execute(
                    "INSERT INTO event_notes "
                    "(event_id, source_type, source_filename, raw_text, normalized_text) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (event_id, batch.source_type, batch.source_filename, raw, normalized),
                )
                ids.append(cur.lastrowid)
    return [get_note(conn, note_id) for note_id in ids]


def add_notes(conn, event_id: int, texts, source_type: str = "typed",
              source_filename: str | None = None) -> list[dict]:
    return add_note_batches(conn, event_id, [NoteBatch(texts, source_type, source_filename)])


def ingest_files(conn, event_id: int, files: list[tuple[str, bytes]]) -> list[dict]:
    """files: list of (filename, content). All files succeed or none are saved."""
    get_event(conn, event_id)
    if not files:
        raise ApiError("Attach at least one file in the 'file' form field.")
    if len(files) > MAX_FILES_PER_REQUEST:
        raise ApiError(f"At most {MAX_FILES_PER_REQUEST} files per request.")

    batches = []
    for filename, data in files:
        extracted = extract_text(filename, data)
        batches.append(
            NoteBatch(split_notes(extracted.text), extracted.source_type, extracted.filename)
        )
    return add_note_batches(conn, event_id, batches)


def list_notes(conn, event_id: int) -> list[dict]:
    get_event(conn, event_id)
    rows = conn.execute(
        "SELECT * FROM event_notes WHERE event_id = ? ORDER BY id", (event_id,)
    ).fetchall()
    return [dict(r) for r in rows]