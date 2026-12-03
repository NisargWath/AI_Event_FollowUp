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
- **Completed milestones:** M1 Backend Foundation; M2 Database and Synthetic CRM; M3 Note Ingestion and Preprocessing; M4 Gemini Structured Extraction; M5 CRM Matching; M6 Conversation Grouping; M7 Grounded Draft Generation; M8 Priority Queue
- **Current milestone:** M9 Human review and workflow (in progress)
- **M9 completed parts:** Part A — human CRM match confirmation and confirmed-new-contact handling; Part B — append-only human editing of extracted information with audit trail.
- **Working features:**
  - GET /api/health (reports database status, whether a Gemini key is set, never the key)
  - JSON error handling, centralized config and logging
  - SQLite schema with CHECK and foreign-key constraints
  - CRM seeding: python -m backend.seed [--reset]
  - Event and note API: POST/GET /api/events, POST/GET /api/events/<id>/notes (typed text, raw preserved + normalized copy)
  - Sample notes loader: python -m backend.load_samples
  - File uploads: POST /api/events/<id>/uploads (multipart field 'file', repeatable; .txt, .md, .pdf, .docx, and .png/.jpg/.jpeg via optional OCR)
  - Extraction: POST /api/notes/<id>/extract[?force=1], GET /api/notes/<id>/extraction, POST /api/events/<id>/extract[?force=1]
  - Human extraction edit: POST /api/notes/<id>/extraction/edit (creates a new edited version, preserves the previous record, and writes an audit decision)
  - CRM matching: POST/GET /api/notes/<id>/match, POST /api/events/<id>/match (deterministic, no LLM)
  - Human CRM match review: POST /api/notes/<id>/match/confirm (confirm an existing CRM contact or explicitly resolve a person as not in CRM; does not create or update CRM contacts)
  - Conversations: POST /api/events/<id>/conversations/build, GET /api/events/<id>/conversations, GET /api/conversations/<id>
  - Drafts: POST/GET /api/conversations/<id>/draft[?mode=template], POST/GET /api/events/<id>/drafts[?mode=template&force=1] (grounded drafts only; nothing is ever sent)
  - Priority: GET /api/events/<id>/queue (ranked follow-ups with reasons), GET /api/conversations/<id>/priority
- **M9 still to implement:** Human draft editing and review, approval/rejection/mark-sent actions with audit trail, approval gates for unresolved review and missing recipient email, and CRM update export. No email is ever sent automatically.
- **M10–M12 remaining:** Evaluation and testing; frontend; finalization, README and demo.
- **Important workflow after an extraction edit:** The edit endpoint returns `rebuild_required: true`; it does not automatically rematch or rebuild conversations. Re-run CRM matching for the note, then rebuild its event's conversations only when the event has no drafts. Conversation rebuilding is deliberately blocked if any draft exists, to protect existing work.

## Repository Structure
- app.py: entry point
- backend/__init__.py: app factory; config.py, logging_config.py, errors.py
- backend/db.py: sqlite3 connection helpers (foreign keys ON; additive column migrations)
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
- backend/services/extraction_service.py: note -> Gemini -> validate -> verify -> store; latest-record lookup; append-only human extraction edits and audit logging
- backend/routes/extraction.py: extraction and human extraction-edit endpoints
- backend/check_gemini.py: connectivity check (python -m backend.check_gemini [model])
- backend/services/crm_matcher.py: pure matching rules (RapidFuzz), thresholds as constants
- backend/services/matching_service.py: loads CRM, matches the latest extraction, stores crm_matches; human match confirmation
- backend/routes/matching.py: matching and confirmation endpoints
- backend/services/conversation_rules.py: pure rules (same-action test, amounts, negation, contradiction detection)
- backend/services/conversation_builder.py: pure grouping of notes into conversations and merging of facts
- backend/services/conversation_service.py: loads extractions and matches, stores conversations; guarded event rebuild
- backend/routes/conversations.py: conversation endpoints
- tests/sample_snapshot.py: snapshot of real extractor and matcher output for the 34 sample notes, plus populate_database() (regression tests)
- backend/services/draft_builder.py, draft_verifier.py, draft_prompt.py (draft-v2), draft_schema.py, draft_service.py; backend/routes/drafts.py: grounded draft generation
- backend/services/priority_rules.py, priority_service.py; backend/routes/priority.py: explainable priority queue
- backend/services/gemini_client.py: honours Gemini's retry delay, fails fast on daily quota, optional pacing (GEMINI_MIN_INTERVAL_SECONDS)
- data/crm_seed.json: 10 accounts, 28 contacts, 15 opportunities (fictional)
- data/sample_notes.json: 34 notes, 2 events (pipeline inputs)
- eval/expected_labels.json: answer key (note matches, 24 conversations); never shown to the pipeline
- tests/: includes API, service, migration, review-workflow, draft and priority tests; test_extraction_edit.py covers append-only human extraction editing and audit behavior
- docs/: architecture diagram PNGs (untracked locally; do not stage or modify as part of unrelated commits)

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
- Confirmed new-contact resolution (M9 Part A): a human can explicitly resolve an attendee as not in CRM without creating a CRM contact. The resolution is stored with the match review, and the conversation builder groups confirmed new contacts by event, normalized person name and normalized company. Such conversations retain contact_id=NULL and are not treated as unresolved match review.
- Human CRM match confirmation (M9 Part A): confirming an existing contact or a confirmed-new-contact resolution writes a review_decisions audit row. Confirmation is a human decision and is not overwritten by automatic re-matching. Rebuild is signaled as required; CRM records are not created or updated by this review action.
- conversations.facts_json is a snapshot used by M7: merged action items (same action = token-set similarity >= 85 on >= 2 words; a promise made in any note stands; different deadlines keep items apart and raise a conflict), customer requests, budget statements, each with source note ids and evidence; follow_up = yes / no / conflict / unclear; attached_by_context lists notes joined by context.
- Contradiction rules (deterministic, calibrated on real extractor output): same action with different deadline phrases; budget amounts that differ (only numbers with a currency or magnitude count); budget statements that differ only by negation; follow-up yes vs no. No LLM. Contradictions that need semantic understanding are missed and will show up as lower conflict recall in M10.
- needs_human_review = unresolved contact, any conflict, follow-up unclear in every note, or an extraction warning (a note's follow-up-unclear warning is ignored when another note decides). Rebuilding is refused (409) once an event has drafts; a confirmed match feeds the next rebuild. Schema: conversations gained needs_human_review and facts_json, added to existing databases by a column migration in db.init_db (no data loss).
- crm_matcher's tie message now names the accounts; re-run matching after updating so stored reasons refresh.
- Conversation ids are only stable until the next rebuild (SQLite reuses row ids of deleted rows); rebuilds are refused once an event has drafts, so drafts never lose their conversation.
- Human extraction edits (M9 Part B) are append-only: a human edit inserts a new extracted_records row with status 'edited' and supersedes_record_id pointing to the prior usable record. The AI record and its raw response remain unchanged. The edited payload is validated with NoteExtraction and re-verified against the original note text before storage.
- Every extraction edit requires a non-empty review note and the current latest record id; stale edits return 409. The new extraction and its review_decisions audit row are written in one transaction, so an audit failure rolls back the extraction insert. Existing databases receive supersedes_record_id through an additive column migration.
- After an extraction edit, matching and conversation rebuilding are explicit follow-up operations, not automatic side effects. Matching reads the latest usable extraction and stores a match for that extraction. Conversation rebuild is refused if any draft exists for the event, preserving draft/conversation integrity.
- Drafts (M7): Gemini writes only the middle paragraphs from numbered facts (P# promises made to the customer, R# customer requests); code writes subject, greeting, opening, closing and the [Your name] signature. Conflicting promise deadlines collapse into one promise with no date (withheld and listed for the rep).
- Never in an email: budgets, prices, amounts, CRM opportunity values, internal to-dos, customer to-dos. They go to grounding_json.rep_checklist (with CRM opportunities and relative-deadline warnings).
- Draft verifier (hard rules, in code): every paragraph cites existing facts; commitment wording (will, I can, happy to, attached, passive 'will be sent') needs a cited promise sharing key words; dates, weekdays, months, relative times, numbers and price/money words must appear in the facts; no greeting, sign-off or links; max 4 paragraphs and 150 words. One rewrite with the violations fed back, then the deterministic template (method template_fallback). A soft check lists unsupported words as warnings. first_attempt_violations are stored: the basis of the M10 unsupported-claim rate.
- Draft rows: followup_drafts.grounding_json holds method, attempts, violations, facts used with ids, paragraphs with cites, withheld items, rep checklist, recipient (email_missing), gated (conversation needs review) and gate reasons. M9 draft approval/rejection/edit/sent review actions are not implemented yet; the database has status and audit-action values prepared for that workflow. Approved/sent drafts must remain protected from regeneration.
- Live draft results (real Gemini, gemini-3.5-flash-lite, 20 conversations with customer-facing facts): draft-v1 20/20 clean on the first try, 0 rewritten, 0 template fallback; draft-v2 20/20 clean, and the soft warnings fell from 7 conversations to 1. Phrasing stays telegraphic ('I will share proposal draft.'): known limitation, next idea is worked examples in the prompt.
- Known limits of drafts: relative deadlines (Friday, tomorrow) are relative to the note date, so the rep is warned in the checklist; facts recorded as internal to-dos (for example 'Send overview by end of week') are not promised in the email and the rep adds them when editing.
- Gemini quota: the free tier limit was per-minute (a 19-call batch hit 429; it recovered within minutes). The client now waits the retry delay Gemini sends, fails fast on a daily quota or a wait over GEMINI_MAX_RETRY_WAIT_SECONDS (70), and paces requests with GEMINI_MIN_INTERVAL_SECONDS (4.5 locally).
- Priority (M8): rule-based points, no LLM and no clock. Explicit urgency quote (high +30, medium +15, low -10); strongest deadline among promises (imminent +25, dated +20, far +8, none +10) and the rep's own to-dos (+12 / +10 / +4 / +3); promises +6 each (cap 12); requests +3 each (cap 9); customer-stated deadline in a request +12; best open opportunity stage at the account (Negotiation +15, Proposal +10, Qualification +5, Discovery +3; account-level, value never used); negative budget signal -10. Tiers: high >= 50, medium >= 25, else low; none when no follow-up. Deadline phrases are only classified (imminent / dated / far), never converted to dates.
- Priority is independent of review status (blocked_by_review is a flag), ties are broken by conversation id, GET /api/events/<id>/queue computes live and writes priority_score / priority_reason to existing drafts.
- Priority vs my labeled tiers (measured, not tuned; thresholds fixed in advance): pairwise ordering 170 of 183 pairs correct (3 ties); tier agreement 16 of 24; disagreements are conversations 8, 14, 16, 18, 19, 20, 21 (labeled medium, scored low: fresh leads without urgency or deadline) and 13 (labeled high, scored 49, tied with conversation 12 which is labeled medium). Two changes were made after seeing results and are disclosed: scoring uses the merged promise view (one promise had been counted twice) and the customer-stated-deadline rule was added after conversation 3 scored below its label. At a medium cut of 15, agreement would be 18 of 24, not adopted.

## Current Progress
- **Latest session:** M9 Part B — append-only human extraction editing, migration, audit trail and integration review.
- **Latest commit:** ee0aed3 (M9 Part B: human extraction review workflow), pushed to origin/main. Previous M9 Part A commit: 8f78d31 (human CRM match review workflow), also pushed.
- **Branch state at last local verification:** main and origin/main aligned at ee0aed3. The only local untracked path was docs/; it was deliberately left untouched.
- **Tests executed:** python -m py_compile for the changed backend modules passed; pytest -q: 493 passed, 3 skipped. The five warnings are PyMuPDF/SWIG deprecation warnings. git diff --check and git diff --cached --check passed before commit.
- **Dataset counts:** 24 conversations, 8 multi-note, 10 need human review, 3 no-follow-up, 3 with contradictions.
- **Known gaps:** misspelled-name notes 2 (planned 3); unknown-contact notes 2 (planned 3). Can add in M10.
- **Known bugs:** none known.

## Next Steps
- **Next milestone:** Complete remaining M9 human review workflow (draft editing, approve/reject/mark sent with audit trail, approval gates, CRM update export), then M10 Evaluation and Testing.
- **First task on resume:** read this file, run git status and git log -2 --oneline, run python -m pytest -q, then inspect the current M9 draft review requirements and implement the smallest safe next step. Do not assume the local clone is current if this file was updated through GitHub; pull before editing.
- **Commands:**
  - source venv/bin/activate
  - python -m pytest -q
  - python -m backend.seed --reset
  - python app.py

## Constraints
Backend-first; Python + Flask; Gemini API; SQLite; synthetic CRM data only; grounded outputs; human approval required; no automatic email sending; clean conventional commits; no secrets in Git.
