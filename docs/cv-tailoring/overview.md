# CV Tailoring Upgrade

The plan for turning the current "Suggested bullets" feature into a multi-step tailoring pipeline. For each tracked job it produces a reviewed, honest, one-page CV, and it gets better for the user over time.

- Design brief: [design-brief.md](design-brief.md) (gitignored: private)
- Behaviour spec: [cv-revision-behavior.md](cv-revision-behavior.md) (gitignored: private)
- What has been built so far: [BUILD_LOG.md](BUILD_LOG.md)
- The results, written up: [RESULTS.md](RESULTS.md)
- One plan file per step: [steps/](steps/)

## How we work through this

Each step is small enough to build, test and understand in one sitting.

1. Read the step's plan file. Change it if something looks wrong.
2. Build only that step. Old features keep working.
3. Run the tests (and the eval once it exists).
4. Write the step's entry in [BUILD_LOG.md](BUILD_LOG.md): what was built, what you learned, what surprised you, and the numbers.
5. Mark the step done in the table below, then move to the next step.

No step starts before the previous one is in the build log.

## Decisions (11 Dec 2026)

| Question | Decision | Why |
| --- | --- | --- |
| MVP output | **Change list first**: each change has exact replacement text, a reason and a must-fix/optional tag. PDF render comes later as a verifier. | Keeps the early steps small. A change list is also what you'd act on when editing your own Word/LaTeX CV. |
| Who it's for | **Just me, multi-user ready**: every table and query carries `user_id`; default rules are seeded, not hard-coded. Generic onboarding comes last. | Auth doesn't exist yet (`get_current_user_id()` returns 1), so a full onboarding flow would be untested. |
| Model | **Gemini, configurable per node**: one LLM wrapper takes a node name and reads that node's model from config. | Free tier. The eval harness can later show whether a stronger writer model is worth paying for. |
| Orchestration | **Plain Python state machine first, LangGraph in step 11** | You see what an orchestrator does (state, node order, branching, traces) before a framework hides it. The port also gives you a before/after to talk about in interviews. |

## Where the brief and the code disagree

Checked against the code on 11 Dec 2026.

| Brief says | Code actually does | Effect on the plan |
| --- | --- | --- |
| Database: "Supabase or Neon, check" | **Supabase.** The API uses `supabase-py`. `tailor_agent.py` and the fetch use `psycopg2` against the Supabase pooler `DATABASE_URL`. The "Neon" comments (`tailor_agent.py:36`, `extract_agent.py:185`) are out of date. | New code uses `supabase-py` like `api.py`. Migrations go in `migrations/` and are run in the Supabase SQL editor. |
| "Per-bullet embedding calls with no caching" | Bullets are embedded **in batches of 100** and **cached in memory** (`tailor_agent.py:136-152`). The cache is lost on every restart or deploy, and the JD is embedded on every run. | A persistent embedding cache is still worth it, but only once fact search needs it (step 7). |
| "Python version mismatch (3.14 vs 3.12)" | **Fixed.** Both workflows read `.python-version` (3.14), and the Dockerfile uses `python:3.14-slim`. | Nothing to do. |
| "No tests" | **9 test files** in `tests/`, run on every push by `.github/workflows/tests.yml`. `test_tailor_agent.py` covers batching, caching and pairing. | New modules get tests in the same style (fakes for Gemini, no network). |
| Tailoring is a quick call | `POST /api/tracker/{id}/generate-bullets` runs **synchronously inside the request** (`api.py:795`). | A pipeline with agent loops takes longer. Step 6 runs it in the background and the UI polls for progress. `BackgroundTasks` is already used for interest backfills (`api.py:1485`). |
| One-page and header-line rules | The extracted CV has **only `sections`**: no name, contact, header line or layout (`extract_agent.py:51-67`). | Line counts can't come from the JSON. Step 1 estimates them; step 12 measures them from a rendered template. The header line is added to the CV structure in step 8. |
| (Not mentioned) | The agents were loose `.py` files in the repo root. The Dockerfile copied only those and `src/`. | **Fixed in the repo tidy-up**: all agents now live in `src/job_hunt_agent/`. New code goes in **`src/job_hunt_agent/cv_tailor/`**. File paths with line numbers in this table refer to that folder. |
| (Not mentioned) | Guest mode blocks writes in middleware, but reads are filtered per endpoint (`reshape_tracker_row(locked=True)`). | Every new GET (facts, rules, runs) must hide its content from guests on the server. |
| (Not mentioned) | `users`, `jobs` and `user_job_tracking` were created before `migrations/` existed. | New migrations reference them by foreign key, as `007_status_history.sql` does. |
| Companion `CV_REVISION_BEHAVIOR.md` | Added on 11 Dec 2026 as [cv-revision-behavior.md](cv-revision-behavior.md). | Steps 1 and 4 build the default rule pack from it. |

Two smaller issues found here (the README left out `theirstack_agent.py`, and docstrings called the extract agent `cv_extract_agent.py`) were fixed in the repo tidy-up.

## Architecture (end state)

```mermaid
flowchart TD
    subgraph Setup["Once per user (My CV page)"]
        UP[Upload CV] --> SEED[Seed facts from CV]
        GH["GitHub import<br/>(agent, step 14)"] --> FB
        SEED --> FB[("Fact bank<br/>user confirms each fact")]
        DEF[Default rule pack] --> RULES[(Rules: hard / soft)]
        ABOUT[Eligibility profile]
    end

    subgraph Run["Per job (drawer → Tailor CV)"]
        JD["JD parser + company type<br/>(1 structured call, cached)"] --> GATE{"Eligibility gate<br/>(code)"}
        GATE -- blocker --> ASK[Show blockers:<br/>tailor anyway?]
        GATE -- ok --> EM["Evidence mapper<br/>(agent: search_facts, get_fact)"]
        ASK -- yes --> EM
        EM --> PL["Planner<br/>(1 structured call)"]
        PL --> WR["Writer<br/>(agent: check_rules, count_lines,<br/>lookup_fact, verify_numbers)"]
        WR --> VF["Verifier<br/>(code: rules, facts, one page)"]
        VF --> HR[Human review:<br/>accept / edit / reject]
    end

    FB --> EM
    ABOUT --> GATE
    RULES --> PL & WR & VF
    HR --> EV[(Feedback events)] --> PROP["Rule proposals<br/>(user approves)"] --> RULES
    EV --> FS[Few-shot: past accepted bullets] --> WR
```

**Which nodes are agents?** Only the evidence mapper, the writer and the GitHub profile builder, because they need an unknown number of lookups or fix attempts. Everything else runs in a fixed order. Pass/fail decisions (eligibility, rule checks, fact checks, one page, rule promotion, final acceptance) are always code or the user, never the LLM.

### Code layout

```
src/job_hunt_agent/cv_tailor/
├── rules.py          # step 1  deterministic rule checks
├── llm.py            # step 3  one wrapper: model per node, retries, token counts (step 6: budget, trace)
├── facts.py          # step 3  fact bank seed + queries
├── jd_parser.py      # step 5  JD → JDProfile (structured output)
├── eligibility.py    # step 5  code-only gate
├── state.py          # step 6  Pydantic TailorState
├── pipeline.py       # step 6  plain-Python runner
├── graph.py          # step 11 the same pipeline as a LangGraph graph, pause for review, saver
├── evidence.py       # step 7  evidence mapper agent
├── planner.py        # step 8  change plan
├── writer.py         # step 10 writer agent
├── measure.py        # step 12 lines and page room measured from the CV's own PDF (font_widths.json)
├── learning.py       # step 13 feedback → rule proposals, few-shot retrieval
└── profile_builder.py# step 14 GitHub agent: reads your repos, proposes facts (unconfirmed)
evals/
├── cases/            # your real JD + final CV pairs (gitignored: private)
├── run.py            # step 2
└── results/          # one JSON + markdown summary per run
```

## How the user uses it (end state)

### Once: set up (My CV page)

The My CV page gets sub-tabs: **CV · Facts · Rules · About me**.

1. **CV**: upload the PDF (as today). After it's read, a banner says *"14 facts found in your CV. Review them so tailoring can use them."*
2. **Facts**: facts are grouped by project or role. Each shows its source ("CV: Experience → Acme → bullet 2" or "GitHub: repo/README.md") and has **Confirm**, **Edit** and **Delete**. Unconfirmed facts are greyed out and the pipeline never uses them. **+ Add fact** lets you add one by hand. **Import from GitHub** (step 14) runs an agent that reads your repos and asks questions inline, such as *"In `job-hunt-agent`, did you write the TheirStack integration yourself?"* with the answers *Mine / Teammate's / Skip*.
3. **Rules**: hard and soft rules from the default pack. Each can be turned on or off, and soft rules can be edited. **Suggested rules** waiting for approval appear at the top (step 13).
4. **About me**: year of study, graduation date, available from/to, locations and work authorisation. The eligibility gate checks jobs against these.

### Per job (Dashboard → open a job → "Tailor CV" tab in the drawer)

1. **Fit check card** (shown before anything runs, from the cached JD parse): *Eligible*, *Check this* or *Blocked*, with reasons (e.g. "Requires final-year students; you're in year 3, graduating 2028"). If blocked, there's advice and a **Tailor anyway** button.
2. **Tailor my CV** starts a run. A progress stepper shows each node as it finishes: Reading job → Eligibility → Matching your facts → Planning changes → Writing → Checking. You can close the drawer and the run keeps going.
3. **Result**:
   - **Verdict banner**: *Ready to send* plus 0–3 optional tweaks, or *N must-fix changes*.
   - **Requirements match**: each JD requirement is ✓ strong (the fact is shown), ~ partial, or ✗ gap. A gap gets a note for the cover letter ("No LangGraph yet; closest is your plain-Python agent loop in job-hunt-agent").
   - **Change cards**: before/after text, a one-line reason tied to the JD, a must-fix/optional tag, chips for the facts it uses, and rule badges. You can **Accept**, **Edit** (inline, with a live rule check and line count) or **Reject** each one, with optional reason chips: *too long · not my wording · not true · not relevant*.
   - **Keep as is**: what the pipeline chose not to touch, so nothing is silently dropped.
4. **Final CV**: the accepted changes applied to your CV and shown as one page (step 12). **Download PDF** saves it, and **Save as the CV I sent** puts it in that job's existing *My Uploads* CV slot.
5. **How this was made** (collapsed): each node with its time, tokens and the tool calls the agents made. This is useful for debugging and for demos.

The old **Generate** button stays under a "Classic" toggle until step 15 retires it.

### Over time

After a few reviews, the Rules tab shows proposals like *"You removed 'leveraged' in 3 of the last 4 jobs. Add a hard rule: never use 'leveraged'?"* with **Approve** and **Dismiss**. Accepted bullets are reused as examples for similar requirements in later runs.

### Guests

Guests see that the feature exists, but facts, rules, runs and change lists are withheld by the server, the same way tailored bullets are today.

## Data model (new tables)

Migration numbers are set when each step is built. The rule: a **table** for lists of items that other data points at or that keep growing; a **column** for data that's small and saved as one piece. That keeps the whole upgrade to **2 new tables** (plus 8 columns).

| Where | Type | Step | Holds |
| --- | --- | --- | --- |
| `fact_bank` | table | 3 | one atomic, user-confirmable fact: text, project/role, tools, metrics, source, confirmed |
| `users.rules` | column (JSON list) | 4 | the user's rules: hard/soft, scope, text, `check_fn`, params, source default/user/learned, active. From step 13 also proposed rules waiting for approval. |
| `users.eligibility_profile` | column | 5 | year, graduation, availability, locations, work authorisation |
| `user_job_tracking.jd_profile` | column | 5 | the parsed JD for this job, with the hash of the description it came from |
| `user_job_tracking.upload_cv_structure` | column | 8b | what was read from the CV uploaded for a job, so it's read once, whichever job reuses it |
| `user_job_tracking.tailor_run` | column | 6 | the latest tailoring run for this job: status, current node, state, trace, tokens, timings |
| `user_job_tracking.tailor_checkpoint` | column | 11 | LangGraph engine only: the run paused for review (its latest checkpoint), until Finish review |
| `fact_bank.embedding` | column | 7 | the fact's embedding, for fact search |
| `cv_feedback_events` | table | 9 | each accept / edit / reject: generated text, final text, reason tag, change (from step 13 also its embedding) |
| `users.profile_run` | column | 14 | the GitHub agent's progress, its questions and your answers |

## Steps

| # | Step | New concept | Status |
| --- | --- | --- | --- |
| 1 | [Rule checker](steps/01-rule-checker.md) | Deterministic guardrails: code decides | Done |
| 2 | [Eval harness + baseline](steps/02-eval-harness.md) | Evals before features, baselines, record/replay | Built: needs your cases |
| 3 | [Fact bank](steps/03-fact-bank.md) | Grounding, provenance, structured output | Built: run migration 009 |
| 4 | [Rules per user](steps/04-rules-per-user.md) | Rules as data: prompt text vs check function | Built: run migration 010 |
| 5 | [JD parser + eligibility gate](steps/05-jd-parser-eligibility.md) | LLM extracts, code decides; content-hash caching | Built: run migration 011 |
| 6 | [Pipeline skeleton + runs](steps/06-pipeline-skeleton.md) | Orchestration, state, tracing, background runs | Built: run migration 012 |
| 7 | [Evidence mapper agent](steps/07-evidence-mapper.md) | Tool calling, the agent loop, step caps | Built: run migration 013 |
| 8 | [Planner + change list](steps/08-planner.md) | Planning with a budget, code-validated output | Built |
| 8b | Start from any job's CV (see the [build log](BUILD_LOG.md#step-8b-start-from-any-jobs-cv-11-dec-2026)) | Choosing the input, reading a file once | Built: run migration 014 |
| 9 | [Human review + feedback capture](steps/09-human-review.md) | Human in the loop, capturing signal | Built: run migration 015 |
| 10 | [Writer with tools](steps/10-writer-agent.md) | Self-correction with tools vs an LLM critic | Built |
| 11 | [Port to LangGraph](steps/11-langgraph-port.md) | What a framework buys you: graph, interrupts, checkpoints | Built: plain stays the default (migration 016 only for LangGraph) |
| 12 | [Render + one-page verifier](steps/12-render-verifier.md) | Measuring instead of estimating | Built (option 2: check only, no PDF download) |
| 13 | [Learning: rule proposals + few-shot](steps/13-learning.md) | Memory instead of fine-tuning | Not started: put off until there are real review decisions to learn from |
| 14 | [GitHub profile builder agent](steps/14-profile-builder.md) | Exploration agent, untrusted input, questions without pausing | Built: run migration 017 |
| 15 | [Cutover + results write-up](steps/15-cutover-writeup.md) | Honest reporting | Write-up done ([RESULTS.md](RESULTS.md)); cutover waits for eval cases |

This order differs from the brief's in one way: **review (step 9) comes before the writer agent and the PDF**, because a change list you can accept or reject is the MVP. Feedback captured from step 9 onwards also builds up data for step 13.

## Guardrails that apply to every step

- **Per-run budget** (from step 6): at most 25 LLM calls and a token cap, both set in config. When either is reached the run stops cleanly and shows what it has so far.
- **Agent caps**: a maximum number of tool-call rounds per agent (evidence 8, writer 4 per change), and an allowlist of tools.
- **Schema-validated outputs**: every LLM output is parsed into a Pydantic model. Invalid output is retried once, then the node fails with a clear message.
- **Rate limits**: one wrapper (`llm.py`) retries 429s with backoff. Code is used wherever it can replace an LLM call, results are cached by content hash, and calls are batched.
- **Honesty**: a claim, tool or metric that is not in a confirmed fact cannot reach the user as anything but "confirm first".
- **The old flow keeps working** until step 15.

## Inputs needed

| Needed by | What | Where it goes |
| --- | --- | --- |
| Step 1 (soft) / Step 4 | ~~`CV_REVISION_BEHAVIOR.md`~~ done | [cv-revision-behavior.md](cv-revision-behavior.md) |
| Step 2 | Your ~15 real tailored CVs (PDF) plus each JD (text) and the master CV you started from | `evals/cases/<company-role>/` (gitignored) |
| Step 5 | Your eligibility details (year, graduation, availability, locations) | the About me tab, once it exists |
| Step 14 | Optional: a GitHub token (raises the API limit from 60 to 5,000 requests/hour) | `.env` as `GITHUB_TOKEN` |
