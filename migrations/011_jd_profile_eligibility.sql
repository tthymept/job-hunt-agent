-- Fit check (CV tailoring step 5).
--
-- user_job_tracking.jd_profile: the job description read into fields (role,
-- company type, requirements, years of study, dates, duration, location), as
-- {"descHash", "model", "parsedAt", "profile"}. Saved per tracked job, so the
-- description is only read again after it's edited (descHash changes).
--
-- users.eligibility_profile: what the fit check compares jobs with, from the
-- About me tab: {"yearOfStudy", "graduation", "availableFrom", "availableTo",
-- "locations", "workAuthorisation"}.
--
-- Run this before deploying the code that reads it.
-- Run once in the Supabase SQL editor.

ALTER TABLE user_job_tracking ADD COLUMN IF NOT EXISTS jd_profile JSONB;
ALTER TABLE users ADD COLUMN IF NOT EXISTS eligibility_profile JSONB;
