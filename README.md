# Kaboom AI — Post-Event Follow-Up Assistant

An AI-assisted workflow that turns unstructured event and networking notes into **prioritized, evidence-grounded follow-up email drafts**. The application combines LLM-based information extraction with deterministic CRM matching, conversation grouping, explainable prioritization, and a human review workflow.

> **Important:** Drafts are not sent automatically. Users review and approve drafts in the application. The “Mark as Sent” action records a status change; it does not send an email.

## Problem

After conferences, exhibitions, and customer meetings, sales representatives often have notes in different formats and need to remember who they met, what each person requested, and which commitments need attention. Manually organizing these notes is time-consuming, and important context or conflicting information can be missed.

Kaboom AI helps organize that information and prepare follow-ups while keeping the representative in control.

## What the application does

1. Create an event and add notes from conversations.
2. Extract text from supported files and normalize the content.
3. Use Google Gemini to extract structured facts from the notes.
4. Match extracted people and organizations against a synthetic CRM.
5. Group related notes into conversations and identify conflicts or review requirements.
6. Generate follow-up email drafts grounded in the extracted facts.
7. Calculate an explainable priority score for each follow-up.
8. Let a human review, edit, approve, reject, or mark a draft as sent.
9. Export event drafts to CSV.

## Features

- **Event and note management:** Create events, add typed notes, and upload supported files.
- **File ingestion:** TXT, Markdown, PDF, DOCX, PNG, JPG, and JPEG.
- **Text extraction:** PyMuPDF for text-based PDFs and python-docx for DOCX files. Scanned PDFs are not supported by the current PDF extraction flow.
- **Image OCR:** Optional EasyOCR support for image notes. Install the OCR extra as described below.
- **Structured extraction:** Gemini extracts people, organizations, topics, requests, promises, deadlines, urgency, and other follow-up facts into validated structured data.
- **CRM matching:** Exact, normalized, alias-aware, and fuzzy matching with confidence information and human review for uncertain matches.
- **Conversation grouping:** Consolidates related notes and preserves information needed for review, including conflicting commitments or budget statements.
- **Grounded draft generation:** Gemini or deterministic template mode generates drafts from selected facts. Evidence references and withheld conflicting details are retained in draft grounding metadata.
- **Explainable prioritization:** A rule-based priority engine uses signals such as urgency, promises, deadlines, customer requests, and open CRM opportunities, and records the reason for the score.
- **Human review:** Review extraction and contact matches, edit drafts, and manage draft status.
- **CSV export:** Download an event's follow-up drafts with status and priority information.

## Architecture

The application uses a Flask application with a Jinja2/HTML/CSS/JavaScript interface. Backend responsibilities are separated into route handlers and service modules.

![Kaboom AI system architecture](docs/architecture-v2.png)

High-level processing flow:

```text
Event notes and files
        |
        v
Ingestion and text extraction
        |
        v
Gemini structured information extraction
        |
        v
CRM matching and confidence review
        |
        v
Conversation grouping and conflict detection
        |
        v
Grounded email draft generation
        |
        v
Rule-based priority scoring
        |
        v
Human review, edit and approval
        |
        v
CSV export / status tracking

SQLite stores events, notes, synthetic CRM records,
extracted information, conversations and drafts.
```

### Main technologies

| Area | Technology |
|---|---|
| Backend | Python, Flask |
| Frontend | Jinja2, HTML, CSS, JavaScript |
| Database | SQLite |
| LLM | Google Gemini API via `google-genai` |
| Structured validation | Pydantic |
| CRM fuzzy matching | RapidFuzz |
| PDF extraction | PyMuPDF |
| DOCX extraction | python-docx |
| Optional image OCR | EasyOCR |
| Tests | pytest |

## Repository structure

```text
.
├── app.py
├── backend/
│   ├── routes/          # Flask API and page routes
│   ├── services/        # Extraction, matching, grouping, drafts, priority
│   ├── config.py
│   ├── db.py
│   └── ...
├── data/                # Local SQLite database
├── eval/                # Evaluation data and expected labels
├── docs/                # Project documentation and diagrams
├── static/              # CSS and JavaScript
├── templates/           # Jinja2 pages
├── tests/               # Automated tests
├── uploads/             # Upload workspace
├── .env.example
├── requirements.txt
└── requirements-ocr.txt
```

## Setup

### 1. Clone the repository

```bash
git clone https://github.com/NisargWath/kaboom-3.3-coep-642403014.git
cd kaboom-3.3-coep-642403014
```

### 2. Create and activate a virtual environment

Python 3.11+ is recommended.

**macOS / Linux**

```bash
python3 -m venv venv
source venv/bin/activate
```

**Windows PowerShell**

```powershell
py -m venv venv
.\venv\Scripts\Activate.ps1
```

### 3. Install dependencies

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 4. Configure environment variables

Create a local `.env` file from the example:

**macOS / Linux**

```bash
cp .env.example .env
```

**Windows PowerShell**

```powershell
Copy-Item .env.example .env
```

Add your Google Gemini API key to `.env`:

```env
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
DATABASE_PATH=data/followup.db
UPLOAD_FOLDER=uploads
MAX_UPLOAD_MB=10
```

The model can be changed using `GEMINI_MODEL`. Keep the real `.env` file private; it should not be committed to Git.

### 5. Optional: enable image OCR

Image OCR is optional and is not required to start the application or run the standard test suite.

```bash
pip install -r requirements-ocr.txt
```

The first OCR use may download EasyOCR model files. The current OCR service is configured for English.

## Run the application

From the repository root, with the virtual environment activated:

```bash
python app.py
```

Or run it through Flask:

```bash
flask --app app run
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000) in your browser.

The SQLite database is created/initialized by the application using the configured `DATABASE_PATH`.

## Typical workflow

1. Open the application and create an event.
2. Add typed notes or upload supported note files.
3. Review extracted information and resolve uncertain CRM matches.
4. Build conversations for the event.
5. Open the follow-up drafts page and generate drafts using Gemini or template mode.
6. Review the priority score and its explanation.
7. Inspect grounding information, resolve conflicts, and edit the draft where needed.
8. Approve or reject the draft. Use “Mark as Sent” only to record that it was sent outside the application.
9. Export the event's drafts as a CSV file.

## Draft generation and safety

The application supports two draft generation modes:

- **Gemini mode:** Uses the configured Gemini model to write email paragraphs from selected facts, then validates the generated content against those facts.
- **Template mode:** Produces deterministic draft text from the selected facts without calling the LLM for draft writing.

Draft grounding metadata records selected promises and requests, evidence references, withheld conflicting information, recipient confirmation, warnings, and human-review gate details.

When information conflicts—for example, two different deadlines for the same promise or contradictory budget statements—the application can flag the conversation for human review and withhold the conflicting detail from the generated email. A generated draft remains a draft; generation does not send an email.

## Configuration

The main settings are read from environment variables. See `.env.example` for the complete list.

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY` | Google Gemini API key |
| `GEMINI_MODEL` | Gemini model name |
| `SECRET_KEY` | Flask secret key |
| `FLASK_ENV` | Environment mode |
| `LOG_LEVEL` | Application logging level |
| `DATABASE_PATH` | SQLite database path |
| `UPLOAD_FOLDER` | Upload workspace path |
| `MAX_UPLOAD_MB` | Maximum request upload size in MB |

## Tests

Run the standard test suite from the repository root:

```bash
pytest -q
```

Optional OCR and live Gemini tests are marked separately and are not part of the default test run. The pytest configuration documents the opt-in markers. The last full test run recorded during development completed with **516 passed, 3 skipped**; rerun the command above to verify the current checkout.

## Data and privacy notes

- The project uses synthetic CRM and event data for development and demonstration.
- The default database is a local SQLite file.
- Uploaded files are processed by the ingestion service; extracted text is stored as event-note content.
- Gemini-powered extraction and draft generation send the relevant text/context to the configured Google Gemini API. Do not use confidential customer information in a demo or test environment unless your organization's data-handling requirements permit it.
- Keep API keys and local environment files out of version control.

## Current limitations

- Scanned PDFs are not supported by the current PDF text extraction path.
- Image OCR is optional and requires the OCR dependencies to be installed.
- The CRM dataset is synthetic; a production CRM integration is not included.
- Email delivery is not integrated. Approval and “Mark as Sent” update application state only.
- The application is intended as a take-home/demo project and has not been presented as a production deployment.

## Project information

- **Project:** Kaboom AI — Post-Event Follow-Up Assistant
- **Take-home problem:** Problem 3.3 — Post-event follow-up drafts
- **Institution:** COEP Technological University

## License

No license has been specified for this repository. Contact the repository owner before reusing or distributing the code.
