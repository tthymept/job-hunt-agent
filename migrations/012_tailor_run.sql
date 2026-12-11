-- Tailoring runs (CV tailoring step 6): the latest run of the tailoring
-- pipeline for each tracked job, saved as it goes so the drawer can show its
-- progress: {"runId", "status": "queued"|"running"|"done"|"stopped"|"failed",
-- "tailorAnyway", "startedAt", "finishedAt", "currentNode", "nodes": [trace],
-- "stoppedReason", "usage", "result"}. A new run replaces the last one.
-- Run this before deploying the code that reads it.
-- Run once in the Supabase SQL editor.

ALTER TABLE user_job_tracking ADD COLUMN IF NOT EXISTS tailor_run JSONB;
