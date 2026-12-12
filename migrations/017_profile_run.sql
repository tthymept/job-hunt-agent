-- GitHub profile builder (CV tailoring step 14): reads the user's public
-- repositories and adds facts to the fact bank, unconfirmed. This keeps the
-- latest import: its progress, what it found and left out, and its questions
-- about whose work a fact is, with the user's answers.
-- Run this before deploying the code that reads it.
-- Run once in the Supabase SQL editor.

ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_run JSONB;
