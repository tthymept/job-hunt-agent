-- Fact embeddings (CV tailoring step 7): each fact's embedding, so the
-- evidence mapper can search confirmed facts by meaning ("ETL" finds a fact
-- about "data loading"). Filled in by the next tailoring run for any confirmed
-- fact that doesn't have one, and cleared when a fact's text is edited.
-- Run this before deploying the code that reads it.
-- Run once in the Supabase SQL editor.

ALTER TABLE fact_bank ADD COLUMN IF NOT EXISTS embedding FLOAT8[];
