# Offline Evaluation

## 1. Overview

Kaboom AI uses a deterministic offline evaluation to assess CRM matching, conversation grouping, follow-up detection, human-review decisions, conflict detection, and priority classification.

The evaluation uses synthetic CRM data and deterministic extraction snapshots. It runs the actual application matching, conversation, and priority services without requiring a live Gemini API call.

## 2. Evaluation Dataset

- **Total available notes:** 34
- **Total expected conversations:** 24
- **Selected evaluation conversations:** 15
- **Notes covered by selected cases:** 21

The selected cases cover clean matches, ambiguous contacts, duplicate names, misspelled names, unknown contacts, missing CRM information, multiple notes in one conversation, contradictions, and no-follow-up scenarios.

Selected cases:

`C01, C03, C04, C05, C06, C07, C08, C09, C10, C14, C15, C17, C18, C23, C24`

The full expected labels are maintained in `expected_labels.json`.

## 3. Running the Evaluation

From the project root, with the virtual environment activated:

```bash
PYTHONPATH=. python eval/run_evaluation.py
```

The script creates a temporary SQLite database, loads the deterministic sample snapshot, executes the application services, compares their outputs with expected labels, and writes the report to:

`eval/results/latest.json`

No production database is modified.

## 4. Evaluation Metrics

### CRM Matching

- Match-status accuracy across all selected notes.
- Contact and account accuracy for automatically matched notes.
- Safe handoff for notes requiring human review.
- Candidate recall for review cases with a known expected contact.

Notes with no expected contact are excluded from candidate recall.

### Conversation Pipeline

- Exact conversation grouping based on note membership.
- Follow-up-required classification.
- Human-review classification.
- Conflict detection.
- Priority-tier classification.

Urgency is not included as a metric because the current deterministic pipeline does not produce the same human-assessed urgency labels used in the expected dataset.

## 5. Evaluation Results

| Metric                | Correct | Total | Accuracy |
| --------------------- | ------: | ----: | -------: |
| Match status          |      21 |    21 |     100% |
| Auto-match contact ID |      11 |    11 |     100% |
| Auto-match account ID |      11 |    11 |     100% |
| Safe handoff          |       8 |     8 |     100% |
| Candidate recall      |       6 |     6 |     100% |
| Conversation grouping |      15 |    15 |     100% |
| Follow-up required    |      15 |    15 |     100% |
| Human review          |      15 |    15 |     100% |
| Conflict detection    |      15 |    15 |     100% |
| Priority tier         |      11 |    15 |   73.33% |

## 6. Findings and Limitations

### Successful behaviors

- All selected notes received the expected match status.
- Automatically matched contacts and accounts were correct.
- Ambiguous matches were safely handed off instead of being automatically selected.
- Expected contacts were present in candidate lists for all review cases with a known expected contact.
- Conversation grouping, follow-up detection, human-review decisions, and conflict detection matched all selected expected labels.

### Priority classification disagreements

Four conversations were classified as `low` instead of the expected `medium`:

- C06
- C07
- C14
- C15

The inspected extraction snapshots for these cases did not contain urgency, deadline, commitment, request, opportunity-stage, or budget values.

The priority engine therefore produced lower scores than the expected labels. These disagreements are retained rather than changing scoring thresholds simply to improve evaluation accuracy.

### Other limitations

- The evaluation uses deterministic extraction snapshots rather than live LLM extraction.
- The dataset is synthetic and relatively small.
- The selected 15 conversations are representative test cases, not a statistically representative sample of real customer interactions.
- Priority performance requires further evaluation and refinement.

## 7. Reproducibility

The evaluation is deterministic and can be rerun using the command above.

The generated JSON report contains per-note and per-conversation results, individual checks, and aggregate metrics.

The evaluation does not send emails or modify external CRM systems.
