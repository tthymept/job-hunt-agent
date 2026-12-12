# Job Hunt Pipeline

An agent-based assistant for internship hunting. It searches job boards on a schedule, enriches postings with an LLM, tracks your applications in a dashboard, and tailors your CV to each job with a multi-step pipeline: a fit check, evidence from your confirmed facts, a short change list you review, and a one-page check.

Built with React, FastAPI, Supabase and Gemini as a learning and portfolio project.

**Live demo:** https://job-hunt-agent-s52i.onrender.com/

Click **View as guest** to look around without the access key. Guest mode is read-only: it shows the first 4 tracked jobs and hides the CV, uploaded files and tailored bullets. The demo runs on Render's free plan, so if it has been idle the first load can take up to a minute.

## Features

- **Automatic job search:** saved search interests (role + country/city) are fetched every two days: from JSearch, and for Thailand (which JSearch doesn't cover) from TheirStack, which brings in LinkedIn, JobsDB and company career sites. Duplicates and non-internships are dropped before any Gemini call.
- **LLM enrichment:** Gemini extracts duration, skills and application deadline from each posting.
- **Application tracker:** status with a submitted date, deadlines, apply links, stage tiles, an upcoming-deadlines list and a deadline calendar. Columns can be shown or hidden, sorted from their headers like a spreadsheet, and rows put in your own order with the up and down arrows.
- **Application progress:** every stage a job reaches is kept with its date (editable), so you can see how long each reply took. OA stages hold a due date and interviews a date and time, each with a done tick and a note. The table shows a short line under each status (e.g. "Waiting 12d", "Due Fri 21 Nov"), and each job has its own notes and contact.
- **Tabs:** split the dashboard into tabs (e.g. "Internships 2027", "Internships 2028"), move jobs between them, pick a default tab, and turn off adding to a tab you're done with.
- **Files per job:** attach the CV and cover letter you sent for each job (PDF or Word, up to 10 MB).
- **Add any job:** paste a posting URL (structured data → LLM → manual form fallback) or enter it by hand.
- **CV tailoring:** for each job, a pipeline runs in the background and you watch each step finish:
  - a **fit check** against your year, graduation, availability and location (code decides, with the job's own words quoted)
  - a **requirements match**: which of your confirmed facts proves each requirement, with honest gaps and cover-letter hints
  - a short **change list** with exact replacement text, a reason and a priority; drafts that break a rule are fixed by a writer agent with exact tools
  - **review**: accept, edit (with a live check) or reject each change, then **Finish review** checks the whole CV, including whether it still fits on one page, measured from your CV's own PDF
  - start from your master CV or the CV you sent for another job. The results write-up: [docs/cv-tailoring/RESULTS.md](docs/cv-tailoring/RESULTS.md)
- **Facts and rules:** facts read from your CV or your GitHub repos (each traced to its source, used only once you confirm it), your CV rules as editable settings, and your eligibility details.
- **Guest mode:** visitors without the access key can browse read-only; anything that changes data asks for the key.
- **Works on phone and tablet:** responsive layout for iPhone and iPad, installable to the Home Screen.

## Tech stack

| Layer | Tools |
| --- | --- |
| Frontend | React 18, Vite, plain CSS, pdf.js |
| Backend | FastAPI, Uvicorn, Pydantic |
| Data | Supabase (Postgres + Storage) |
| AI | Gemini (`gemini-3.5-flash-lite`, `gemini-embedding-001`); LangGraph as an optional engine for the tailoring pipeline |
| CV measuring | pdfminer.six, letter widths from metric-compatible free fonts (Carlito, Arimo, Tinos, Caladea) |
| Job data | JSearch API via RapidAPI; TheirStack API for Thailand |
| Infra | Docker, Render, GitHub Actions, `uv` |

## Architecture

```mermaid
flowchart LR
    GA["GitHub Actions<br/>(every 2 days)"] --> FETCH[run_daily_fetch]
    FETCH --> SA[Search agent] --> JS[JSearch API]
    SA --> TS[TheirStack API]
    SA --> GM[Gemini]

    FE[React app] <--> API[FastAPI]
    API --> EA[CV extract agent] --> GM
    API --> TP["Tailoring pipeline<br/>(cv_tailor/, below)"] --> GM
    API --> PB[GitHub profile builder] --> GH[GitHub API]
    PB --> GM

    SA --> DB[(Supabase<br/>Postgres + Storage)]
    API <--> DB
```

- **Background flow:** a scheduled job searches for every active interest, stores new postings, enriches them, and removes stale ones.
- **Interactive flow:** the React app talks to FastAPI, which reads and writes Supabase and calls the agents when needed.

### The agents

| Agent | File | What it does |
| --- | --- | --- |
| Search | `search_agent.py`, `theirstack_agent.py` | Queries JSearch (and TheirStack for Thailand), de-duplicates by apply link, enriches postings with Gemini in batches of 10 with retries |
| Jobs manager | `jobs_manager.py` | Manages search interests, runs the daily fetch, cleans up expired jobs, logs every run |
| CV extract | `extract_agent.py` | Turns the uploaded PDF into structured JSON (sections → entries → bullets), copying text verbatim |
| Evidence mapper | `cv_tailor/evidence.py` | Finds the confirmed fact that proves each job requirement, with `search_facts` and `get_fact` |
| Writer | `cv_tailor/writer.py` | Rewrites a draft that fails a check until it passes, with `check_rules`, `count_lines`, `verify_numbers` and `lookup_fact` |
| GitHub profile builder | `cv_tailor/profile_builder.py` | One read-only agent per repo reads a few files and proposes facts; code checks each against the file it cites |

### The tailoring pipeline

Each run happens in the background, one step after another; the drawer shows each step as it finishes.

```mermaid
flowchart LR
    CV["Read the CV<br/>(code: measure its PDF)"] --> JD["Read the job<br/>(1 AI call, cached)"]
    JD --> FIT{"Check eligibility<br/>(code)"}
    FIT -- blocked --> STOP[Stop, or Tailor anyway]
    FIT -- ok --> EV["Match evidence<br/>(agent)"]
    EV --> PL["Plan changes<br/>(1 AI call)"]
    PL --> WR["Polish the wording<br/>(agent, failing drafts only)"]
    WR --> VF["Check the plan<br/>(code)"]
    VF --> HR["You review,<br/>then Finish review (code)"]
```

- **Agents** (a model calling tools in a loop) only where the number of steps isn't known in advance: the evidence mapper, the writer and the GitHub profile builder.
- **One AI call each, no loop:** reading the job description (`cv_tailor/jd_parser.py`), planning the changes (`cv_tailor/planner.py`) and reading facts from your CV (`cv_tailor/facts.py`).
- **Code only:** the eligibility check, every rule and claim check, the one-page check (`cv_tailor/measure.py`) and the final verdict. The AI extracts and writes; code checks and decides.
- **Two engines, same result:** plain Python (`cv_tailor/pipeline.py`, the default) or LangGraph (`cv_tailor/graph.py`, which pauses at your review and resumes on Finish review). Choose with `PIPELINE_ENGINE` in `.env`.

The design, the step-by-step build and the results are in [docs/cv-tailoring/](docs/cv-tailoring/overview.md) and [RESULTS.md](docs/cv-tailoring/RESULTS.md).

## Project structure

```
job-hunt-agent/
├── src/job_hunt_agent/         # the Python package
│   ├── api.py                  #   FastAPI app (all endpoints)
│   ├── search_agent.py         #   JSearch job search + LLM enrichment
│   ├── theirstack_agent.py     #   TheirStack search for Thailand
│   ├── jobs_manager.py         #   interests, daily fetch, cleanup
│   ├── extract_agent.py        #   CV PDF → structured JSON
│   ├── tailor_agent.py         #   CV tailoring (Classic)
│   ├── cv_tailor/              #   the tailoring pipeline: rules, facts, JD parser, eligibility,
│   │                           #   evidence and writer agents, planner, review, measuring, GitHub import
│   └── run_daily_fetch.py      #   entry point for the scheduled fetch
├── front-end/src/v2/           # React + Vite app (pages and styles)
├── tests/                      # pytest unit tests
├── evals/                      # eval harness: scores CV tailoring against your real CVs
├── migrations/                 # SQL for Supabase, run in order
├── docs/                       # design notes and plans (e.g. docs/cv-tailoring/)
├── examples/                   # sample CV and job description for running agents locally
├── Dockerfile                  # production image (frontend build + API)
└── render.yaml                 # Render deployment config
```

To run an agent on its own with the sample files, from the repo root: `uv run python -m job_hunt_agent.tailor_agent`.

## Getting started

### Prerequisites

- Python 3.14 with [`uv`](https://docs.astral.sh/uv/), and Node.js
- A Supabase project with the tables `users`, `jobs`, `user_job_tracking`, `job_interests`, `fetch_logs`, and a Storage bucket named `resumes`
- The SQL files in `migrations/` run once each, in order, in the Supabase SQL editor (they add `tracker_tabs`, `status_events`, the tailoring tables `fact_bank` and `cv_feedback_events`, and JSON columns for rules, eligibility, runs and imports)
- A RapidAPI key subscribed to JSearch, a Gemini API key, and a free TheirStack API key (for Thailand interests)

### 1. Configure

Create `.env` in the repo root:

```
SUPABASE_URL=https://xxxx.supabase.co
SUPABASE_SERVICE_KEY=...        # service_role key, backend only
DATABASE_URL=postgresql://...   # use the Supabase pooler URL
RAPIDAPI_KEY=...
THEIRSTACK_API_KEY=...      # Thailand interests; stays within a 180-credit-a-month budget
GEMINI_API_KEY=...
APP_ACCESS_KEY=                 # optional locally; required when deployed
PIPELINE_ENGINE=plain           # optional: "langgraph" runs CV tailoring on LangGraph (needs migration 016)
GITHUB_TOKEN=                   # optional: Import from GitHub gets 5,000 requests an hour instead of 60
```

### 2. Run

```bash
# backend (from the repo root)
uv sync
uv run uvicorn job_hunt_agent.api:app --reload --port 8000

# frontend (second terminal)
cd front-end
npm install
npm run dev
```

Open http://localhost:5173. Vite proxies `/api` to the backend.

To use it from a phone or tablet on the same Wi-Fi, open the `Network:` address Vite prints.

### 3. Use it

1. **My CV:** upload your CV as a PDF.
2. **Explore Jobs → Search interests:** add a role and country. The first search runs in the background.
3. Add jobs to your tracker from Explore, or paste a job link on the Dashboard. With more than one tab, you're asked which tab the job goes into.
4. **My CV → Facts:** click **Find facts in my CV** (and optionally **Import from GitHub**), then confirm the facts that are true. Fill in **About me** for the fit check.
5. Open a tracked job → **CV** tab → **Tailor my CV**. Review each change, then **Finish review** and copy the final CV.
6. Attach the CV and cover letter you sent in the **My Uploads** column.

## Deployment

The app deploys to [Render](https://render.com) as a single Docker service. The image builds the React app, and FastAPI serves both the page and `/api`.

1. Push the repo to GitHub.
2. In Render: **New → Blueprint**, then select the repo (it reads `render.yaml`).
3. Enter the secrets from your `.env`, plus a long random `APP_ACCESS_KEY`.
4. Open the `onrender.com` URL and enter the access key once per device.

Every push to `main` redeploys. On the free plan the service sleeps after 15 minutes without traffic, so the first request after a break takes 30–60 seconds.

**Keeping it awake:** a free [UptimeRobot](https://uptimerobot.com) HTTP monitor on `https://<your-app>.onrender.com/api/health` every 5 minutes keeps the service from sleeping. The health check needs no access key. An always-on service uses about 744 of Render's 750 free hours a month, so this only works for one free service per workspace.

**Access key:** the app is single-user. When `APP_ACCESS_KEY` is set, every API request must send it in the `X-Access-Key` header. The frontend asks for it once and remembers it in that browser; log out from the profile in the sidebar.

**Guest mode:** without the key, a visitor can choose **View as guest**. Those requests send `X-Guest` instead: reads are allowed, and anything that changes data gets a 403. The server limits what guests see: only the first 4 tracked jobs, no CV, no uploaded files, no tailored bullets and no email.

**Scheduled fetch:** `.github/workflows/daily_fetch.yml` runs `python -m job_hunt_agent.run_daily_fetch` every two days. It needs the repository secrets `DATABASE_URL`, `RAPIDAPI_KEY`, `GEMINI_API_KEY` and `THEIRSTACK_API_KEY`.

## Testing

```bash
uv run pytest -q
```

Tests use dummy keys and never call external services. They also run on every push via GitHub Actions.

**Evals:** `evals/` scores CV tailoring pipelines against real applications (a JD, the CV you started from, and the CV you sent). The cases are private and gitignored; see `evals/cases.py` for the layout. Gemini answers are cached, so re-scoring costs nothing.

```bash
uv run python -m evals.prepare   # read each case's PDFs into JSON, once
uv run python -m evals.run       # run every pipeline, write evals/results/summary.md
```

## API overview

| Area | Endpoints |
| --- | --- |
| Jobs | `GET /api/explore-jobs`, `GET /api/explore-locations`, `POST /api/jobs/manual`, `POST /api/jobs/from-url` |
| Tracker | `GET/POST /api/tracker`, `PATCH /api/tracker/{id}/status`, `PATCH /api/tracker/{id}/edit`, `PATCH /api/tracker/{id}/tab`, `PATCH /api/tracker/{id}/history/{stage_id}`, `PATCH /api/tracker/{id}/notes`, `POST/DELETE /api/tracker/{id}/upload?kind=cv\|cover_letter`, `POST /api/tracker/{id}/generate-bullets` |
| Tabs | `GET/POST /api/tabs`, `PATCH/DELETE /api/tabs/{id}`, `PUT /api/tabs/{id}/order` |
| CV | `GET/POST /api/cv`, `GET /api/cv/file` |
| Facts | `GET/POST /api/facts`, `POST /api/facts/seed`, `POST /api/facts/confirm`, `PATCH/DELETE /api/facts/{id}`, `POST/GET /api/facts/import-github`, `POST /api/facts/import-github/answers/{id}` |
| CV rules | `GET/POST /api/rules`, `PATCH/DELETE /api/rules/{id}`, `POST /api/rules/check` |
| Fit check | `GET /api/tracker/{id}/fit`, `GET/PUT /api/me/eligibility` |
| Tailoring runs | `POST/GET /api/tracker/{id}/tailor-run`, `PUT /api/tracker/{id}/tailor-run/changes/{change_id}`, `POST …/changes/{change_id}/check`, `POST /api/tracker/{id}/tailor-run/finish` |
| Interests | `GET/POST /api/interests`, `PATCH/DELETE /api/interests/{id}` |
| Other | `GET /api/health`, `GET /api/me` |

FastAPI also serves interactive docs at `/docs` when running locally.

## Limitations

- Single user with a shared access key; there are no user accounts yet.
- Application deadlines are stored as free text, so only ISO dates show on the calendar.
- No deadline notifications yet.
- CV tailoring hasn't been measured on real applications yet: the eval cases aren't in. See [RESULTS.md](docs/cv-tailoring/RESULTS.md#whats-missing).
- The tailored CV is a change list and a final CV to copy into your own file; the app doesn't produce the PDF you send.

## Roadmap

- Email alerts 1 week and 1 day before deadlines
- Store deadlines as real dates
- Rank Explore results by match with your CV
- Export the tailored CV as a document
- User accounts with Supabase Auth
