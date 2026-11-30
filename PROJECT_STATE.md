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
- **Completed milestones:** M1 Backend Foundation; M2 Database and Synthetic CRM; M3 Note Ingestion and Preprocessing; M4 Gemini Structured Extraction; M5 CRM Matching; M6 Conversation Grouping
- **Current milestone:** M7 Grounded draft generation (not started)
- **Working features:**
  - GET /api/health (reports database status, whether a Gemini key is set, never the key)
  - JSON error handling, centralized config and logging
  - SQLite schema (10 tables) with CHECK and foreign-key constraints
  - CRM seeding: python -m backend.seed [--reset]
  - Event and note API: POST/GET /api/events, POST/GET /api/events/<id>/notes (typed text, raw preserved + normalized copy)
  - Sample notes loader: python -m backend.load_samples
  - File uploads: POST /api/events/<id>/uploads (multipart field 'file', repeatable; .txt, .md, .pdf, .docx, and .png/.jpg/.jpeg via optional OCR)
  - Extraction: POST /api/notes/<id>/extract[?force=1], GET /api/notes/<id>/extraction, POST /api/events/<id>/extract[?force=1]
  - CRM matching: POST/GET /api/notes/<id>/match, POST /api/events/<id>/match (deterministic, no LLM)
  - Conversations: POST /api/events/<id>/conversations/build, GET /api/events/<id>/conversations, GET /api/conversations/<id>
- **Not yet implemented:** M5 through M12 (CRM matching, grouping, drafts, priority engine, review workflow, evaluation, frontend, README/demo)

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
- backend/services/extraction_schema.py: Pydantic schema (NoteExtraction)
- backend/services/extraction_prompt.py: prompt text, PROMPT_VERSION
- backend/services/extraction_verifier.py: checks model output against the source note
- backend/services/gemini_client.py: google-genai wrapper (JSON output, retries, error types)
- backend/services/extraction_service.py: note -> Gemini -> validate -> verify -> store
- backend/routes/extraction.py: extraction endpoints
- backend/check_gemini.py: connectivity check (python -m backend.check_gemini [model])
- backend/services/crm_matcher.py: pure matching rules (RapidFuzz), thresholds as constants
- backend/services/matching_service.py: loads CRM, matches the latest extraction, stores crm_matches
- backend/routes/matching.py: matching endpoints
- backend/services/conversation_rules.py: pure rules (same-action test, amounts, negation, contradiction detection)
- backend/services/conversation_builder.py: pure grouping of notes into conversations and merging of facts
- backend/services/conversation_service.py: loads extractions and matches, stores conversations
- backend/routes/conversations.py: conversation endpoints
- tests/sample_snapshot.py: snapshot of real extractor and matcher output for the 34 sample notes (regression tests)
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
- Gemini: default model gemini-3.5-flash-lite (gemini-2.5-flash is no longer available to new keys; gemini-3.8-flash returned 503 high demand during the check). Model names change, so check with python -m backend.check_gemini.
- Extraction output is untrusted: quotes, deadlines, budget phrases must appear verbatim in the note or are dropped; person/company names are kept but flagged if not verbatim; follow_up 'no' needs a quote else becomes 'unclear'. needs_human_review is computed in code.
- Action items carry kind (promised_to_customer / internal_todo / customer_to_do) so drafts only state promises that were made to the customer.
- Failure handling: retries for 429/5xx/timeouts with backoff; one retry on unusable output; failed attempts stored with status 'failed'; batch stops early on persistent rate limit; existing valid record reused unless ?force=1. raw_response stored for every extraction (used in M10 to measure dropped claims).
- Temperature unset by default (GEMINI_TEMPERATURE optional); free-tier quota assumed, so calls are sequential.
- Matching: confidence = name score x company factor. Name: exact 1.00, alias 0.90, first name + last initial 0.85, first name only 0.75, fuzzy 0.85 x similarity (RapidFuzz ratio >= 75). Company: exact 1.00, token rule 0.95 (every word fuzzy >= 85 and the first word must match), none named 0.90, unknown company 0.60, conflicting known account 0.35.
- auto_matched needs confidence >= 0.75, a margin >= 0.15 over the runner-up, and the conflict guard clear (never auto-match a non-exact name when the exact name exists at another company). Otherwise needs_review (contact_id left NULL, candidates stored); no name evidence -> no_match (account kept if the company matches). Thresholds were fixed before the evaluation; any change after M10 must be disclosed in the README.
- Fuzzy floor is 75, not 85: measured 'Preya Shaw' vs 'Priya Shah' = 80.0, unrelated names <= 45.5. 'Cobalt Fintech' is not a CRM alias; it only matches through the token rule.
- crm_matches.candidates_json holds an object {decision_reason, company_account_id, candidates}. A confirmed match is never overwritten on re-match. Matching a note uses its latest usable extraction only.
- Labels changed in M5: N09, N13, N18, N33 (first name only, no company) moved from auto_matched to needs_review (score 0.675 < 0.75); conversation labels unchanged; test_seed consistency test now treats a weak note as resolved when a confident note in the same conversation names the same contact (M6 implements that resolution).
- Conversations: one person per event. Confident (auto_matched/confirmed) notes group by (event, contact). A weak (needs_review) note joins a confident conversation only if exactly one confident contact of the same event is among its candidates, that candidate is not a company conflict and no exact-name-at-another-company candidate exists. Weak notes are never merged just because candidates overlap; identical unresolved person/company/candidate strings are grouped; no_match notes get their own conversation. Verified: reproduces all 24 labeled conversations.
- conversations.facts_json is a snapshot used by M7: merged action items (same action = token-set similarity >= 85 on >= 2 words; a promise made in any note stands; different deadlines keep items apart and raise a conflict), customer requests, budget statements, each with source note ids and evidence; follow_up = yes / no / conflict / unclear; attached_by_context lists notes joined by context.
- Contradiction rules (deterministic, calibrated on real extractor output): same action with different deadline phrases; budget amounts that differ (only numbers with a currency or magnitude count); budget statements that differ only by negation; follow-up yes vs no. No LLM. Contradictions that need semantic understanding are missed and will show up as lower conflict recall in M10.
- needs_human_review = unresolved contact, any conflict, follow-up unclear in every note, or an extraction warning (a note's follow-up-unclear warning is ignored when another note decides). Rebuilding is refused (409) once an event has drafts; a confirmed match feeds the next rebuild. Schema: conversations gained needs_human_review and facts_json, added to existing databases by a column migration in db.init_db (no data loss).
- crm_matcher's tie message now names the accounts; re-run matching after updating so stored reasons refresh.
- Conversation ids are only stable until the next rebuild (SQLite reuses row ids of deleted rows); rebuilds are refused once an event has drafts, so drafts never lose their conversation.
- Open decision for M7: whether drafts may quote CRM opportunity values (current lean: no, only the rep decides to state a number).

## Current Progress
- Latest session: M6 conversation grouping.
- Commits: a567581 (M1), 4267173 (M2 schema), 99f4f36 (M2 seed data). All pushed.
- Tests executed: pytest: 312 passed, 2 skipped (real OCR and live Gemini tests need opt-in env vars); live smoke test (RUN_GEMINI_TESTS=1): passed on 3 real notes (promise with deadline, clipped deadline stays null, explicit no-follow-up detected)
- Dataset counts: 24 conversations, 8 multi-note, 10 need human review, 3 no-follow-up, 3 with contradictions.
- Known gaps: misspelled-name notes 2 (planned 3); unknown-contact notes 2 (planned 3). Can add in M10.
- Known bugs: none known.

## Next Steps
- **Next milestone:** M7 Grounded draft generation (one draft per conversation, from merged verified facts only)
- **First task on resume:** read this file, run git status, run python -m pytest, then start M7. A GEMINI_API_KEY in the local .env (never committed) is needed for extraction and draft generation.
- **Commands:**
  - source venv/bin/activate
  - python -m pytest -v
  - python -m backend.seed --reset
  - python app.py

## Constraints
Backend-first; Python + Flask; Gemini API; SQLite; synthetic CRM data only; grounded outputs; human approval required; no automatic email sending; clean conventional commits; no secrets in Git.
