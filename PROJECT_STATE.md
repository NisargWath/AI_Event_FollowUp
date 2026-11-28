# PROJECT STATE: AI Post-Event Follow-Up Assistant

> Source of truth for progress. Update after every milestone. Never store secrets here.

## Project Overview

- **Project:** AI Post-Event Follow-Up Assistant (Kaboom AI take-home, Problem 3.3)
- **Problem:** Convert messy event notes into prioritized, grounded, editable follow-up email drafts. Drafts are never auto-sent.
- **Final goal:** Notes -> Gemini extraction -> CRM matching -> conversation grouping -> grounded drafts -> explainable priority -> human review -> export.
- **Stack:** Python, Flask, Jinja2/HTML/CSS/JS, Google Gemini API, Pydantic, SQLite, RapidFuzz, PyMuPDF, python-docx, EasyOCR, Whisper (optional), pytest.
- **Architecture:** Flask app factory (`backend/`), thin routes, business logic in service modules (added per milestone).

## Development Status

- **Completed milestones:** none verified yet
- **Current milestone:** M1 Backend Foundation (code written; awaiting local verification)
- **Working features:** `GET /api/health`, JSON error handling, config/logging (pending verification)
- **Not yet implemented:** M2 through M12

## Repository Structure

- `app.py`: entry point
- `backend/__init__.py`: app factory
- `backend/config.py`: environment-based config
- `backend/logging_config.py`, `backend/errors.py`
- `backend/routes/health.py`: health endpoint
- `tests/`: pytest suite
- `data/`, `eval/`, `static/`, `templates/`, `uploads/`: scaffolding for later milestones

## Technical Decisions

- Package named `backend/` (not `app/`) to avoid clashing with `app.py`.
- All env access centralized in `backend/config.py`.
- Health endpoint exposes only whether a Gemini key is set, never its value.
- No vector DB/RAG: the CRM is structured, so SQLite plus deterministic matching.

## Current Progress

- Latest session: wrote M1 files.
- Tests executed: (fill in actual `pytest` output after running)
- Known bugs: none known
- Pending: verify locally, commit, push

## Next Steps

- **Next milestone:** M2, SQLite schema and synthetic CRM
- **First task on resume:** read this file, run `git status`, run `pytest`
- **Commands:** `python -m venv venv`, activate it, `pip install -r requirements.txt`, `pytest`, `python app.py`

## Constraints

Backend-first; Python + Flask; Gemini API; SQLite; synthetic CRM data only; grounded outputs; human approval required; no automatic email sending; clean conventional commits; no secrets in Git.
