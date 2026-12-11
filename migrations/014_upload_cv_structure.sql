-- Start from this job's CV (CV tailoring, between steps 8 and 9): a tailoring
-- run can start from the CV uploaded for one job (My Uploads) instead of the
-- master CV. This keeps what was read from that PDF, so it's only read once.
-- Cleared whenever that job's CV file is uploaded again or deleted.
-- Run this before deploying the code that reads it.
-- Run once in the Supabase SQL editor.

ALTER TABLE user_job_tracking ADD COLUMN IF NOT EXISTS upload_cv_structure JSONB;
