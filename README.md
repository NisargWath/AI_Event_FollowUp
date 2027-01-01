
```markdown
# AI Post-Event Follow-Up Assistant

- **Name:** Nisarg Wath
- **College and Roll Number:** COEP Technological University — 642403014

## Demo video

https://youtu.be/F2L0iLB0jdo

The demo provides a detailed walkthrough of the complete application workflow, from event notes and CRM matching to conversation grouping, grounded follow-up drafts, priority scoring, human review, and CSV export. The video is slightly longer to cover the implementation in detail. For a smoother viewing experience, watching at **1.25x or 1.5x speed** is recommended.

## Setup

### Prerequisites

- Python 3.11 or later
- Git
- Gemini API key (required for live Gemini-powered extraction and draft generation)

### 1. Clone the repository

```bash
git clone [https://github.com/NisargWath/AI_Event_FollowUp.git](https://github.com/NisargWath/AI_Event_FollowUp.git)
cd AI_Event_FollowUp
```

### 2. Create and activate a virtual environment

**macOS / Linux**

```bash
python3 -m venv venv
source venv/bin/activate
```

**Windows**

```bash
python -m venv venv
venv\Scripts\activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure environment variables

Create your local environment file:

```bash
cp .env.example .env
```

Add your Gemini API key to `.env` using the variable name specified in `.env.example`.

Never commit API keys or other secrets.

### 5. Run the application

```bash
python app.py
```

Open the application at:

```text
[http://127.0.0.1:5000](http://127.0.0.1:5000)
```

## How to run the demo

The application uses a synthetic CRM dataset and preloaded event data to demonstrate the end-to-end workflow.

1. Open the dashboard to view event statistics and recent events.
2. Navigate to **Events** and select an existing event, such as TechExpo India 2026.
3. Navigate to **Conversations** to inspect the conversations generated from extracted and CRM-matched notes.
4. Review customer conversations, follow-up requirements, and any detected conflicts.
5. Navigate to **Follow-up Drafts** to inspect the generated email drafts.
6. Explore the priority queue and understand why each draft has been assigned its priority.
7. Navigate to **Human Review** to inspect drafts requiring human attention and review their grounding information.
8. Export the follow-up drafts using the CSV export functionality.

For live Gemini-powered extraction or draft generation, configure a valid Gemini API key.

**Important:** Existing conversations with associated drafts are protected from rebuilding to avoid invalidating existing draft associations. The application does not automatically send emails. Draft approval and status updates remain part of the human review workflow.

## How to run the evaluation set and your results

The project includes an offline evaluation dataset and deterministic evaluation pipeline.

Run the evaluation using:

```bash
PYTHONPATH=. python eval/run_evaluation.py
```

The evaluation uses synthetic CRM data and deterministic extraction snapshots. It exercises the actual CRM matching, conversation grouping, and priority services without requiring a live Gemini API call.

### Evaluation results

| Metric                 |         Result |
| ---------------------- | -------------: |
| Notes evaluated        |             21 |
| Match status accuracy  |   21/21 — 100% |
| Contact auto-matching  |   11/11 — 100% |
| Account auto-matching  |   11/11 — 100% |
| Safe handoff           |     8/8 — 100% |
| Candidate recall       |     6/6 — 100% |
| Conversation grouping  |   15/15 — 100% |
| Follow-up requirement  |   15/15 — 100% |
| Human review detection |   15/15 — 100% |
| Conflict detection     |   15/15 — 100% |
| Priority tier accuracy | 11/15 — 73.33% |

The evaluation covers 15 selected conversations containing 21 notes.

Four priority-tier cases were classified as low instead of the expected medium priority. The corresponding extraction snapshots did not contain sufficient urgency, deadline, commitment, request, opportunity-stage, or budget signals for the priority engine to identify the expected tier.

These results are documented rather than hidden by adjusting the evaluation thresholds.

The full evaluation report is available at:

```text
eval/results/latest.json
```

### Run automated tests

Run the complete pytest suite:

```bash
pytest
```

**Latest recorded test result:**

```text
516 passed, 3 skipped, 5 warnings
```

The tests cover application setup, API routes, database operations, note ingestion, extraction validation, CRM matching, conversation grouping, draft generation, priority scoring, human review, and CSV export.

## Architecture

AI Post-Event Follow-Up Assistant follows a modular Flask-based architecture that separates ingestion, extraction, CRM matching, conversation processing, draft generation, priority calculation, and human review.

![AI Post-Event Follow-Up Assistant system architecture](docs/architecture-v2.png)

### End-to-end workflow

```text
                 Event Notes
                      |
           Text / PDF / DOCX / Images
                      |
                      v
             Note Ingestion
                      |
             Text Preprocessing
                      |
                      v
          Gemini Information Extraction
                      |
             Pydantic Validation
                      |
                      v
               CRM Matching
                RapidFuzz
                      |
             Confidence Evaluation
                      |
              +-------+-------+
              |               |
          Confident       Uncertain
              |               |
              v               v
        Auto Matching     Human Review
              |               |
              +-------+-------+
                      |
                      v
           Conversation Grouping
                      |
          Conflict and Context Analysis
                      |
                      v
           Grounded Draft Generation
                      |
                      v
               Priority Engine
                      |
                      v
               Human Review
                      |
             Approval / Rejection
                      |
                      v
              CSV Export
```

SQLite is used to persist events, notes, CRM records, extracted information, conversation groups, follow-up drafts, and review statuses.

### Codebase structure

```text
AI_Event_FollowUp/
│
├── app.py
├── backend/
│   ├── __init__.py
│   ├── routes/
│   ├── services/
│   ├── models/
│   └── ...
│
├── data/
│   ├── crm_seed.json
│   └── followup.db
│
├── eval/
│   ├── run_evaluation.py
│   ├── expected_labels.json
│   ├── results/
│   └── README.md
│
├── tests/
│   ├── sample_snapshot.py
│   └── ...
│
├── templates/
├── static/
│   ├── css/
│   └── js/
│
├── uploads/
├── docs/
│   └── architecture-v2.png
│
├── .env.example
├── .gitignore
├── pytest.ini
├── requirements.txt
└── README.md
```

### Main modules

| Module                        | Responsibility                                                                    |
| ----------------------------- | --------------------------------------------------------------------------------- |
| Application and configuration | Flask application factory, environment configuration, logging, and error handling |
| Note ingestion                | Text, PDF, DOCX, and image OCR ingestion and preprocessing                        |
| Information extraction        | Gemini-based structured extraction with Pydantic validation                       |
| CRM matching                  | Exact, normalized, alias, and fuzzy matching using RapidFuzz                      |
| Conversation grouping         | Group related notes into customer conversations                                   |
| Conflict detection            | Identify contradictory information across notes                                   |
| Draft generation              | Generate grounded follow-up emails using available note and CRM evidence          |
| Priority engine               | Calculate explainable priority scores and tiers                                   |
| Human review                  | Review, approve, reject, and manage draft statuses                                |
| Export                        | Export follow-up drafts and priority information to CSV                           |

### Testing strategy

The project uses **pytest** for automated testing.

The tests are organized around individual application modules and API workflows. They verify both expected behavior and edge cases.

Examples include:

- Valid and invalid note ingestion.
- Structured extraction validation.
- Exact and fuzzy CRM matching.
- Uncertain contact matching and human handoff.
- Grouping multiple notes into conversations.
- Detecting contradictory customer information.
- Preventing unsupported claims in generated drafts.
- Priority score and explanation validation.
- Human review and draft status transitions.
- CSV export behavior.

The evaluation pipeline is separate from the pytest suite. It measures expected outcomes against a selected set of deterministic evaluation cases.

## Assumptions

1. All customer accounts, contacts, opportunities, and event records in the supplied dataset are fictional.
2. Event notes may contain incomplete information, misspellings, aliases, ambiguous names, and contradictory statements.
3. A contact is not automatically identified solely because multiple people belong to the same company.
4. CRM matching confidence determines whether a record can be automatically matched or requires human review.
5. Multiple notes may belong to the same customer conversation.
6. Contradictory information must be preserved and surfaced rather than silently resolved.
7. Follow-up drafts must use only information supported by event notes and available CRM context.
8. Missing dates, prices, commitments, or customer requests must not be invented.
9. A generated draft is a suggestion and must be reviewed by a human before it is treated as ready.
10. The application does not automatically send emails.

## Key design decisions and trade-offs

### 1. Modular Flask architecture

The application separates API routes from business logic using service modules. This makes individual components easier to test, maintain, and extend.

### 2. SQLite instead of an external database

SQLite provides persistent relational storage without requiring additional database infrastructure. It is suitable for the scope of this take-home project.

### 3. Deterministic CRM matching

The system combines exact matching, normalization, aliases, and RapidFuzz similarity scoring.

This approach provides explainable matching decisions without introducing unnecessary vector database infrastructure.

### 4. Human handoff for uncertain matches

The system does not force every note into a CRM contact. Ambiguous matches are flagged for human review to reduce incorrect customer associations.

### 5. Grounded draft generation

Draft generation is constrained by available notes and CRM information. Evidence and validation checks help identify unsupported claims and preserve uncertainty.

### 6. Explainable priority scoring

Priority is calculated using explicit signals such as urgency, commitments, deadlines, opportunity context, and budget information. The system provides reasons behind priority decisions instead of relying on an unexplained model-generated ranking.

### 7. Protection of existing drafts

The backend prevents conversations from being rebuilt when associated drafts already exist. This protects relationships between conversations and drafts.

### 8. Offline evaluation

The evaluation pipeline uses deterministic extraction snapshots instead of making live LLM calls. This makes results reproducible and avoids API cost and response variability during evaluation.

## Synthetic data

The project uses a fictional CRM dataset designed to simulate realistic post-event follow-up scenarios.

The data includes:

- Fictional customer accounts and organizations.
- Fictional contacts with associated account information.
- Opportunity and event context.
- Event notes containing customer interests, requests, commitments, and follow-up requirements.
- Duplicate names, aliases, spelling variations, incomplete information, and ambiguous references.
- Contradictory information and cases where no follow-up is required.

The project includes 34 synthetic sample notes and deterministic extraction snapshots used by the evaluation and testing workflows.

The synthetic CRM seed data is maintained in:

```text
data/crm_seed.json
```

The sample extraction snapshots are maintained in:

```text
tests/sample_snapshot.py
```

These snapshots allow the evaluation pipeline to test downstream modules consistently without depending on live LLM output.

No real customer or personal CRM data is intended to be included in the supplied dataset.

## AI usage notes

### AI tools used

- **Google Gemini API:** Used within the application for structured information extraction and grounded follow-up draft generation.
- **ChatGPT:** Used for development assistance, debugging, reviewing implementation approaches, test-case discussions, and documentation.
- **Claude:** Used as an additional coding and problem-solving assistant during development.

AI-generated code and suggestions were reviewed, tested, and adapted to the project's requirements.

### Example of an AI-related issue and how it was caught

During evaluation, four priority-tier cases were classified as low instead of the expected medium priority.

The evaluation report showed that the corresponding deterministic extraction snapshots did not contain enough urgency, deadline, commitment, request, opportunity-stage, or budget signals for the priority engine to assign the expected tier.

This was identified by comparing the actual evaluation results against the expected labels.

Instead of changing the evaluation thresholds just to improve the score, the mismatches were documented as a limitation. This reinforced the importance of validating AI-derived information and making downstream decisions explainable.

## Known limitations and what you would build next

### Known limitations

1. Priority classification depends on the quality and completeness of extracted information.
2. Ambiguous CRM matches require human intervention.
3. Gemini-powered extraction and draft generation depend on API availability and model output quality.
4. The evaluation set is synthetic and does not represent every possible real-world event scenario.
5. The current application does not integrate with an external email provider, so drafts are not automatically sent.
6. OCR quality can vary depending on the quality and layout of uploaded images.
7. The current evaluation uses deterministic extraction snapshots and does not measure live LLM extraction variability.

### Future improvements

1. Expand the evaluation dataset with more ambiguous and contradictory real-world-style cases.
2. Improve extraction confidence calibration and priority classification.
3. Add more robust evidence-level validation for generated drafts.
4. Introduce integrations with external CRM systems.
5. Add email-provider integration with explicit human approval before sending.
6. Improve observability with structured logs and per-stage processing metrics.
7. Add role-based access control and stronger production data security.
8. Support more document formats and improve OCR handling.

---

**Project:** AI Post-Event Follow-Up Assistant  
**Repository:** https://github.com/NisargWath/AI_Event_FollowUp

```
