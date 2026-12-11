-- CV feedback events (CV tailoring step 9): one row per decision the user
-- makes on a suggested change: accept, edit or reject, with what the AI
-- suggested, what the user kept, and an optional reason. Step 13 learns from
-- these (rule proposals, examples of accepted wording), so they outlive the
-- run they came from. Changing a decision updates its row; undoing deletes it.
-- Run this before deploying the code that reads it.
-- Run once in the Supabase SQL editor.

CREATE TABLE IF NOT EXISTS cv_feedback_events (
    event_id       BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id        INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    tracking_id    INTEGER NOT NULL REFERENCES user_job_tracking(tracking_id) ON DELETE CASCADE,
    run_id         TEXT NOT NULL,
    change_id      TEXT NOT NULL,
    -- rewrite, add, cut, skills, header or reorder
    change_type    TEXT NOT NULL,
    -- the CV line before the change (rewrite, cut, skills), if any
    original_text  TEXT,
    -- what the AI suggested
    generated_text TEXT,
    -- what the user kept: the suggestion (accept) or their own words (edit); null for reject
    final_text     TEXT,
    action         TEXT NOT NULL CHECK (action IN ('accept', 'edit', 'reject')),
    -- why it was rejected: too_long, not_my_wording, not_true, not_relevant, other
    reason_tag     TEXT,
    -- the job's company type, so patterns can be learned per type
    company_type   TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (run_id, change_id)
);

CREATE INDEX IF NOT EXISTS cv_feedback_events_user_idx ON cv_feedback_events (user_id);

-- Row level security on, with no policies: only the backend (service key) can use it
ALTER TABLE cv_feedback_events ENABLE ROW LEVEL SECURITY;
