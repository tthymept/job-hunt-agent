-- LangGraph engine (CV tailoring step 11): a run on the LangGraph engine pauses
-- for the user's review. This keeps the paused graph (its latest checkpoint:
-- the run's state and where it stopped) until the user presses Finish review,
-- so it survives a server restart. Cleared when the review is finished or the
-- run ends without anything to review. A column of its own so the drawer's
-- polling of tailor_run doesn't download it. Only needed with
-- PIPELINE_ENGINE=langgraph; the plain engine never reads it.
-- Run once in the Supabase SQL editor.

ALTER TABLE user_job_tracking ADD COLUMN IF NOT EXISTS tailor_checkpoint JSONB;
