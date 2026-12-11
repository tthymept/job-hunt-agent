# CV Tailoring Upgrade: Build Log

One entry per step, written when that step is finished. The plan for each step is in [steps/](steps/). The log records what actually happened, including where it differed from the plan.

## Entry template

```markdown
## Step N: <title> (<start date> → <end date>)

**What we built**
- ...

**Files changed**
- `path`: what changed

**Migrations**: `migrations/0NN_*.sql` (run in Supabase on <date>) or none

**How to try it**
1. ...

**What I learned**
- the concept, in my own words

**What surprised me / what went wrong**
- ...

**Numbers** (from the eval harness, from step 2 onwards)
| Pipeline | Hard-rule pass | Hallucination | Similarity to my final CV | Tokens/run | Seconds/run |
| --- | --- | --- | --- | --- | --- |

**Changed from the plan**
- ...

**Next**: step N+1
```

---

## Step 0: Planning (11 Dec 2026)

**What we did**
- Read the design brief ([design-brief.md](design-brief.md)) and checked it against the code: `tailor_agent.py`, `extract_agent.py`, the `generate-bullets` endpoint, the drawer's tailoring tab, the Dockerfile, the workflows and the tests.
- Found where the brief is out of date: it's Supabase, not Neon; embeddings are batched and cached in memory, not per bullet; the Python version mismatch is already fixed; there are 9 test files, not none. Full table in [overview.md](overview.md#where-the-brief-and-the-code-disagree).
- Made the four open decisions: change list first, single user but multi-user ready, Gemini configurable per node, plain Python before LangGraph.
- Split the upgrade into 15 steps, each introducing one new concept, and wrote a plan file for each.

**Things found that shape the plan**
- Tailoring currently runs inside the HTTP request, so the new pipeline needs background runs and polling.
- The CV JSON has no layout, so line and page counts must be estimated until a render template exists.
- The Dockerfile only shipped root `*.py` files and `src/`. The tidy-up below moved every agent into `src/job_hunt_agent/`, and new code goes in `src/job_hunt_agent/cv_tailor/`.

**Next**: Step 1, rule checker.

---

## Repo tidy-up (11 Dec 2026)

Done before step 1 so the new code has a clean place to go. Nothing was deleted; files were only moved or renamed.

**What changed**
- All Python agents moved from the repo root into the package `src/job_hunt_agent/`: `extract_agent`, `jobs_manager`, `search_agent`, `tailor_agent`, `theirstack_agent`, `run_daily_fetch`. Imports now use `from job_hunt_agent.<module> import ...`.
- Sample inputs moved to `examples/`. `cv.txt` and `job_description.txt` stay tracked; your real `cv.pdf`, `cv_structured.json` and `tailored_output.json` stay gitignored.
- Planning docs collected in `docs/cv-tailoring/`: the brief became `design-brief.md` and the behaviour spec became `cv-revision-behavior.md` (both gitignored, since the repo is public). This folder's README became `overview.md`, so the main `README.md` is the only README.
- `.gitignore` regrouped. `.pytest_cache/` and `.env.*` were added, the private docs and personal example files are listed by their new paths, and `cv.txt` was removed from it (it's a made-up sample that was already tracked).
- `.dockerignore` excludes `examples/`, `docs/` and `.claude/`.
- `Dockerfile` drops `COPY *.py ./` (no root `.py` files are left, so it would have failed the build).
- The daily fetch workflow runs `uv run python -m job_hunt_agent.run_daily_fetch`.
- Modules that loaded `.env` from next to themselves now load it from the repo root.
- `pyproject.toml` has a real description. The main README's project tree and agents table now list `theirstack_agent.py`.

**Checks**: `uv run pytest -q`: 103 passed. All modules import from the package. The Docker build was not run (Docker Desktop wasn't running).

**How to run things now** (from the repo root)
- API: `uv run uvicorn job_hunt_agent.api:app --reload --port 8000` (unchanged)
- Daily fetch: `uv run python -m job_hunt_agent.run_daily_fetch`
- Tailor agent on the sample files: `uv run python -m job_hunt_agent.tailor_agent`

---

## Step 1: Rule checker (11 Dec 2026)

**What we built**
- `src/job_hunt_agent/cv_tailor/rules.py`: CV rule checks in plain code, with no LLM. `check_bullet(text, kind)` checks one bullet, and `check_cv(cv)` checks the whole CV, including rules that compare bullets with each other. Each problem is a `Violation(rule_id, severity, message, where, location)`.
- The drawer's suggested bullets now show a badge for each rule a rewrite breaks: red for hard rules, amber for style. The server checks each rewrite *as it would sit in your CV*, so a rewrite opening with a verb another bullet already uses gets flagged.

**Rules checked**

| Rule id | Severity | From the behaviour spec |
| --- | --- | --- |
| `no_colons` | hard | §3: no colons or semicolons in bullets (allowed in Skills and Education label lines) |
| `no_dashes` | hard | §3: no em or en dashes |
| `max_two_lines` | hard | §3: at most 2 lines, no short orphan second line (estimated by word-wrapping) |
| `repeated_verb` | soft at 2, hard at 3+ | §3: vary action verbs; flag when a verb repeats 3 times |
| `skills_backed` | hard | §4: every skill shown by a bullet or by an entry's tech-stack line |
| `header_format` | hard | §3: `Focus A · Focus B \| Summer 2027 (May - Jul)` (runs once the CV has a header line, step 8) |
| `starts_with_verb` | soft | §3: bullet shape starts with an action verb |
| `has_metric` | soft | §3/§6: quantify where honest |
| `inflated_words` | soft | §4/§6: rejected words ("trusted", "replaced"…) and AI-sounding buzzwords |
| `section_order` | soft | §3: Education → Skills → Experience → Projects → Awards |

Not checkable yet, so listed in `NOT_CHECKABLE_YET` and never counted as passed: one page, own work only, no unused tools, explainable metrics, confirm new claims, academic standing, contact line.

**Files changed**
- `src/job_hunt_agent/cv_tailor/__init__.py`, `rules.py`: new
- `src/job_hunt_agent/api.py`: `rewrite_issues()` + `issue_payload()`; `tailored_groups()` adds `issues` to each line
- `front-end/src/v2/Drawer.jsx`: `RuleIssues` badges under each suggested line
- `front-end/src/v2/v2.css`: `.rule-issues`, `.rule-badge`
- `tests/test_rules.py`: new (17 tests). `tests/test_api_helpers.py`: a test that a rewrite is checked against the rest of the CV, and numbers added to two older tests' sample bullets so they don't pick up the new "no number" style issue. `tests/test_access_key.py`: expects the `issues` field.

**Migrations**: none

**How to try it**
1. Start the API and the frontend (README → Getting started).
2. Open a job that has suggestions → **CV** tab. Badges appear under the rewrites that break a rule.
3. Click **Refresh** to regenerate. New suggestions are paired with their original lines, so the cross-bullet rules (repeated verbs) also run.
4. To check any CV from the terminal: `uv run python -c "import json; from job_hunt_agent.cv_tailor.rules import check_cv; [print(v) for v in check_cv(json.load(open('examples/cv_structured.json', encoding='utf-8')))]"`

**Calibration**: `chars_per_line = 113`. In `examples/cv.pdf`, the longest one-line bullets are 113 characters, and a greedy word wrap at 113 reproduces every line break in the PDF. For example, "Developed incremental ETL pipelines…" breaks before "automated", leaving a 24-character orphan. The font is proportional, so this is an estimate until step 12 measures real rendered lines.

**What I learned**
- Most of the spec's hard formatting rules need no LLM at all. A regex or a word-wrap loop answers them exactly, instantly and for free. The rules that *can't* be checked this way (own work only, no invented metrics) are about **truth**, not format, and need data the code doesn't have yet. That is exactly what the fact bank (step 3) is for.
- Where a rule runs matters as much as the rule. Colons are fine in "Programming: Python" but not in an Experience bullet, so checks are tied to section kinds.
- Checking a rewrite on its own misses problems. A repeated verb only shows up once the rewrite is put back into the whole CV.

**What surprised me / what went wrong**
- My own September CV breaks several of its own rules: an orphan line, en dashes in "4–5B" and "Science–Mathematics", "Developed" and "Coordinated" each opening two bullets, and 14 skills with no bullet showing them (including Python).
- The skills check is the noisiest. It needs the skill's name (or an alias) to appear literally. Aliases are editable from step 4.

**Numbers: the "before" baseline** (the current tailor agent's suggestions saved in the database)

| Job | Rewrites | Break ≥1 hard rule |
| --- | --- | --- |
| TikTok, AI Agent Algorithm Engineer Intern | 26 | 4 |
| Binance, Data Scientist / AI Agent | 26 | 8 |
| **Total** | **52** | **12 (23%)** |

By rule: `max_two_lines` 8 (6 run to about 3 lines, 2 leave short orphans), `no_dashes` 5, `inflated_words` 8 ("robust" ×4, "seamlessly", "leveraged", "leveraging", "spearheaded"), `has_metric` 8. 22 of 52 rewrites (42%) have at least one issue.

**Changed from the plan**
- Only 2 jobs had saved suggestions (the plan said 3), and both were saved before rewrites were paired with their originals. So the baseline covers single-bullet rules only; repeated verbs weren't measured. Click Refresh on those jobs plus Generate on a third, then re-run the count.
- Added from the behaviour spec (not in the brief): `starts_with_verb`, `has_metric`, `inflated_words`, `section_order` (all soft), and `header_format` (hard). Repeated verbs are soft at 2 uses and hard at 3+, as the spec says.
- The line estimate is a word wrap rather than characters ÷ width, because it reproduces the PDF's actual breaks.

**Next**: Step 2, eval harness + single-prompt baseline. Needs your ~15 tailored CVs, their JDs, and the master CV each one started from, in `evals/cases/`.

---

## Step 2: Eval harness + baseline (11 Dec 2026)

**Status**: the harness is built and tested. The real numbers wait for your eval cases.

**What we built**
- `evals/`: a command that runs each tailoring pipeline over your real applications and scores them with code (no LLM judge).
  - `llm_cache.py`: **record/replay** for Gemini. Each call is keyed by a hash of (model, prompt, config) and saved in `evals/.cache/`. Modes: `record` (default: call on a miss), `replay` (cache only, so zero API calls), `refresh` (call again). Token counts and API time are saved with each answer, so replays still report cost. It also retries 429s (5/15/30/60 s) and spaces real calls 4 s apart (free-tier rate limit).
  - `cases.py`: loads `evals/cases/<name>/` (JD + `master_cv` + `final_cv` + optional `meta.json`). With no JD, `meta.json`'s role and company type stand in for it (behaviour spec §1).
  - `prepare.py`: turns each case's PDFs into JSON once, with the app's own extraction.
  - `pipelines.py`: `your_final` and `no_change` (free references), `current` (today's tailor agent), and `single_prompt` (one call with the whole CV, the JD and the rules; prompt in `evals/prompts/single_prompt.md`).
  - `metrics.py` + `run.py`: per-case scores, readable per-case reports, and `evals/results/summary.md`.
- `tailor_agent.apply_rewrites()`: puts each paired rewrite back in place of its original line. It moved here from `api.py` so the app and the evals share it.

**Metrics** (over "story" bullets: Experience, Projects, Awards)

| Metric | What it says |
| --- | --- |
| Hard-rule pass, all / changed bullets | share with no hard-rule problem (step 1's checker). An upper bound: one page and the honesty rules can't be checked yet. |
| Unsupported claims | changed bullets with a number or tool the master CV never mentions (a proxy until the fact bank) |
| Lost a number | changed bullets that dropped a number their original had |
| Similarity to your final CV | for each bullet you sent, how close the pipeline's nearest bullet is (difflib, 1.0 = identical) |
| Your edits it also made / its edits you didn't make | did it change the bullets *you* changed, and how much did it over-edit |
| Tokens, API seconds per case | cost and latency (as recorded, so stable on replay) |

**Files changed**
- `evals/` (new): `__init__.py`, `cases.py`, `llm_cache.py`, `metrics.py`, `pipelines.py`, `prepare.py`, `run.py`, `prompts/single_prompt.md`
- `src/job_hunt_agent/tailor_agent.py`: `apply_rewrites()`; `api.py` uses it
- `tests/test_evals.py` (new, 14 tests); `tests/conftest.py` puts the repo root back on the import path for `evals`
- `.gitignore`: `evals/cases/`, `evals/.cache/`, `evals/results/*` except `summary.md`. `.dockerignore`: `evals`.
- `README.md`: `evals/` in the project tree and an "Evals" note under Testing

**Migrations**: none

**How to try it**
1. Make one folder per application in `evals/cases/` (layout in `evals/cases.py`): `job_description.txt`, `master_cv.pdf` (the CV you started from), `final_cv.pdf` (what you sent).
2. `uv run python -m evals.prepare`, then open each new `.json` and check it by hand once.
3. `uv run python -m evals.run`, then read `evals/results/summary.md` and the per-case reports in `evals/results/reports/`.
4. `uv run python -m evals.run --replay` re-scores with zero API calls (e.g. after changing a metric).

**Smoke test** (temporary case: the September CV as both master and final, plus the sample JD; removed afterwards)
- `current`: 15 API calls, 4,471 tokens, 13.6 s. `single_prompt`: 1 call, 2,504 tokens, 2.6 s.
- `--replay` gave identical numbers with 0 API calls.
- Both pipelines' changed bullets passed hard rules only 57% of the time. The single prompt dropped numbers in 29% of its rewrites, e.g. it cut "and runtime by 37%".
- These aren't results: master = final and the JD is a made-up sample. They show the pipes work end to end.

**What I learned**
- **A baseline that does nothing is the most useful row.** `no_change` shows what any pipeline has to beat on similarity to your final CV, and `your_final` shows how well your own CVs follow your own rules. Neither costs anything.
- **Record/replay changes how you work with LLMs.** Once answers are cached, you can change a metric and re-score every pipeline in seconds, for free, with identical outputs. Without it, every metric tweak would mean new (and slightly different) LLM answers.
- **Look at the outputs, not just the numbers.** The "lost a number" metric exists because reading one report showed the single prompt quietly dropping a real result. No metric I'd planned caught it.

**What surprised me / what went wrong**
- My first test of the `current` pipeline failed because the fake rewrites all looked alike. The harness works out which original a changed bullet came from by text similarity, so a rewrite that changes a bullet beyond recognition can be traced to the wrong original or counted as new. Real rewrites stay close to their source, but it's a limit of the "your edits it also made" metric.

**Changed from the plan**
- Results are `evals/results/<pipeline>.json` (latest run, gitignored because case names are company names), not dated files. Only `summary.md` (averages) is tracked. The build log keeps the numbers from each step.
- The baseline prompt lives in `evals/prompts/` rather than `cv_tailor/prompts/`: only the evals use it.
- Added `your_final`, `no_change` and the "lost a number" metric.
- Running with `--case` prints scores but saves nothing, so a partial run can't overwrite the full results.

**Next**: add your cases and run it. Paste the summary table here as the real baseline. Then Step 3, the fact bank.

---

## Step 3: Fact bank (11 Dec 2026)

**Status**: built and tested. To use it: run `migrations/009_fact_bank.sql` in Supabase, then confirm your facts on the My CV page.

**What we built**
- A **fact bank**: a list of small, true facts about you, each traced to where it came from. Later steps may only write claims that a *confirmed* fact backs up.
- **Find facts in my CV**: one Gemini call splits every CV line (except Skills) into facts. Then **code** checks each one against the line it came from:
  - a fact with a number the line doesn't have is dropped
  - a fact naming a tool the line and its entry never mention is dropped
  - a fact's tool tags keep only the tools the fact itself names
  - the project (used for grouping) comes from the CV entry, not the AI
- Every fact read from the CV starts **unconfirmed**. Only you confirm it. Facts you type in yourself start confirmed.
- Re-reading the CV skips lines already read (each fact stores its exact source line), so a re-run only adds facts from new or changed lines and never touches your confirmed ones.
- `cv_tailor/llm.py`: the one way the new pipeline calls Gemini. Each step names itself ("fact_seed") and `MODELS` maps it to a model. Answers are parsed into a Pydantic schema; a bad answer is retried once and a rate limit waits and retries.
- Evals: a claim now counts as supported if the starting CV **or a confirmed fact** has it (`--no-facts` to turn that off).

**How you use it**
1. Run `migrations/009_fact_bank.sql` once in the Supabase SQL editor.
2. **My CV → Facts → Find facts in my CV.** Facts appear grouped by project, greyed out until confirmed. The tab shows how many are left to confirm.
3. For each fact: **Confirm** it if it's true and your own work, **edit** it (saving an edit confirms it), or **delete** it. **Confirm all** confirms a whole project at once.
4. **+ Add fact** for anything not on your CV (a fact you add is confirmed straight away).
5. After uploading a new CV, the CV tab shows "Go to Facts", and **Find facts** reads only the new lines.

**Files changed**
- `migrations/009_fact_bank.sql` (new): `fact_bank` table, RLS on
- `src/job_hunt_agent/cv_tailor/llm.py`, `facts.py` (new)
- `src/job_hunt_agent/cv_tailor/rules.py`: `numbers()` moved here (shared by facts and evals)
- `src/job_hunt_agent/api.py`: `GET/POST /api/facts`, `POST /api/facts/seed`, `POST /api/facts/confirm`, `PATCH/DELETE /api/facts/{id}`. Guests get an empty list and can't change anything.
- `front-end/src/v2/Facts.jsx` (new), `CVPage.jsx` (CV / Facts tabs, "Go to Facts" after an upload), `v2.css`
- `evals/metrics.py`, `evals/run.py`: confirmed facts count as support
- `tests/test_facts.py` (new, 19 tests); `README.md` API table

**Trying it on real data** (`examples/cv_structured.json`, your September CV; 4 Gemini calls in total, no database)

The first run worked (17 facts, none dropped), but reading the output showed four problems. Each was fixed and checked with another run:

| Problem in the output | Fix |
| --- | --- |
| Every fact started "The student redesigned…" | Prompt: write it like a CV line, verb first, no subject |
| Every EGCO fact was tagged with all 8 tools from the job's tech-stack line, implying e.g. SAP BW was used for the retry framework | Code: keep only tools the fact's own text names |
| "…compute by 86%" and "…runtime by 37%" became two near-identical facts | Prompt: one fact per piece of work, with its results together |
| "**Completed** Bachelor of Engineering…" for a degree that ends in 2029; then, after a fix, "**Studying** at Triam Udom" for school you finished in 2025 | Prompt: education is current standing unless the entry's dates show it's finished, and the entry's dates are now passed to the model |

Final run: 16 facts, 0 dropped, about 2,700 tokens. Every fact read correctly.

**What I learned**
- **Grounding means three things working together**: the LLM only sees the source line, code rejects anything with a number or tool the line doesn't have, and a human confirms the rest. Each one catches what the others miss.
- **Code can check numbers and names, but not meaning.** "Completed a degree" vs "studying a degree" has no number in it. No check in code would catch it. That's why every fact starts unconfirmed.
- **Give the model the context it needs, and only that.** The high-school mistake happened because the model couldn't see the entry's dates. Once it could, it got both education facts right.
- **Move decisions from the LLM to code when you can.** The project name now comes straight from the CV entry, so grouping is always consistent and the prompt is simpler.
- **Structured output** (`response_schema` + Pydantic) gives a checked object instead of text to parse.

**Changed from the plan**
- Seeding is **one call for the whole CV**, not one per entry (fewer calls, kinder to the rate limit).
- Seeding runs when you click **Find facts in my CV**, not automatically on upload, so uploads stay fast and you see what's happening.
- Added `source_text` (the exact source line) so re-reading the CV skips lines already done.
- The LLM no longer picks the project name; code takes it from the CV entry.

**Not done yet**
- Migration 009 isn't run, so the Facts tab hasn't been tried in the browser against the real database. Until it's run, the tab shows "run migrations/009_fact_bank.sql".
- A job's tech-stack line ("Microsoft Fabric · PySpark · …") doesn't become facts, because it isn't a bullet. Add those tools as a fact by hand if you want tailoring to use them.

**Next**: Step 4, rules per user (move the rule checker's rules into the database, with a Rules tab to turn them on/off and edit them).
