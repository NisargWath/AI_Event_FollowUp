# PROJECT STATE: AI Post-Event Follow-Up Assistant

> Source of truth for progress. Update after every milestone. Never store secrets here.

## Project Overview
- **Project:** AI Post-Event Follow-Up Assistant (Kaboom AI take-home, Problem 3.3)
- **Repo:** https://github.com/NisargWath/kaboom-3.3-coep-642403014 (branch: main)
- **Problem:** Convert messy event notes into prioritized, grounded, editable follow-up email drafts. Drafts are never auto-sent.
- **Final goal:** Notes -> Gemini extraction -> CRM matching -> conversation grouping -> grounded drafts -> explainable priority -> human review -> export.
- **Stack:** Python 3.13, Flask, Jinja2/HTML/CSS/JS, Google Gemini API, Pydantic, SQLite (plain sqlite3), RapidFuzz, PyMuPDF, python-docx, EasyOCR, Whisper (optional), pytest.
- **Architecture:** Flask app factory (backend/), thin routes, business logic in service modules added per milestone.

## Development Status
- **Completed milestones:** M1 Backend Foundation; M2 Database and Synthetic CRM; M3 Note Ingestion and Preprocessing
- **Current milestone:** M4 Gemini information extraction (not started)
- **Working features:**
  - GET /api/health (reports database status, whether a Gemini key is set, never the key)
  - JSON error handling, centralized config and logging
  - SQLite schema (10 tables) with CHECK and foreign-key constraints
  - CRM seeding: python -m backend.seed [--reset]
  - Event and note API: POST/GET /api/events, POST/GET /api/events/<id>/notes (typed text, raw preserved + normalized copy)
  - Sample notes loader: python -m backend.load_samples
  - File uploads: POST /api/events/<id>/uploads (multipart field 'file', repeatable; .txt, .md, .pdf, .docx, and .png/.jpg/.jpeg via optional OCR)
- **Not yet implemented:** M4 through M12 (Gemini extraction, CRM matching, grouping, drafts, priority engine, review workflow, evaluation, frontend, README/demo)

## Repository Structure
- app.py: entry point
- backend/__init__.py: app factory; config.py, logging_config.py, errors.py
- backend/db.py: sqlite3 connection helpers (foreign keys ON)
- backend/schema.sql: all tables
- backend/seed.py: loads data/crm_seed.json into SQLite
- backend/routes/health.py: health endpoint
- backend/routes/notes.py: event and note endpoints
- backend/services/text_utils.py: normalize_text, split_notes
- backend/services/note_service.py: event and note business logic
- backend/load_samples.py: loads sample notes through the ingestion service
- backend/services/file_extraction.py: PDF (PyMuPDF), DOCX (python-docx), TXT/MD, image extraction
- backend/services/ocr_service.py: optional EasyOCR wrapper (lazy-loaded)
- requirements-ocr.txt: optional OCR dependency (pip install -r requirements-ocr.txt)
- data/crm_seed.json: 10 accounts, 28 contacts, 15 opportunities (fictional)
- data/sample_notes.json: 34 notes, 2 events (pipeline inputs)
- eval/expected_labels.json: answer key (note matches, 24 conversations); never shown to the pipeline
- tests/: test_health.py, test_database.py, test_seed.py
- docs/: architecture diagram PNGs (untracked until M12)

## Technical Decisions
- Package named backend/ (not app/) to avoid clashing with app.py.
- All env access centralized in backend/config.py.
- Plain sqlite3 with schema.sql, no ORM. Foreign keys enabled per connection.
- One draft per conversation enforced by UNIQUE(conversation_id).
- Prices require a currency (CHECK constraint); value_amount only lives in opportunities.
- Deadlines are kept as the note own wording, never converted to calendar dates.
- Only the CRM is seeded. Sample notes go through the real pipeline; expected answers are in eval/expected_labels.json.
- No vector DB or RAG: the CRM is structured, so SQLite plus deterministic matching.
- Normalization is conservative (whitespace, unicode, control chars only): no abbreviation expansion or spell fixing, so evidence stays traceable to the original wording.
- Notes: raw_text never modified; one request can hold many notes via a notes list or a text blob split on lines containing only ---; inserts are all-or-nothing.
- For M10: sample note ids (N01...) are not stored in the DB; the evaluation runner will ingest in a temp DB and map ids by insertion order.
- Uploads: files are processed in memory, originals are not stored; content is checked against extension; one bad file rejects the whole request; a file can hold several notes split on lines containing only ---.
- Scanned (text-less) PDFs and password-protected PDFs are rejected with a clear 422 message; DOCX has a 50 MB unpacked-size guard.
- Image OCR is an optional install; without it image uploads return a JSON 503 with install instructions. Notes from images get source_type 'image' so later stages can treat them as lower trust. Handwriting is read poorly; originals are not stored.
- Audio transcription (Whisper) deliberately skipped; voice-memo transcripts work as .txt uploads. Listed as a future improvement.
- Real OCR test runs only with RUN_OCR_TESTS=1 and EasyOCR installed (pytest marker 'ocr').
- Open decision for M7: whether drafts may quote CRM opportunity values (current lean: no, only the rep decides to state a number).

## Current Progress
- Latest session: M3 Part C (optional image OCR); also fixed requirements.txt (PyMuPDF, python-docx were missing).
- Commits: a567581 (M1), 4267173 (M2 schema), 99f4f36 (M2 seed data). All pushed.
- Tests executed: pytest: 107 passed, 1 skipped (real OCR test, needs RUN_OCR_TESTS=1)
- Dataset counts: 24 conversations, 8 multi-note, 10 need human review, 3 no-follow-up, 3 with contradictions.
- Known gaps: misspelled-name notes 2 (planned 3); unknown-contact notes 2 (planned 3). Can add in M10.
- Known bugs: none known.

## Next Steps
- **Next milestone:** M4 Gemini information extraction (Pydantic schema, prompts, validation, error handling)
- **First task on resume:** read this file, run git status, run python -m pytest, then start M4. Needs GEMINI_API_KEY in the local .env (never committed).
- **Commands:**
  - source venv/bin/activate
  - python -m pytest -v
  - python -m backend.seed --reset
  - python app.py

## Constraints
Backend-first; Python + Flask; Gemini API; SQLite; synthetic CRM data only; grounded outputs; human approval required; no automatic email sending; clean conventional commits; no secrets in Git.
