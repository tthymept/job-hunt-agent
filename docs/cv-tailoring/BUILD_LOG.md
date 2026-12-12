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

---

## Step 4: Rules per user (11 Dec 2026)

**Status**: built and tested. To use it: run `migrations/010_user_rules.sql` in Supabase, then open **My CV → Rules**.

**What we built**
- Your CV rules moved from code into the database (a JSON list in `users.rules`; first built as a `user_rules` table, see the revision below), one list per user. The first time your rules load, the **default pack** (30 rules from your behaviour spec) is copied in. A default added to the code later is copied in on the next load.
- Each rule has two parts:
  - **text**: what the AI is told. Every rule you leave on goes into the prompts (from step 8).
  - **check** (optional): the code in `rules.py` that verifies it. Hard rules with a check show red badges; style rules with a check show amber ones.
- The rule checker now runs only the checks you have on, with your settings (characters per line, words to flag, skill aliases).
- A **Rules** tab on the My CV page.
- `POST /api/rules/check` checks one line with your rules (for the live check while editing, step 9).
- Company types from your spec §5 (`tech_ai`, `bi_analytics`, `ai_research`, `finance`, `telecom_hardware`, `energy_industrial`, `it_consulting`). Rules scoped to one of them only apply to those jobs. Step 5's JD parser will sort jobs into the same types.
- Evals score "hard-rule pass" with your rule settings (`--default-rules` to compare with the defaults).

**The default pack** (`cv_tailor/default_rules.py`)

| Group | Rules | Checked |
| --- | --- | --- |
| Hard, checked by code | no colons, no dashes, at most 2 lines, varied verbs, skills backed, header format | every suggestion, red badge |
| Hard, checked later | one page, own work only, no unused tools, explainable metrics, confirm new claims, academic standing, contact line | from later steps (fact bank, render) |
| Style, checked by code | action verb first, has a number, no inflated words, section order | amber badge |
| Style, AI only | bullet shape, plain wording, most relevant first, rename sections, two strong co-curriculars, review style | given to the AI |
| By company type | one "lead with / demote" rule for each of the 7 types | given to the AI for that type only |

**How you use it**
1. Run `migrations/010_user_rules.sql` once in the Supabase SQL editor.
2. **My CV → Rules.**
   - Untick a rule to turn it off. Its badges disappear the next time you open the dashboard.
   - ⚙ opens a rule's settings: characters per line and shortest second line, the list of words to flag, other words that show a skill ("Git: GitHub, GitLab").
   - ✎ edits a style rule's wording. An edited default shows **edited** and a **Reset to default** link.
   - **+ Add rule** adds your own style rule, for all jobs or one company type. Your rules are tagged **mine** and can be deleted. Defaults can only be turned off.

**Files changed**
- `migrations/010_user_rules.sql` (new)
- `src/job_hunt_agent/cv_tailor/default_rules.py` (new): the default pack, company types, settings validation
- `src/job_hunt_agent/cv_tailor/rules.py`: `CheckContext.active` (which checks run), `context_from_rules()`, `rules_for_prompt()`
- `src/job_hunt_agent/api.py`: `GET/POST /api/rules`, `PATCH/DELETE /api/rules/{id}`, `POST /api/rules/check`. The dashboard's badges use your rules, and fall back to the defaults if the rules table isn't there yet, so the dashboard can't break over it.
- `front-end/src/v2/Rules.jsx` (new), `CVPage.jsx` (Rules tab), `v2.css`
- `evals/metrics.py`, `evals/run.py`: score with your rules
- `tests/test_user_rules.py` (new, 19 tests); `tests/test_access_key.py` (stub signature); `README.md` API table; step 5 plan uses the new company types

**What I learned**
- **A rule is data with two faces.** The text is for the AI (it reads instructions), and the check is for code (it verifies). Keeping them on one row means turning a rule off removes it from both places at once.
- **Hard vs style isn't the same as code vs AI.** Some style rules have a code check (amber badges), and some hard rules can't be checked yet (honesty needs the fact bank, one page needs rendering). The table records both: `kind` and `check_fn`.
- **Defaults + overrides** make the app multi-user ready without an onboarding flow: everyone starts with the pack and changes only what they disagree with.
- **Guard what's shared.** The dashboard now loads rules on every visit, so if that fails it falls back to the defaults instead of breaking.

**Changed from the plan**
- The default pack is a Python file (`default_rules.py`), not YAML, so no new dependency.
- **Your project names aren't in the defaults.** The spec's company-type heuristics name your own projects (Uni-Copilot, URECA…), and this file is in a public repo. The defaults say what *kind* of work to lead with. Add "Lead with Uni-Copilot for AI product roles" as your own rule in the app, where it stays private.
- The rule's settings live in its `params` and use the same names as the checker's settings, so they drop straight in.
- You can add style rules only: a hard rule needs a code check, which only the default pack has.
- Hard rules' wording can't be edited (it describes their check). They can be turned off, and those with settings can be tuned.

**Not done yet**
- Migration 010 isn't run, so the Rules tab hasn't been tried in the browser against the real database. Until it's run, the tab shows "run migrations/010_user_rules.sql" and badges use the defaults.

**Next**: Step 5, JD parser + eligibility gate (a fit check card in the drawer: are you eligible for this job, and why).

---

## Revision: fewer tables (11 Dec 2026)

**Why**: you asked whether all the planned tables were needed. They weren't: the plan had 8 new tables.

**The rule we settled on**
- **Table**: a list of items that other data points at by ID, or that keeps growing. The repo already did this with `status_events`.
- **Column**: small data that's always loaded and saved as one piece. The repo already did this with `users.cv_structure` and `user_job_tracking.tailored_cv`.
- At this size (one user, hundreds of rows) neither is faster. The question is which makes the code simpler and safer.

**What changed**
- **Rules** are now a JSON list in `users.rules`, not a `user_rules` table. The migration hadn't been run, so nothing needed moving. `migrations/010_user_rules.sql` now adds just that column. Rule IDs are strings: a default's ID is its key (e.g. `no_dashes`), and your own rules get `mine-…`. The Rules tab, the badges and the default pack work exactly as before.
- **The plan** now has **2 new tables** (`fact_bank`, built; `cv_feedback_events`, step 9) plus 6 columns:
  - `users.rules` (step 4; step 13's proposed rules go here too, marked `proposed`)
  - `users.eligibility_profile` (step 5)
  - `user_job_tracking.jd_profile` (step 5)
  - `user_job_tracking.tailor_run` (step 6: the latest run per job only)
  - `fact_bank.embedding` (step 7)
  - `users.profile_run` (step 14)
- Step 11 will save LangGraph's progress in `tailor_run` with a small custom checkpointer, instead of LangGraph's Postgres one, which creates 3 tables of its own.

**What we gave up**
- Only the latest tailoring run per job is kept. Your accept/edit/reject decisions still go to `cv_feedback_events`, so learning loses nothing.
- Saving one rule rewrites the whole list of about 30. Two browser tabs saving at the same moment could overwrite each other, which is fine for a single user.

**What I learned**
- Choosing between a table and a column depends on **how the data is used** (pointed at? growing? edited one item at a time?), not on how much there is.
- **Changing a schema is cheapest before the migration runs.** After that, it means moving data too.
- `fact_bank` stays a table: later steps point at single facts ("this rewrite uses fact #12"), and the database blocks duplicate facts for free.

---

## Step 5: JD parser + eligibility gate (11 Dec 2026)

**Status**: built and tested. To use it: run `migrations/011_jd_profile_eligibility.sql` in Supabase, fill in **My CV → About me**, then open any job's **CV** tab.

**What we built**
- **JD parser** (`cv_tailor/jd_parser.py`): one Gemini call reads a job description into fields: role, company type (the 7 types from step 4), requirements (must / nice), year of study, graduation window, minimum duration, start window, locations, work mode and work authorisation. For each field it also **quotes the JD's own words**. It's saved on the tracked job with a hash of the description, so it's only read again after you edit the JD.
- **Eligibility gate** (`cv_tailor/eligibility.py`): **plain code, no AI**. Six checks compare the parsed JD with your About me details. Each one says *pass*, *warn* (worth checking), *block*, or *unknown* (the JD doesn't say, or you haven't filled it in). Overall: **Blocked** if any check blocks, **Check this** if any warns, else **Eligible**. "Unknown" never blocks: a JD that says nothing isn't a reason not to apply.
- **Advice** for each blocker, from your spec's "say so plainly and suggest whether to apply anyway, and how".
- **Fit check card** at the top of each job's CV tab: the verdict, each check with its reason and the JD quote, what the JD doesn't state, and the advice. For a **blocked** job, the Generate button becomes **Tailor anyway**, so you decide on purpose.
- **About me** tab on My CV: year of study, graduation month, available from/to, where you can work, where you can work without a visa.

| Check | Blocks when |
| --- | --- |
| Year of study | the JD's years (or final / penultimate year) don't include you. Final year means graduating within 12 months; penultimate means 13–24 months. |
| Graduation | your graduation month is outside the JD's window |
| Duration | your availability is shorter than the minimum |
| Start date | no start date in the JD's window lets you finish the minimum duration before you're gone |
| Location | no JD location matches a place you listed (remote always passes) |
| Work authorisation | never blocks, only warns: it's free text, so a mismatch is worth checking, not a hard no |

**Files changed**
- `migrations/011_jd_profile_eligibility.sql` (new): `user_job_tracking.jd_profile`, `users.eligibility_profile`
- `src/job_hunt_agent/cv_tailor/jd_parser.py`, `eligibility.py` (new); `llm.py` (`jd_parse` node)
- `src/job_hunt_agent/api.py`: `GET /api/tracker/{id}/fit`, `GET/PUT /api/me/eligibility`
- `front-end/src/v2/FitCheck.jsx`, `AboutMe.jsx` (new); `Drawer.jsx` (card + Tailor anyway); `CVPage.jsx` (About me tab); `v2.css`
- `tests/test_eligibility.py` (new, 18 tests); `README.md` API table

**Tried on a real Gemini call** (a made-up BI internship: "final-year students", "minimum of 12 weeks, starting between November 2026 and January 2027", Bangkok, "must be eligible to work in Thailand"; your details: Year 2, graduating May 2029, available 25 May to 31 Jul 2027)
- The parser got every field right: company type `bi_analytics`, 6 requirements (5 must, 1 nice), final year, 12 weeks, Nov 2026 to Jan 2027, Bangkok, the work-authorisation line. Each came with the right quote.
- The gate said **Blocked** for three reasons: "Wants final-year students. You're Year 2, graduating May 2029.", "Needs at least 12 weeks. You're available about 10 weeks.", and "Starts Nov 2026 to Jan 2027. You're available 25 May 2027 to 31 Jul 2027." Location and work authorisation passed. That's exactly the Shopee case from your spec.

**What I learned**
- **"LLM extracts, code decides" in full.** The AI turns messy wording ("penultimate-year", "3 months", "next summer") into fields. Plain code compares those fields with your details. The decision is the same every time, every reason can be explained, and every check has a test.
- **Make the AI show its evidence.** Asking for a quote per field costs little and lets you check a verdict at a glance.
- **Don't let the AI guess.** Months must come back as `YYYY-MM`; anything else ("summer 2027") is dropped in code rather than interpreted.
- **"Not stated" is not "no".** Treating unknowns as neutral avoids blocking jobs just because the JD is vague.
- **Cache by content, not by time.** Hashing the description means an edited JD is read again automatically, and an unchanged one never costs another call.

**Changed from the plan**
- The parsed JD is saved per tracked job (`user_job_tracking.jd_profile`), not in a shared `job_profiles` table (the fewer-tables revision).
- Durations are in **weeks** (the spec's examples are "12-week minimum", "~10 weeks"), availability is by **day**, and JD windows are by month.
- "Final / penultimate year" is worked out from your graduation date, so there's no need to enter how long your course is.
- Guests get no fit check: it compares jobs with your private details, and reading a new JD costs an AI call.
- The fit score and A/B/C tier wait for step 7, which needs evidence from your facts.

**Assumption to know**: "Year of study" compares with the year you entered **now**, not the year you'll be in during the internship. Update it on About me when you move up a year.

**Next**: Step 6, the pipeline skeleton: tailoring runs in the background, with live progress steps in the drawer.

---

## Step 6: Pipeline skeleton + runs (11 Dec 2026)

**Status**: built and tested, not yet tried in the browser. To use it: run `migrations/012_tailor_run.sql` in Supabase, then open a job's **CV** tab → **New** → **Tailor my CV**.

**What we built**
- **The engine** (`cv_tailor/pipeline.py`): a plain-Python state machine.
  - **State** (`cv_tailor/state.py`): one `TailorState` object passed from step to step. Each step fills in its own part.
  - **Nodes**: plain functions `(state, ctx) -> state`, run in order. Version 1 is `read_jd → check_fit → write_suggestions → check_rules`: today's tailor agent, now inside the engine. Later steps swap nodes; the runner stays the same.
  - **Trace**: each step records its status, seconds, AI calls, tokens and a one-line note.
  - **Stopping early**: a step sets `stopped_reason` and the rest are skipped. A blocked job stops after `check_fit` unless you chose **Tailor anyway**; an error in a step ends the run instead of crashing it.
  - The runner never touches the database. It calls `on_progress` when the trace changes, so the API saves it and the evals ignore it.
- **Budget** (`cv_tailor/llm.py`): a run may make at most 40 AI calls and use 150,000 tokens. Every Gemini call inside a run counts, and the one that would go past the limit is refused before it reaches Gemini. `MeteredClient` wraps the old tailor agent's own Gemini client, so its calls count too.
- **Background runs** (`api.py`): `POST /api/tracker/{id}/tailor-run` saves a queued run and answers straight away; the run happens in the background and saves its progress to `user_job_tracking.tailor_run` after every step. `GET` returns it, and the drawer polls every 2 s. A job can't run twice at once, and a run still "running" after 10 minutes shows as interrupted (e.g. Render restarted).
- **Drawer**: a **New / Classic** switch on the CV tab (remembered per browser). New shows each step live (○ pending, ⟳ running, ✓ done, ■ stopped, ✕ failed, – skipped) with its time, then the suggestions, then a **How this was made** table. Classic is the old Generate button, unchanged.
- **Evals**: a `pipeline_v1` pipeline runs the engine with every call going through the eval cache.

**Tried for real** (`examples/` September CV + sample JD, no database): 4 steps, all done.

| Step | Time | AI calls | Tokens | Note |
| --- | --- | --- | --- | --- |
| Reading the job description | 1.6 s | 1 | 843 | bi_analytics, 4 requirements |
| Checking eligibility | 0.0 s | 0 | 0 | eligible |
| Writing suggestions | 12.9 s | 15 | 4,424 | 21 rewrites across 13 of 13 CV entries |
| Checking your rules | 0.0 s | 0 | 0 | 10 of 21 rewrites break a hard rule |

**Files changed**
- `migrations/012_tailor_run.sql` (new): `user_job_tracking.tailor_run`
- `src/job_hunt_agent/cv_tailor/pipeline.py`, `state.py`, `suggestions.py` (new). `suggestions.py` is the drawer's suggestion builder, moved out of `api.py` so the pipeline can use it.
- `src/job_hunt_agent/cv_tailor/llm.py`: `Budget`, `budget_scope`, `MeteredClient`
- `src/job_hunt_agent/api.py`: the run endpoints and `execute_run`; the fit check's JD reading is split into small helpers the runs share
- `front-end/src/v2/TailorRun.jsx`, `Suggestions.jsx` (new; `Suggestions.jsx` holds the suggestion list, copy buttons and rule badges, moved out of `Drawer.jsx`), `Drawer.jsx` (New / Classic), `v2.css`
- `evals/pipelines.py` (`pipeline_v1`), `evals/llm_cache.py` (cache keys for configs holding a schema class)
- `tests/test_pipeline.py` (new, 19 tests, including the hardening below), `tests/test_evals.py` (`pipeline_v1` scores like `current`)

**What I learned**
- **An orchestrator is small.** State, a list of functions, a loop, a trace, and a rule for stopping: about 60 lines. Frameworks add more (branches, pausing for a human, resuming after a crash), which is what step 11 compares.
- **Tracing is what makes an AI pipeline debuggable.** The first real run showed at a glance that writing takes 13 of the 15 seconds and 15 of the 16 calls.
- **Budgets belong in the call path, not in each step.** Counting inside the one function every Gemini call goes through (and a wrapper for the old agent) means no step can forget to count.
- **Long work in a web app = start, return an ID, poll.** The request ends at once; the work saves its own progress.
- **Tests should copy what the real thing does.** One test failed because the fake database kept a live reference to the run instead of a snapshot of it, as the real database would.

**Changed from the plan**
- The cap is 40 calls (not 25): the classic agent took 16 on a 13-entry CV, and a bigger CV would get close to 25.
- Runs are saved in a `tailor_run` column (latest run only), not a `tailoring_runs` table (the fewer-tables revision). Endpoints are per job (`/api/tracker/{id}/tailor-run`) rather than per run ID.
- The run saves its trace and result, not the whole state (the CV is already in `users`).
- A stale run is detected when it's read, rather than by a cleanup job on startup.

**Not done yet**
- Not tried in the browser: it needs migration 012 in Supabase first.

**Next**: Step 7, the evidence mapper, the first real agent: for each requirement in the JD, it searches your confirmed facts with tool calls and shows a ✓ / ~ / ✗ requirements match.

### Step 6, hardening: rate limits (11 Dec 2026)

**Why**: you asked whether Gemini can take ~16 calls in 15 seconds. It did once, but the old tailor agent made 14 of those calls with **no retry**, so a "too many requests" answer (429) would have failed the whole run, and the Classic button too.

**What changed**
- **One retry path for every Gemini call** (`llm.with_retries`): a 429 (rate limit) or 503 (Gemini overloaded) waits 5, 15, 30, then 60 seconds and tries again. Other errors aren't retried. Only answers count against the run's budget, not refused tries.
- **The old tailor agent uses it too**: its Gemini client is a `MeteredClient` from the moment it's created, so the Classic button gets retries as well, not just pipeline runs.
- **A limit that never clears** (most likely the daily one) raises `RateLimited`. The run stops with a plain message ("Gemini's limit was reached… try again later") instead of a raw error.
- **One run at a time across all jobs** (`RUN_SLOT` in `api.py`): starting several jobs at once no longer adds up to more calls a minute. The others show "queued" until it's their turn.

**What I learned**
- A retry only helps if **every** call path has it. The weak spot was the oldest code, which bypassed the new wrapper.
- Retrying solves **per-minute** limits, not **daily** ones. So after a bounded number of waits, stop and say so plainly.
- Limiting how many runs happen at once is the cheapest way to stay under a rate limit.
- The real fix is fewer calls: steps 8 and 10 replace "one call per CV entry" with about one call for the whole CV.

---

## Step 7: Evidence mapper, first agent (11 Dec 2026)

**Status**: built and tested, not yet tried in the browser. To use it: run `migrations/013_fact_embedding.sql`, have some **confirmed facts** (My CV → Facts), then run **Tailor my CV** (New) on a job.

**What we built**
- **The evidence mapper** (`cv_tailor/evidence.py`): for each skill, experience or education requirement in the JD, it finds the confirmed fact that proves it (**strong**), something close (**partial**), or says honestly that nothing does (**gap**, with a cover-letter hint: the closest honest equivalent).
- **It's an agent**, the first in the pipeline. The loop is written out by hand:
  1. The model gets the requirements and two tools.
  2. It answers with **tool calls**; our code runs them and sends the results back.
  3. That repeats until it says DONE (at most 6 rounds).
  4. One more call, without tools, turns what was found into a schema-checked answer.
  5. **Code checks the answer**: a fact ID the user doesn't have (or hasn't confirmed) is dropped; a strong/partial with no valid fact left becomes a gap; a gap cites nothing.
- **The two tools** (read-only, only your confirmed facts; any other tool name is refused):
  - `search_facts(query, k)`: the facts closest in meaning, using embeddings (`cv_tailor/embeddings.py`, `gemini-embedding-001`, 768 numbers per text). All searches in one turn share one embedding call.
  - `get_fact(fact_id)`: one fact in full.
- **Embeddings are stored** on each fact (`fact_bank.embedding`). A fact without one (new, or text just edited) gets one in the next run, which saves it.
- **Fit score** (code): must-haves count double; strong = 1, partial = ½, gap = 0. Tier A from 75%, B from 50%, else C.
- **New pipeline step** "Matching your facts", between the fit check and the writer: `read_jd → check_fit → map_evidence → write_suggestions → check_rules`. The writer doesn't use the evidence yet (step 8's planner will).
- **Drawer**: a **Requirements match** card (✓ / ~ / ✗ per requirement, the fact that proves it, a cover-letter hint for gaps, the tier), and **How this was made** lists every tool call the agent made.
- **Evals**: `pipeline_v2` (with the agent) and `pipeline_v2_retrieval` (the same, with plain retrieval instead), plus a "Requirements with evidence" column. The eval cache now saves and replays tool calls.

**Agent vs. no agent, on a real run** (13 facts from your spec §7; a made-up AI-engineering JD with 8 requirements, including LangGraph and C# as deliberate gaps)

| | Agent | Retrieval only (nearest facts by similarity) |
| --- | --- | --- |
| AI calls | 4 (1 search turn, 1 "done" turn, 1 embedding, 1 answer) | 1 |
| Tokens | ~5,600 | ~50 |
| Result | 6 strong, 2 gaps: all correct, each citing the right fact | 3 strong, 3 partial, 2 gaps: directions mostly right, but it underrates "Python and SQL" and cites unrelated "top 3" facts |
| Fit | Tier A (85%) | Tier B (62%) |
| Cover-letter hint | LangGraph: "your MCP servers and agent tool calling" | none |

**What I learned**
- **Tool calling is a conversation.** The model doesn't run anything: it *asks* for a tool with arguments, your code runs it, and you send the result back as the next message. An "agent" is that conversation in a loop, with a way out.
- **What made the difference was judgement, not looping.** In both real runs, the agent made all 8 searches in its *first* turn, never searched again, and still beat retrieval clearly. Similarity scores alone can't tell a real match (0.56, "Python and SQL") from a non-match (0.53, "LangGraph"); reading the facts can. On this data, "search everything at once, then judge" was enough. The loop allowance (up to 6 rounds) is a safety net for harder JDs, and the evals with your real cases will show whether it's ever used.
- **Thresholds have to come from real data.** My guessed similarity cut-offs (0.75 / 0.65) were above every real score (0.49–0.69); they were recalibrated from the run.
- **Never trust the agent's citations.** Code re-checks every fact ID against your confirmed facts, so a made-up or unconfirmed fact can't reach the CV.
- **Keep tools read-only and few.** Two read-only tools over your own confirmed facts means the worst a confused agent can do is a bad search.

**Files changed**
- `migrations/013_fact_embedding.sql` (new): `fact_bank.embedding`
- `src/job_hunt_agent/cv_tailor/evidence.py`, `embeddings.py` (new); `pipeline.py` (`map_evidence` step, `PIPELINE_V2`, the run's call cap raised to 60, tool calls in the trace); `state.py` (facts, evidence, fit); `llm.py` (prompts can be a conversation; model names for the agent)
- `src/job_hunt_agent/api.py`: runs get your confirmed facts and save new embeddings; editing a fact's text clears its embedding; the run's result includes the evidence and fit
- `front-end/src/v2/TailorRun.jsx` (Requirements match, tool calls), `v2.css`
- `evals/`: `pipeline_v2`, `pipeline_v2_retrieval`, facts on each case, tool calls in the cache, the new column
- `tests/test_evidence.py` (new, 15 tests); `tests/test_pipeline.py`, `tests/test_evals.py` updated

**Changed from the plan**
- The final answer is a separate call without tools, given every fact the searches found. Asking for JSON in the same call as tools isn't reliable with Gemini, and a fresh prompt keeps the answer focused.
- The fit score shows in the Requirements match card (after a run), not the Fit check card: it needs the evidence, which only a run has.
- Requirements in the "other" category (availability, work authorisation) aren't mapped: they're the fit check's job.
- The embedding cache table became a column on the facts (the fewer-tables revision).

**Next**: Step 8, the planner: turns the evidence into a change list with exact replacement text. This is the MVP.

---

## Step 8: Planner + change list, the MVP (11 Dec 2026)

**Status**: built and tested, not yet tried in the browser. No migration. Use it with **Tailor my CV** (New) on a job.

**What we built**
- **The planner** (`cv_tailor/planner.py`): **one AI call** that sees the CV (with ids and line counts), the job, the evidence from step 7, your confirmed facts, your rules for this company type and your availability. It returns a short change list: rewrite, add, cut, skills line, header, or reorder, each with exact text, a one-line reason, must-fix or optional, and the facts it uses. Plus a "keep as is" list.
- **Not an agent, on purpose.** Nothing needs looking up, so one well-fed call does the job; a loop would add cost and nothing else.
- **Code checks every change** (`check_plan`):
  - the target (bullet, entry, section) must exist, or the change is dropped
  - the new text is checked against your rules (badges)
  - every number and tool must be in the bullet it replaces or a cited confirmed fact, or the change is **"check before using"**
  - **all of a bullet's numbers must come from one source**, so one piece of work's results can't be claimed for another
  - a bullet's facts must be from **that entry's project**
- **Line budget** (code): the plan may not make the CV longer. If it does, the planner is asked once more with the numbers; if it's still longer, a must-fix "Length" card says by how much.
- **Verdict** (code): no must-fix gives **"Ready to send"** plus at most 3 optional tweaks (more behind a button); otherwise **"N must-fix changes"**.
- **Pipeline v3**: `read_jd → check_fit → map_evidence → plan_changes → verify_plan`. The planner replaces the classic writer, so a run drops from ~16 AI calls to ~9 (7 of them the evidence agent).
- **Drawer**: the plan view with the verdict, change cards (was / now, reason, facts used, rule badges, a red "check before using" note when needed, copy buttons) and a collapsible "Keep as is".
- **Extraction** now also reads the CV's header line (on the next upload).
- **Evals**: `pipeline_v3` scores the master CV with every change that passed the checks. The claim checker moved to `cv_tailor/claims.py`, shared by the app and the evals.

**Tried for real** (your September CV, your spec's facts, a made-up BI internship)

The first run showed what the checks were missing:

| Problem in the plan | Fix |
| --- | --- |
| A rewrite described the **master data platform** (fact 1) but kept "**86% and runtime 37%**", the results of *different* work. Every number existed in some source, so the claim check passed. | Code: all of a bullet's numbers must come from **one** source, or it's "check before using" |
| A text-to-SQL agent bullet (your Analyst Agent project) was **added under Rabbit Start Quickathon**, because that CV has no Analyst Agent entry | Code: a bullet's facts must be from that entry's project. Prompt: never put a bullet under another project |
| **7 of 7** changes marked must-fix | Prompt: must-fix only for what would hurt this application; most changes optional |
| Still 3 lines too long after the re-ask | (The budget card caught it, as designed) |

Second run (with your availability, which also made the fit check **block** the 10-week JD; the run went on with "Tailor anyway"):

| Step | AI calls | Time | Note |
| --- | --- | --- | --- |
| Reading the JD | 1 | 2.2 s | bi_analytics, 4 requirements |
| Checking eligibility | 0 | 0 s | blocked (tailoring anyway) |
| Matching your facts | 7 | 6.8 s | 3 strong, 1 gap · Tier A (86%) |
| Planning changes | 1 | 2.6 s | 5 changes, no re-ask needed |
| Checking the plan | 0 | 0 s | 4 must-fix · 0 check-first · 3 break a hard rule · lines −1 |

- The header became "Data Engineering · Business Intelligence | Summer 2027 (May - Jul)", with dates from your About me.
- Each rewrite took its results from a single fact, nothing went under the wrong project, and the CV got a line shorter.
- 3 rewrites leave a short second line: the badges show it, and step 10's writer is what fixes that.
- The planner still marks most changes must-fix, so it leans cautious.

**What I learned**
- **"Every number exists somewhere" isn't the same as "every number is true here".** Checking claims one by one missed numbers moved between pieces of work. The fix was a stronger code check (one source per bullet), not a better prompt.
- **Not everything should be an agent.** The planner needs judgement but no lookups, so one call plus code checks is simpler, cheaper and easier to test.
- **LLMs are bad at arithmetic constraints, code is good at them.** Counting lines and keeping the page budget is code's job; the planner just gets told the numbers.
- **Reading real output beats guessing.** Every check added in this step came from reading one run's plan.

**Files changed**
- `src/job_hunt_agent/cv_tailor/planner.py`, `claims.py` (new); `pipeline.py` (`plan_changes`, `verify_plan`, `PIPELINE_V3`, rules for prompts); `state.py`; `llm.py` (`planner` model)
- `src/job_hunt_agent/api.py`: runs get your saved rules; the result includes the plan
- `src/job_hunt_agent/extract_agent.py`: reads the header line
- `front-end/src/v2/Plan.jsx` (new), `TailorRun.jsx`, `Suggestions.jsx` (exports), `v2.css`
- `evals/pipelines.py` (`pipeline_v3`), `evals/metrics.py` (uses `claims.py`)
- `tests/test_planner.py` (new, 18 tests); `tests/test_pipeline.py` updated

**Changed from the plan**
- No bullet "move" type yet (rewrite, add, cut, skills, header, reorder cover the spec's change list).
- The "confirm first" state covers two new code checks (one source per bullet, same project), not only unsupported claims.
- Adding a whole new project entry isn't supported yet: the planner is told not to put a bullet under another project instead.
- The cards are read-only; accept / edit / reject is step 9.

**Next**: Step 9, human review: accept, edit or reject each change, a live rule check while editing, and your decisions saved for learning later.

### Step 8, after first use: clearer results (11 Dec 2026)

**Why**: your first real run on the site was confusing in several places, and showed one bug.

| What was confusing | Fix |
| --- | --- |
| Italic quotes under each requirement looked like new bullets to add | They're the facts that prove it. Now labelled "Shown by your facts (already on My CV → Facts, nothing to add)", in plain text, inside each requirement's dropdown |
| "Tier B · 73%" meant nothing | "**73% match**", with one line saying what it measures. Not called an "ATS score": real ATS systems score keywords with formulas we can't know, so that label would mislead |
| `must` / `nice` | "Required" / "Nice to have" |
| "1 must-have requirement with no confirmed fact" | Names it: "**Missing (required):** Kotlin. None of your confirmed facts shows this…" |
| Explanations said "Fact 1 states…" | The evidence prompt now asks for plain words, never fact ids |
| A long list before the suggestions | A short summary (✓ proven · ~ partly · ✗ missing) stays visible; the requirements sit under "See all N requirements", one dropdown each |
| Change cards with no bullet text | The verdict now says what kind of changes there are, e.g. "Header line, Project order · no bullet changes needed" |
| `#27 #28` on a change | "Based on 2 of your facts", which opens to the fact text |

**The bug**: a **"Length: 1 line longer"** must-fix appeared when the only "addition" was a new header line. Your CV was read before header lines were extracted, so the app thought there was no header and counted the new one as an extra line. A CV always has a header, so the line budget no longer counts it.

**Also**: the header rule counted "&" as a word, so "Back-End & AI Engineering" was called too long. "&" and "and" no longer count.

**What I learned**: a result can be correct and still useless if it isn't explained. Labels that are obvious to the person who built it ("Tier B", "must", "#27") mean nothing to the person using it. Say what it is, in plain words, where it's shown.

---

## Step 8b: Start from any job's CV (11 Dec 2026)

**Status**: built and tested, not yet tried in the browser. To use it: run `migrations/014_upload_cv_structure.sql`.

**Why**: you asked what tailoring is based on. It was always your **master CV** (My CV), plus facts, rules and About me. The CV and cover letter in a job's *My Uploads* were stored files only, never read. Your behaviour spec says you never start from scratch: you take the closest previous CV and tailor that (e.g. Agoda's CV for Shopee). So a run should be able to start from a CV you've already made for **any** job, not only the one you're tailoring.

**What we built**
- A **"Start from"** dropdown next to **Tailor my CV**: *My master CV*, then every tracked job with an uploaded CV ("This job's uploaded CV" first, then e.g. "CV uploaded for Agoda · AI Engineer Intern"). Word files are listed but can't be picked.
- A new first pipeline step, **"Reading your CV"** (`read_cv`). For the master CV it does nothing. For a job's CV it reads the PDF once, with the same extraction as My CV, and saves the result in `user_job_tracking.upload_cv_structure` **on the job the CV belongs to**, so reusing the Agoda CV for several jobs reads it once. Uploading a new CV file or deleting it clears it.
- Only PDFs can be read; a Word file gets a clear message. Starting from a job's CV doesn't need a master CV at all.
- The result says "Tailored from your master CV" or "…the CV uploaded for Agoda · AI Engineer Intern".
- CV extraction now uses the same retries and run budget as every other Gemini call.
- The cover letter is still not read: it doesn't affect the CV. A cover-letter feature could use it later, with the gap hints from step 7.

**Files changed**: `migrations/014_upload_cv_structure.sql` (new); `cv_tailor/pipeline.py` (`read_cv`), `state.py`; `api.py` (start from, reading and saving the job's CV, clearing it on upload/delete); `extract_agent.py` (metered); `TailorRun.jsx`, `Drawer.jsx`, `v2.css`; `tests/test_pipeline.py` (6 new tests).

**What I learned**: before tailoring, ask *what's being tailored*. The input matters as much as the steps. And when something expensive (reading a PDF with an AI call) has to happen, do it once and keep the result next to the thing it came from, cleared when that thing changes.

### Fit check fixes after real use (11 Dec 2026)

**Why**: a real JD was blocked for two wrong reasons (and one right one).

| Card said | What was wrong | Fix |
| --- | --- | --- |
| ✗ Year of study: "Wants Year 4 students", quoting "Currently enrolled in a **4-year degree program**" | The AI read a **course length** as a year of study | Prompt: a course length isn't a year of study. **Code:** if the quote names a course length ("4-year degree") and no year of study ("Year 3", "final year"), the year requirement is dropped |
| ✗ Duration: "Needs at least 12 weeks. You're available **about 12 weeks**" | 10 May to 30 Jul is 82 days counting both ends (11.7 weeks); the check counted 81 days, then rounded the display to "12", contradicting its own ✗ | Count both end days, show one decimal ("11.7 weeks"), and if you're less than a week short it's **Check this** ("2 days short"), not Blocked |
| ✗ Start date: "Starts Nov 2026 to Jan 2027" | Nothing: the JD says so, and you're available from May 2027 | — |

Saved JD readings now carry a **parser version**. Bumping it (now 2) makes every older saved reading get read again, so a fixed prompt reaches jobs that were already checked.

**What I learned**
- **A code check behind the prompt.** The prompt fix makes the mistake rare; the course-length check makes it harmless, even when the AI gets it wrong again.
- **Never round a number next to a verdict it contradicts.** "About 12 weeks" next to "needs 12" reads as a bug, even when the maths is right underneath.
- **Hard cut-offs need a margin.** Two days short of a minimum is a question for the recruiter, not a no.
- **Cached AI answers need a version**, or fixing the prompt doesn't fix anything already saved.

---

## Step 9: Human review + feedback capture (11 Dec 2026)

**Status**: built and tested, not yet tried in the browser. To use it: run `migrations/015_cv_feedback_events.sql`, then **Run again** on a job (runs from before this step can't be reviewed: they didn't save the CV they started from).

**What we built**
- **Accept / Edit / Reject** on every change card (`cv_tailor/review.py`, all code):
  - **Accept** keeps the suggestion. A "check before using" change can't be accepted until it's fixed: one whose claims aren't in a confirmed fact becomes acceptable once you add the fact (**Add as fact** pre-fills the form), and one mixing two works or projects has to be edited.
  - **Edit** opens the text with a **live check** as you type (half a second after you stop): estimated lines, rule badges, and any number or tool not in your confirmed facts. Your own words are yours to save, so the check warns rather than blocks.
  - **Reject** offers one-click reasons: too long · not my wording · not true · not relevant · other, or none.
  - **Undo** on any decision. Cuts and reorders can be accepted or rejected, not edited. The "Length" note has no buttons, since it isn't a change.
- **Final CV**: the CV the run started from with every accepted or edited change made, a "3 of 5 changes reviewed" counter, **Copy all** (plain text, sections and bullets) and **Copy changed lines only**, plus a preview with the changed lines highlighted.
- **Feedback events** (`cv_feedback_events`, the second and last new table): one row per decision with the original line, what the AI suggested, what you kept, the reason and the job's company type. Changing a decision updates its row; undo deletes it.
- Decisions are also kept on the run's change cards, so the drawer shows them after a reload. Each request names its run, so a decision for a run that's been replaced is refused.
- The run's result now keeps the CV it started from and the company type.
- `evals/usage_report.py`: from your real decisions, how often each kind of change is accepted, edited or rejected, and why.

**Files changed**
- `migrations/015_cv_feedback_events.sql` (new)
- `src/job_hunt_agent/cv_tailor/review.py` (new)
- `src/job_hunt_agent/api.py`: `PUT …/tailor-run/changes/{id}` (accept / edit / reject / undo), `POST …/changes/{id}/check`; runs return the review progress and final CV
- `front-end/src/v2/Plan.jsx` (buttons, edit box with live check, reasons, Add as fact, Final CV), `Facts.jsx` (the fact form is shared), `TailorRun.jsx`, `v2.css`
- `evals/usage_report.py` (new)
- `tests/test_review.py` (new, 17 tests)

**What I learned**
- **The human is a pipeline step too.** The run doesn't end when the AI is done: it ends when you've decided. Your decisions are its last input.
- **Capture the why when it's cheap.** A reason chip is one click now; working out later why a suggestion was rejected, from a diff, is guesswork.
- **Warn on your own words, block on the AI's.** An unbacked claim the AI wrote can't be accepted; the same claim in your own edit only gets a warning, because you're the one who knows whether it's true.
- **Name the thing you're changing.** Each decision carries the run's ID, so a click on a stale page can't change a newer run.

**Changed from the plan**
- Runs keep `status: done`; how far the review has got is worked out from the decisions instead of a separate "reviewed" status.
- The live check also flags claims not in your confirmed facts, not only rule problems.

**Next**: Step 10, the writer agent: it writes each change's text itself and checks its own work with tools (rules, line count, facts) until it passes.

---

## Step 10: Writer with tools, second agent (11 Dec 2026)

**Status**: built and tested, not yet tried in the browser. No migration.

**What we built**
- **The writer** (`cv_tailor/writer.py`): an agent that rewrites one change's text until it passes every check. It only runs on drafts that **fail** a check (a hard rule, a claim no fact backs, numbers from two works); a draft that passes costs nothing extra.
- **Four tools, all plain code**: `check_rules` (your hard rules), `count_lines` (lines and how full the last one is), `verify_numbers` (unbacked numbers and tools, numbers from different facts), `lookup_fact` (only this change's cited facts).
- **The loop stops in code**: as soon as a version the writer checked passes every code check, it's used. Otherwise at most 4 turns, then one last "give me your best version". Code re-checks the final text anyway; one that still fails shows as **"Needs your edit"**, and a rewrite that's worse than the draft is thrown away.
- **New pipeline step** "Polishing the wording" between planning and checking: `read_cv → read_jd → check_fit → map_evidence → plan_changes → write_changes → verify_plan`.
- **Cards** say what happened: "Polished: the first draft had … Fixed and checked again", or "Needs your edit: the writer couldn't fix …". The writer's tool calls appear in "How this was made".
- **Evals**: `pipeline_v4_tools` and `pipeline_v4_critic` (a critic model lists problems in words, then one rewrite), next to `pipeline_v3` (the planner's text as it is).
- Two fixes found on the way: the planner now gets your availability as "May - Jul 2027" (it was copying "2027-05-25 - 2027-07-31" into the header), and `verify_numbers` doesn't treat a header's year as a claim.

**Tools vs. critic, on real Gemini** (6 drafts that each fail a check: a short second line, a dash, a colon, a made-up number, a 3-line bullet, a header in the wrong format; your September CV and your spec's facts)

| | Writer with tools (first version) | Writer with tools (stops in code) | Critic + one rewrite |
| --- | --- | --- | --- |
| Drafts that pass afterwards | 4 / 6 | **6 / 6** | **0 / 6** |
| AI calls | 30 | **10** | 8 |
| Tokens | ~29,500 | ~10,400 | ~4,100 |

- **The critic often said "NO PROBLEMS"** about a bullet with an em dash or a colon in it, and one of its rewrites added "[UNCONFIRMED - PLEASE CONFIRM FIRST]" into the header text. A model reading text for rule breaks is unreliable; a regex is not.
- **The first tools version wasted calls.** It checked one thing per turn and kept checking after a version had passed, using all 5 turns every time. Stopping in code as soon as a checked version passes (and asking for all three checks in one turn) cut the calls from 30 to 10 and fixed all 6.

**What I learned**
- **Exact feedback beats vague feedback.** "Second line is 11 characters" tells the model what to do; "seems a bit long" doesn't. That's the difference between a code tool and an AI critic, and it showed in the numbers (6/6 vs 0/6).
- **Let code decide when the agent is done.** The agent doesn't need to say "finished"; code can see a passing version and stop. That's cheaper and more reliable than trusting the model's own judgement of its work.
- **One small agent per bullet**, only for the bullets that need it, rather than one big agent for the whole CV: each loop has a narrow job, a tiny context, and a clear way to succeed.
- **The agent with tools costs more than the critic** (10 calls vs 8 here), but the critic's calls bought nothing.

**Files changed**
- `src/job_hunt_agent/cv_tailor/writer.py` (new)
- `src/job_hunt_agent/cv_tailor/planner.py`: the text checks are shared (`check_change_text`, `TextCheck`); cards carry the writer's note; availability formatted for the header
- `src/job_hunt_agent/cv_tailor/pipeline.py`: `write_changes` (via `polish`), `PIPELINE_V4`; `state.py`, `llm.py` (`writer` model)
- `front-end/src/v2/Plan.jsx` (the writer's note on cards), `v2.css`
- `evals/pipelines.py`: `pipeline_v4_tools`, `pipeline_v4_critic`
- `tests/test_writer.py` (new, 11 tests); `tests/test_pipeline.py` updated

**Changed from the plan**
- The planner still writes a first draft (with its reason); the writer only takes over when the draft fails a check. That keeps a good draft free and lets you see what the writer changed. (The plan had the planner give only an "intent" and the writer always writing.)
- The writer's tools check hard rules only; style rules stay as amber badges for you.

**Next**: Step 11, port the pipeline to LangGraph and compare it with the hand-built runner. (Before that: the interactive explainer of the pipeline you asked for.)

---

## Step 11: Port to LangGraph (12 Dec 2026)

**Status**: built and tested, tried on real Gemini (no database). The default engine is still **plain**: you choose which to keep. To try LangGraph in the app: run `migrations/016_tailor_checkpoint.sql`, add `PIPELINE_ENGINE=langgraph` to `.env` (and to Render's settings), restart, then **Run again** on a job. Runs started before the switch keep the engine they started on.

**What we built**
- **The graph** (`cv_tailor/graph.py`): the same 7 steps as LangGraph nodes, in a `StateGraph` over the same `TailorState`.
  - Each node still runs through `run_step`, now shared by both engines (it used to be the inside of `run_pipeline`). So the trace, the budget and "an error ends the run, never crashes it" are the same code on both.
  - **Edges**: after each step, a small route function decides where to go: the end if the run stopped (blocked, budget, error), otherwise the next step.
  - **The planner's second try is an edge**, `plan_changes → plan_changes`, taken at most once when the plan makes the CV longer. The plain engine uses the same two functions (`plan_once`, `needs_replan`) inside one step.
  - **State vs. context**: the rules, the budget and the progress callback go in LangGraph's *run context*. Every node can read it, but it's never saved. The state is what gets saved.
- **Pause for review** (an *interrupt*): after "Checking the plan", the `human_review` node calls `interrupt()`. The graph saves where it is and stops. The run shows as done and you review exactly as before. **Finish review** (a new button) resumes the graph with your decisions (`Command(resume=decisions)`): `human_review` runs again from the top, and this time `interrupt()` hands back the decisions. Then `finish_review` checks the final CV.
- **Finish review**, on both engines (`review.finish_review`): locks your decisions and checks the final CV as a whole. That means its length against the CV you started from, plus every hard rule anywhere in the CV, including rules no single card can check (the same verb opening 3 bullets). Only problems your changes caused decide the verdict. Problems already in your CV sit in a collapsed list. On the plain engine the same function is called directly.
- **The saver** (`RowSaver`, ~75 lines): LangGraph's checkpointer interface, written for this app. It keeps only the latest checkpoint (plus "paused here, waiting for the user") as one JSON value, in a new column, `user_job_tracking.tailor_checkpoint`. The column is separate so the drawer's polling every 2 seconds doesn't download it. It's cleared when you finish the review, or when a run ends with nothing to review.
  - `durability="exit"`: LangGraph saves only when the graph stops (paused or done), not after every step. That's 2 database writes per run instead of about 9. A run cut off midway is started again anyway, so only the pause needs saving.
- **Engine switch**: `PIPELINE_ENGINE=plain|langgraph`. Each run remembers its engine, so Finish review resumes it the right way. "How this was made" says which engine ran it.
- **The drawing**: [graph.md](graph.md), drawn by LangGraph from the code.
- **Evals**: `pipeline_v4_langgraph`.

**Same result on both engines**

| Check | Result |
| --- | --- |
| Tests with a fake AI | Same final state and trace on the full 7 steps (including the planner's second try), a blocked job, an error and the budget running out |
| Eval replay (fake Gemini) | v4 recorded on the plain engine, then replayed into LangGraph: 0 new calls, identical scores |
| **Real Gemini** (the `examples/` CV, the sample JD, 13 facts from your spec) | LangGraph live: 16 AI calls, 19.5 s, paused for review. The same answers replayed into the plain engine gave an **identical final state and trace**. Resumed from a fresh saver (as after a server restart) with 3 decisions: the final check matched the plain code's exactly |

The real run on LangGraph:

| Step | AI calls | Tokens | Note |
| --- | --- | --- | --- |
| Reading the job description | 1 | 898 | bi_analytics, 4 requirements |
| Checking eligibility | 0 | 0 | eligible |
| Matching your facts | 5 | 3,419 | 3 strong, 1 partial, 0 gaps · 92% · 4 tool calls |
| Planning changes | 2 | 7,953 | 5 changes (asked again: the first plan made the CV longer) |
| Polishing the wording | 8 | 10,950 | 2 drafts failed a check · 1 fixed · 1 needs your edit |
| Checking the plan | 0 | 0 | 4 must-fix · 2 check before using · 1 dropped (bad target) |

**What the real run found**

| Found | Fix |
| --- | --- |
| The evidence agent failed: *"Function call is missing a thought_signature"*, but only through the eval cache. The cache saved each tool call's name and arguments and rebuilt the reply from them. Gemini now refuses a tool call sent back without the hidden signature it came with. It would have broken every agent eval as soon as you add your cases. | The cache keeps the model's whole turn and replays it exactly (old cache files still work). Test added. The app itself was fine: it sends Gemini's real reply back. |
| The paused run was **258 KB**, mostly fact embeddings (768 numbers per fact, stored twice) | "Matching your facts" drops the embeddings once it has searched them, since nothing later uses them. Now **~21 KB** for a normal run. The first run after you confirm or edit facts is ~140 KB, because of that run's new embeddings (also saved on your facts) |
| The final check listed 17 problems, all of them already in the CV the run started from | Only problems your changes caused count. The rest go under "N problems already in the CV you started from" |
| Importing LangGraph takes **~6 s and ~55 MB** (mostly `langchain_core`). The API used 97 MB at start instead of 72 MB, on every start, even on the plain engine | LangGraph is imported only when a run uses it. A test checks that the plain engine never loads it |

Also seen, not this step's job: the planner again put a text-to-SQL bullet under the Quickathon project, and gave an EGCO bullet work from the Analyst Agent project. The code checks caught both ("check before using"). The prompt rule alone keeps failing; the code check is what holds.

**Plain vs. LangGraph, honestly**

| | Plain (step 6) | LangGraph |
| --- | --- | --- |
| Engine code | ~40 lines | ~75 lines (graph + pause) + ~75 lines (saver), plus 1 dependency (14 packages, 24 MB) |
| Branches and loops | `if`s in a loop; the planner's retry hidden inside a step | Declared edges, drawn for you |
| Pausing for a person | Not possible: the run ends, and review lives in the API | `interrupt()` + a saver: the run really waits, even across a restart |
| Debugging | Your own stack traces | Errors come from inside LangGraph's runner; writing the saver meant reading its source |
| Start-up cost | None | ~3 s and ~26 MB more when loaded |
| Keeping to 2 new tables | Yes | Only with a custom saver (the built-in Postgres one adds 3 tables and keeps every checkpoint) |

**Which I'd pick for this project**: plain, as the default. The pipeline is a straight line with one early exit and one retry, and review already happens at the end, through the API. LangGraph's real strength, a run that waits for a person **in the middle** and carries on later, isn't needed yet. It would earn its place with parallel steps, several pauses mid-run, a chat with memory, or a team that already uses it. Keeping it behind the switch until step 15 costs nothing, since the plain engine never loads it. The decision is yours.

**What I learned**
- **A graph framework declares what a runner does in code**: nodes, edges, state. What it really adds is pausing, resuming and the drawing.
- **State is saved, context is handed in.** Rules, budget and callbacks don't belong in a checkpoint.
- **A checkpoint is the state plus "what's next" plus pending writes.** A pause is just a pending write. Resuming re-runs the paused node from the top, so code before `interrupt()` must be safe to run twice.
- **When to save is a design choice**: after every step (resume after a crash) or only at the pause (fewer writes, redo a cut-off run). This app only needs the pause.
- **To prove two engines match, record once and replay into both.** Same answers in, so any difference is the engine's.
- **Frameworks have weight**: ~6 s and tens of MB just to import. On a 512 MB server, load it only when it's used.
- **Real runs keep finding what tests miss**: the thought signature, the size of the saved state, a final check too noisy to be useful.

**Changed from the plan**
- **The trace comes from the shared `run_step`, not from LangGraph's streamed updates.** The drawer needs "running" before a step starts, and both engines must record identical traces. Streaming would be a second way to the same result.
- **A column of its own** (`tailor_checkpoint`), not inside `tailor_run`, so polling stays small.
- **The loop is on the planner itself**, not `verify_plan → plan`. Looping from the end would run the writer twice and give a different result from the plain engine.
- **Review**: each decision is still saved by the API as you make it (feedback events). Only **Finish review** resumes the graph. Finish review and its final check are new, and both engines have them.
- **"Same eval numbers"** is shown with replay tests and one recorded real run, because `evals/cases/` is still empty.
- **Also fixed: the eval cache** now keeps Gemini's thought signatures.
- The default engine stays `plain` until you choose.

**Files changed**
- `src/job_hunt_agent/cv_tailor/graph.py` (new): the graph, the pause, `RowSaver`
- `src/job_hunt_agent/cv_tailor/pipeline.py`: `run_step` shared by both engines, `plan_once` + `needs_replan`, `PIPELINE_ENGINE`; `read_cv` drops the PDF once read, `map_evidence` drops embeddings once searched
- `src/job_hunt_agent/cv_tailor/review.py`: `finish_review`; `state.py`: `review_decisions`, `final_check`
- `src/job_hunt_agent/api.py`: runs remember their engine, `POST …/tailor-run/finish`, decisions locked after finishing, the checkpoint column, LangGraph imported only when used
- `migrations/016_tailor_checkpoint.sql` (new)
- `front-end/src/v2/Plan.jsx` (Finish review, the final check, locked cards), `TailorRun.jsx` (engine in "How this was made"), `v2.css`
- `evals/pipelines.py` (`pipeline_v4_langgraph`), `evals/llm_cache.py` (whole model turn kept)
- `tests/test_graph.py` (new, 12 tests); `test_pipeline.py`, `test_review.py`, `test_evals.py` updated (306 tests)
- `docs/cv-tailoring/graph.md` (new), `README.md` (`PIPELINE_ENGINE`), `pyproject.toml` / `uv.lock` (`langgraph`)

**Decision (12 Dec 2026)**: plain stays the default. Same results, no start-up cost, and review only happens at the end, so the pause adds nothing yet. LangGraph stays behind the switch until step 15.

**Next**: Step 12: render the final CV and check it really fits on one page.

---

## Step 12: Measured lines and one-page check (12 Dec 2026)

**Status**: built and tested, tried on real Gemini (no database). No migration. It works on the next **Run again**, as long as the CV you start from is a PDF (your master CV, or a job's uploaded CV). A Word file still works, with lines estimated as before.

**Chosen**: option 2 from the plan, **check only**. The app measures lines and the page from your real CV, but doesn't make a PDF for you to send. You keep editing your own Word file, as you do now.

**What we built**
- **Measuring** (`cv_tailor/measure.py`, all code, no AI):
  - **Letter widths.** Calibri can't go in a public repo or on Render, but **Carlito** can: a free font (SIL Open Font License) with exactly Calibri's letter widths. The same goes for Arimo (Arial), Tinos (Times New Roman) and Caladea (Cambria). `font_widths.json` (13 KB) holds only their widths; the script that builds it is in `measure.py`.
  - **Wrapping** in points, word by word, and after a hyphen inside a word ("fault-" / "tolerant"), the way Word does.
  - **Reading your PDF** (`pdfminer.six`): the font and size of the body text, where bullet text starts, the line spacing and the room left at the bottom of the page. The width a bullet can use comes from **where your PDF's own bullets wrap**: each wrapped line fits in it, and wouldn't have with the next word too. Then every bullet in the PDF is wrapped again with the widths, to check the measurement against the real page.
- **One switch point** (`rules.wrap_lines`): every line count in the app goes through it. When the CV's layout is known, it measures; otherwise it falls back to the old 113-character guess. So the writer's `count_lines` tool, the live check while you edit, the planner's line budget, the "short second line" rule and Finish review all became measured without changing each of them.
- **"Reading your CV"** now also measures the PDF, and says so: "measured from its PDF: Calibri 10 pt, room for 1 more line, line breaks match on 19 of 19 bullets". When it can't (Word file, unknown font, a scan), it says why and the run carries on with estimates.
- **The line budget uses the page.** Before, a plan could never make the CV longer. Now it may use the whole lines free at the bottom of the page, and no more. The planner is told "the page has room for 1 more line, no more", and the Length card says "These changes need 2 lines more than the page has room for."
- **Finish review checks the page**: "Fits on one page, with room for 1 more line", or "About 2 lines over one page: cut or shorten something before sending".
- The edit box says "2 lines" instead of "About 2 lines" when measured. The short-second-line badge says "fills 15% of the line" instead of a character count.
- The **one-page rule** shows as "checked by code" on the Rules tab (it said "checked in a later step").
- The run saves the layout with its result, so review and Finish review measure the same way as the run.

**Tried for real** (the `examples/` CV and its PDF, the sample JD, your spec's 13 facts; plain engine)

| Step | AI calls | Note |
| --- | --- | --- |
| Reading your CV | 0 | measured from its PDF: Calibri 10 pt, room for 1 more line, line breaks match on 19 of 19 bullets |
| Reading the job description | 1 | bi_analytics, 4 requirements |
| Checking eligibility | 0 | eligible |
| Matching your facts | 7 | 3 strong, 1 partial, 0 gaps · 92% |
| Planning changes | 1 | 6 changes (no second try needed: its +1 line fits the room on the page) |
| Polishing the wording | 5 | 1 draft failed a check · 1 needs your edit |
| Checking the plan | 0 | lines +1 (room for 1) · no Length card |

- **The widths are exact.** Carlito's widths match all 1,980 regular Calibri characters in your PDF.
- **The width a bullet can use** came out as 474.5 pt (even margins of about 42.6 pt). Only 5 of your bullets wrap, so the PDF's own line breaks narrow it to between 468 and 479 pt. A line within about one character of the edge could still go either way.
- **Room at the bottom**: 1.9 lines, assuming the bottom margin matches the side margins.
- **Finish review** (accepting the 4 usable changes): "Fits on one page, with room for 1 more line". It also caught something no card shows: the planner's rewrite made **"Developed" open 3 bullets**.
- Cost: reading the PDF takes about 1 s and 14 MB, and the reader loads only when a CV is measured.

**How wrong was the old guess?** Honestly, on your CV: **never**. It got 19 of 19 PDF bullets right, and 18 of 18 AI-written texts (planner drafts, every version the writer tried, your facts). That's because 113 characters was tuned on this exact CV in step 1. The measurement matters when the CV is different: **on the same 18 texts in Arial 10 pt, the 113 guess gets the line count wrong on 4 (22%)**. Arial would need about 104. The measurement adapts to each CV's font and margins by itself; the guess would need re-tuning by hand for every one.

**What I learned**
- **Measure, don't estimate, and check the measurement against the real thing.** Wrapping the PDF's own bullets again is a free test of the whole method on every run.
- **An estimate tuned on one example looks perfect on that example.** The honest test of the guess was a different font, not the CV it was tuned on.
- **Use what the real file already tells you.** The width wasn't guessed from margins alone: where the PDF's own lines break pins it down. With few wrapped lines, the range stays wide.
- **One switch point beats many fixes.** Every line count went through one function, so measuring everywhere was one change.
- **Metric-compatible fonts** let you measure a font you can't ship.
- **The final check earns its keep on real output**: "Developed" opening 3 bullets is invisible card by card.

**Changed from the plan**
- **No template, no WeasyPrint, no PDF download** (option 2). The measurement comes from your own PDF instead of a rendered template, so it's exact for the file you actually send, and needs no system libraries on Windows or Render.
- **No separate `verify_render` node.** The page is checked where it matters: the planner's line budget during the run, and Finish review after you decide.
- **Bold text** is measured as regular. The AI's text has no formatting; if you bold words in Word, the line gets a little longer.
- **Evals** still estimate: cases have no PDFs yet. The one-page pass rate across cases waits for your cases.
- Also seen, not this step's job: the planner marked all 5 changes must-fix again, and the writer couldn't fix one short second line (15% full) in 4 tries.

**Files changed**
- `src/job_hunt_agent/cv_tailor/measure.py`, `font_widths.json` (new)
- `src/job_hunt_agent/cv_tailor/rules.py`: `wrap_lines` (replaces `estimate_lines`), `last_line_fill`, `page_room`, `with_layout`, `CheckContext.layout`, the one-page rule checked by code
- `src/job_hunt_agent/cv_tailor/planner.py`: measured lines in the prompt, the page room in the budget (`lines_over`, `room_text`), the Length card; `writer.py`: `count_lines` reports how full the last line is
- `src/job_hunt_agent/cv_tailor/pipeline.py`: `read_cv` measures the PDF; the budget uses the page room; `state.py`: `layout`
- `src/job_hunt_agent/cv_tailor/review.py`: the page fit in Finish review, "measured" in the live check
- `src/job_hunt_agent/api.py`: runs get the CV's PDF (`cv_file`), the layout saved with the result, review measures with it
- `front-end/src/v2/Plan.jsx`: page fit in the final check, measured line counts in the edit box
- `tests/test_measure.py` (new, 11 tests, including a PDF built in the test); `test_pipeline.py`, `test_review.py`, `test_rules.py`, `test_writer.py`, `test_user_rules.py` updated (318 tests)
- `pyproject.toml` / `uv.lock`: `pdfminer.six`, and `fonttools` (dev only)

**Next**: Step 13, learning: rule proposals from your review decisions, and accepted bullets reused as examples.

---

## Step 13 put off (12 Dec 2026)

Step 13 learns from your review decisions. The usage report showed **3 decisions on 2 runs, all accepts** (2 header lines, 1 reorder): no edits, no rejections, no accepted bullets. And `evals/cases/` is still empty. Built now, it would show an empty "Suggested rules" box and could only be checked on made-up data. It waits until you've reviewed 5-10 real applications (with Edit/Reject and the reason chips where they fit). Step 14 only needs the fact bank, so it went first.

---

## Step 14: GitHub profile builder (12 Dec 2026)

**Status**: built and tested, tried on your real GitHub (no database). To use it: run `migrations/017_profile_run.sql`, then My CV → **Facts** → **Import from GitHub**. Optional: `GITHUB_TOKEN` in `.env` raises GitHub's limit from 60 requests an hour to 5,000.

**What we built**
- **The builder** (`cv_tailor/profile_builder.py`):
  - **Code** lists your repos (forks left out, the 6 most recently active) and, for each, fetches its README, its file list and who made its commits.
  - **One small agent per repo** decides which files are worth reading, with one tool: `read_file`. It can only read files from that repo's list, text files only, and not build output or data folders. At most 4 reads per repo, 15 per run, 4 turns. Then one structured call writes the facts.
  - **Code checks every fact**. It must cite a file the agent actually read. Its numbers must be in that file and its tools somewhere in the repo. A dependency list (`pyproject.toml`, `package.json`) can't be a fact's source. A fact you already have (same meaning, by embeddings) is skipped. Metric tags the fact's own text doesn't state are removed.
  - **Project names come from code**: a repo's facts join the project of yours they're closest to (by embeddings), so `job-hunt-agent` joins "Job Hunt AI".
  - **Questions without pausing**: where the commits show other people's work (you made under 90% of them), or the repo says "we" or names a teammate, the fact gets a question: **Mine / Teammate's / Not sure**. Teammate's deletes the fact.
  - GitHub replies are cached for a day, so a second import doesn't spend the hourly limit again. If the limit is reached, the run stops and keeps what it found.
- **Background run** (`api.py`): `POST /api/facts/import-github` starts it, `GET` polls it, `POST …/answers/{id}` answers a question. Progress, the summary and the questions are saved in `users.profile_run`. New facts go into `fact_bank` as **unconfirmed**, with source "From GitHub › repo/file" and their embedding.
- **Facts tab**: **Import from GitHub** → your username → a live log ("Read uni-copilot/pyproject.toml") → "Added 7 facts from 2 repositories, unconfirmed", plus what was left out and why → question cards.

**Tried for real** (your GitHub: 4 public repos; your spec's 13 facts as the facts you already have)

| Run | Repos | Time | GitHub requests | AI calls | Tokens | New facts | Left out |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 4 | 35 s | 23 | 18 | 70,566 | 10 | 1 already yours, 2 not backed |
| 2 (your facts out of the prompt) | 4 | 30 s | 22 | 14 | 47,936 | 12 | 2 not backed |
| 3 (fixes below) | 2 | 17 s | 13 | 7 | 25,552 | 7 | 1 not backed |
| 4 | 2 | 2 s | (limit) | 1 | 3,478 | 0 | stopped: GitHub's hourly limit, reported cleanly |

**What the real runs found**

| Found | Fix |
| --- | --- |
| Run 1: two facts claimed "SHA-256 deduplication" and "Delta Lake", which weren't in the files read. The model had **copied them from your existing facts**, listed in the prompt to avoid repeats. The source check caught both. | Your facts are no longer in the prompt. Code skips the ones you have (by meaning) instead. |
| The URECA repo's facts were filed under "Self-Learning-Framework-for-Industrial-Fault-Prediction" | Code names a repo's facts after your closest project (similarity 0.7+, set from the real scores: the right project scored 0.73-0.86) |
| "Configured environment dependency management utilizing uv and Python 3.14+…", with version numbers as metrics | A dependency list can't be a fact's source |
| job-hunt-agent gave 0 facts in run 2. Its 2 facts cited the README but took "103 tests" from the build log | Correctly dropped (exact sources). The prompt now asks for at least 3 facts when a repo shows that much: run 3 gave 5 |
| Metric tags with numbers the fact doesn't state (React "18", four counts from another sentence) | Only numbers in the fact's own text are kept, and only those are checked against the source (a stray tag had got a good fact dropped in the tests) |
| "Fetched saved search interests…": what the app does, not what you did | Prompt: say what the student did |

Run 3's facts, for you to judge: 5 for Job Hunt AI (the FastAPI service, the search agent with JSearch/TheirStack and Gemini enrichment in batches of 10, the embedding-based tailor agent, the React + Vite front end, the GitHub Actions fetch flow) and 2 for URECA (the ingestion pipeline over 167 waveform files with SQLite, the 1-D CNN in PyTorch). The React/Vite one is the weakest. No questions came up: you made 100% of the commits in all 4 repos, so the question cards haven't been seen with real data. Run 2 also proposed "Implemented 272 offline tests", which is true and from your README, but your spec says you dropped that number from your CV. It's unconfirmed, so you'd delete it. That's the kind of pattern step 13 could learn.

**Done when** asks how many facts you confirm vs delete: that's yours to fill in after your first real import.

**What I learned**
- **An exploration agent needs walls, not trust**: one read-only tool, an allowlist (only files from the repo's own list), caps per repo and per run, and a fixed number of turns.
- **Untrusted input in, checked output out.** A README could say anything; every fact still has to point at a file that was read and contain only numbers that file has.
- **Context leaks.** Showing the model your facts "so it won't repeat them" made it copy claims from them. Give the model only what it needs, and do the comparing in code.
- **Not every question needs a pause.** The plan's `ask_user` would have stopped the run for an answer that only decides one fact. Attaching the question to the fact gives the same result without the waiting, the saved state or the resume.
- **Let code decide what it can measure**: which project a fact belongs to (embeddings), whether to ask about ownership (commit counts), whether a number is real (the source text).
- **Free API limits are part of the design.** 60 requests an hour is about 2 imports. The day-long cache and the clean stop matter as much as the agent.

**Changed from the plan**
- **No `ask_user` tool**: questions come from code (commit counts, or the model marking a fact "unclear") and are attached to the facts. No pause, no LangGraph needed.
- **One agent per repo** instead of one agent choosing repos: with 4-6 repos, code lists them, and per-repo agents keep each conversation small (25-70k tokens a run).
- **A duplicate is skipped**, not attached to the existing fact as extra provenance: `fact_bank` keeps one source per fact. The run's summary shows each skipped fact and the one it matched.
- `list_files` became the file list shown up front (one request per repo instead of one per folder).
- Migration 017 (016 went to step 11).

**Files changed**
- `src/job_hunt_agent/cv_tailor/profile_builder.py` (new); `llm.py` (two model slots)
- `src/job_hunt_agent/api.py`: the GitHub import endpoints and background run
- `migrations/017_profile_run.sql` (new)
- `front-end/src/v2/GithubImport.jsx` (new), `Facts.jsx` (the button), `v2.css`
- `tests/test_profile_builder.py` (new, 13 tests: a fake GitHub and a scripted model); 331 tests
- `README.md` (`GITHUB_TOKEN`)

**Next**: Step 15, cutover + write-up. Its TL;DR comes first, because it deletes code.


---

## Step 15: Results write-up (12 Dec 2026)

**Status**: the write-up is done; the cutover waits. No code changed.

**What we did**
- **[RESULTS.md](RESULTS.md)**: what was built, why one prompt wasn't enough, the pipeline with its agents labelled, every step's result in order (including what lost), the three comparisons (agent vs. retrieval, tools vs. critic, plain vs. LangGraph), measured vs. estimated lines, cost per run, what I learned, and what isn't proven yet.
- **Main README**: the new tailoring and facts features, the pipeline and its agents in the architecture, `cv_tailor/` in the project tree, the new tables in the prerequisites, the new endpoints, the updated "Use it" steps, two new limitations, and a link to the write-up.

**Changed from the plan** (option A, your choice)
- **Classic is kept.** The plan retires it only if the eval shows the new pipeline is better, and the eval has no cases yet. RESULTS.md says so instead of claiming a win.
- **The LangGraph engine is kept**, not deleted: off by default, free when off, and it's the code behind "I've used LangGraph".
- No learning curve (step 13 was put off).

---

## The whole upgrade, in short (12 Dec 2026)

**From → to**: one button that rewrote bullets one entry at a time (23% of its rewrites broke a hard rule) → a 7-step pipeline: read and measure the CV, read the job, check eligibility, match evidence (agent), plan a short change list, fix failing drafts (agent), check the plan; then my review and a whole-CV final check. Plus facts from my CV and my GitHub (agent), each confirmed by me.

**Built**: steps 1-12 and 14 (step 13 put off), 2 new tables and 8 columns (migrations 009-017), 331 tests, about 4,000 lines in `cv_tailor/`. A run costs 14-16 AI calls and ~23,000 tokens on the free tier, in 17-20 seconds.

**The ideas that held up**
- **LLM extracts and writes; code checks and decides.** Every check moved from a prompt into code got exact.
- **Agents only where the number of steps is unknown** (3 places), and **code decides when they're done**.
- **Read real output every step.** It found more bugs than the tests did.
- **Measure, and compare honestly**, including the cases where the simple thing was enough (plain Python over LangGraph; the old line guess on my own CV).

**Still to do**: add the eval cases and run the comparison (then retire Classic, or write down why not); build step 13 once there are real reviews to learn from.

---

## Fit check fix: places written differently (12 Dec 2026)

**Why**: a real job, "Back-end Internship BKK", was **blocked** on location: "In BKK. You listed Bangkok." The check only passed when one name contained the other, so it didn't know BKK is Bangkok, or that Bangkok is in Thailand.

**What changed**
- **`cv_tailor/places.py`** (code, no AI) reads each location into a city (a table of common internship cities, with aliases like BKK, SG, KL, HCMC, NYC) and/or a country (any name or code `pycountry` knows, plus UK, Korea, UAE...). Then it compares at the right level:

| Job says | You listed | Now |
| --- | --- | --- |
| BKK | Bangkok | pass: same city |
| Thailand / TH | Bangkok | pass: the job is in Thailand, which includes Bangkok |
| Chiang Mai | Thailand | pass: you can work anywhere in Thailand |
| Singapore, or Chiang Mai | Bangkok | blocked, as before |

- Short codes count only in capitals, so the word "in" is never read as India. A place in no table still matches by its words.
- The card shows readable names: "In Bangkok, Thailand (BKK)."
- **Work authorisation** uses the same matching: "Right to work in TH" matches Thailand.
- **The JD reader** now writes places out in full ("BKK" becomes "Bangkok, Thailand"). Its version went to 3, so saved readings are read again once. The code fix works on old readings too.

**Tried for real**: the JD reader read "Back-end Internship BKK" as "Bangkok, Thailand", and the fit check passed (overall: eligible). An old saved reading of "BKK" also passes.

**What I learned**: the same lesson as the course-length fix: the prompt makes the mistake rare, and a code check behind it makes it harmless. Normalising messy names into structure (city, country) is what lets code compare them.
