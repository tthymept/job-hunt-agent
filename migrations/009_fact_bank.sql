-- Fact bank: small, true, standalone facts about each user, each traced to
-- where it came from. CV tailoring may only write claims that a confirmed fact
-- backs up. Facts read from the CV start unconfirmed; the user confirms, edits
-- or deletes each one on the My CV page. Facts added by hand are confirmed.
-- Run this before deploying the code that reads it.
-- Run once in the Supabase SQL editor.

CREATE TABLE IF NOT EXISTS fact_bank (
    fact_id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id         INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    -- the job, project or activity the fact belongs to
    project_or_role TEXT NOT NULL,
    text            TEXT NOT NULL,
    tools           TEXT[] NOT NULL DEFAULT '{}',
    metrics         TEXT[] NOT NULL DEFAULT '{}',
    -- where it came from: 'cv', 'manual', or 'github' (step 14)
    source_type     TEXT NOT NULL DEFAULT 'manual' CHECK (source_type IN ('cv', 'manual', 'github')),
    -- readable place, e.g. "Internship Experience › EGCO › bullet 2"
    source_ref      TEXT,
    -- the exact CV line it was read from, so a re-read skips lines already done
    source_text     TEXT,
    confirmed       BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, text)
);

CREATE INDEX IF NOT EXISTS fact_bank_user_idx ON fact_bank (user_id);

-- Row level security on, with no policies: only the backend (service key) can use it
ALTER TABLE fact_bank ENABLE ROW LEVEL SECURITY;
