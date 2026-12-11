-- CV rules: the rules CV tailoring follows for each user, kept as one JSON
-- list on their users row. Every user starts with the default pack in
-- src/job_hunt_agent/cv_tailor/default_rules.py (copied in the first time
-- their rules load). Defaults can be turned off and their settings or (soft
-- rules) wording changed; rules the user adds can also be deleted.
--
-- Each item: {"id", "rule_key", "kind": "hard"|"soft", "scope": "all"|"company_type:<type>",
--             "rule_text", "check_fn", "params", "source": "default"|"user"|"learned", "active"}
--
-- Run this before deploying the code that reads it.
-- Run once in the Supabase SQL editor.

ALTER TABLE users ADD COLUMN IF NOT EXISTS rules JSONB;
