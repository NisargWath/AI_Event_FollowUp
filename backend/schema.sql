-- SQLite schema for the AI Post-Event Follow-Up Assistant.
-- Safe to run repeatedly (IF NOT EXISTS). Timestamps are UTC ISO strings.

-- ---------- CRM side (synthetic, seeded) ----------

CREATE TABLE IF NOT EXISTS accounts (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    aliases     TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(aliases)),
    industry    TEXT,
    region      TEXT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS contacts (
    id          INTEGER PRIMARY KEY,
    account_id  INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    full_name   TEXT NOT NULL,
    aliases     TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(aliases)),
    email       TEXT,
    phone       TEXT,
    job_title   TEXT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS opportunities (
    id                   INTEGER PRIMARY KEY,
    account_id           INTEGER NOT NULL REFERENCES accounts(id),
    name                 TEXT NOT NULL,
    stage                TEXT,
    product_interest     TEXT,
    value_amount         REAL CHECK (value_amount IS NULL OR value_amount >= 0),
    currency             TEXT CHECK (currency IS NULL OR currency IN ('INR', 'USD')),
    expected_close_date  TEXT,
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    CHECK (value_amount IS NULL OR currency IS NOT NULL)
);
-- ---------- Workflow side (written by the pipeline) ----------

CREATE TABLE IF NOT EXISTS event_sessions (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    event_date  TEXT,
    location    TEXT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS conversations (
    id                  INTEGER PRIMARY KEY,
    event_id            INTEGER NOT NULL REFERENCES event_sessions(id),
    contact_id          INTEGER REFERENCES contacts(id),
    account_id          INTEGER REFERENCES accounts(id),
    topic               TEXT,
    followup_required   INTEGER NOT NULL DEFAULT 1 CHECK (followup_required IN (0, 1)),
    has_conflict        INTEGER NOT NULL DEFAULT 0 CHECK (has_conflict IN (0, 1)),
    needs_human_review  INTEGER NOT NULL DEFAULT 0 CHECK (needs_human_review IN (0, 1)),
    facts_json          TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(facts_json)),
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS event_notes (
    id               INTEGER PRIMARY KEY,
    event_id         INTEGER NOT NULL REFERENCES event_sessions(id),
    conversation_id  INTEGER REFERENCES conversations(id),
    source_type      TEXT NOT NULL
                     CHECK (source_type IN ('typed', 'pdf', 'docx', 'image', 'audio')),
    source_filename  TEXT,
    raw_text         TEXT NOT NULL,
    normalized_text  TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS extracted_records (
    id                  INTEGER PRIMARY KEY,
    supersedes_record_id INTEGER REFERENCES extracted_records(id),
    note_id             INTEGER NOT NULL REFERENCES event_notes(id),
    model_name          TEXT,
    prompt_version      TEXT,
    extraction_json     TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(extraction_json)),
    raw_response        TEXT,
    status              TEXT NOT NULL DEFAULT 'valid'
                        CHECK (status IN ('valid', 'failed', 'edited')),
    error_message       TEXT,
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS crm_matches (
    id                   INTEGER PRIMARY KEY,
    extracted_record_id  INTEGER NOT NULL REFERENCES extracted_records(id),
    contact_id           INTEGER REFERENCES contacts(id),
    account_id           INTEGER REFERENCES accounts(id),
    confidence           REAL NOT NULL DEFAULT 0
                         CHECK (confidence >= 0 AND confidence <= 1),
    match_method         TEXT NOT NULL DEFAULT 'none'
                         CHECK (match_method IN ('exact', 'normalized', 'alias', 'fuzzy', 'none')),
    status               TEXT NOT NULL
                         CHECK (status IN ('auto_matched', 'needs_review', 'no_match', 'confirmed')),
    candidates_json      TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(candidates_json)),
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS followup_drafts (
    id               INTEGER PRIMARY KEY,
    conversation_id  INTEGER NOT NULL UNIQUE REFERENCES conversations(id),
    subject          TEXT,
    body             TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'draft'
                     CHECK (status IN ('draft', 'approved', 'rejected', 'sent')),
    priority_score   REAL,
    priority_reason  TEXT,
    grounding_json   TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(grounding_json)),
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS review_decisions (
    id           INTEGER PRIMARY KEY,
    entity_type  TEXT NOT NULL
                 CHECK (entity_type IN ('crm_match', 'extracted_record', 'draft')),
    entity_id    INTEGER NOT NULL,
    action       TEXT NOT NULL
                 CHECK (action IN ('confirm', 'reject', 'edit', 'approve', 'mark_sent')),
    old_value    TEXT,
    new_value    TEXT,
    note         TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- ---------- Indexes ----------
CREATE INDEX IF NOT EXISTS idx_contacts_name       ON contacts(full_name);
CREATE INDEX IF NOT EXISTS idx_contacts_account    ON contacts(account_id);
CREATE INDEX IF NOT EXISTS idx_accounts_name       ON accounts(name);
CREATE INDEX IF NOT EXISTS idx_opps_account        ON opportunities(account_id);
CREATE INDEX IF NOT EXISTS idx_notes_event         ON event_notes(event_id);
CREATE INDEX IF NOT EXISTS idx_notes_conversation  ON event_notes(conversation_id);
CREATE INDEX IF NOT EXISTS idx_conversations_event ON conversations(event_id);
CREATE INDEX IF NOT EXISTS idx_extracted_note      ON extracted_records(note_id);
CREATE INDEX IF NOT EXISTS idx_matches_extracted   ON crm_matches(extracted_record_id);
CREATE INDEX IF NOT EXISTS idx_drafts_status       ON followup_drafts(status);