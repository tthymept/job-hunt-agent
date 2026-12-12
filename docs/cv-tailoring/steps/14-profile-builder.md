# Step 14: GitHub profile builder agent

**Phase:** Rendering and learning · **Depends on:** step 3 (step 13 was put off) · **Status:** Built (12 Dec 2026). Questions are attached to facts instead of pausing the agent, and the migration is 017. See the [build log](../BUILD_LOG.md#step-14-github-profile-builder-12-dec-2026).

## Goal

An agent that explores your GitHub repos and proposes **candidate facts with provenance**. It asks you questions when ownership is unclear, and adds facts to the fact bank as *unconfirmed*. You confirm them on the Facts tab as usual.

## What you'll learn

- **Open-ended exploration agents.** Unlike the evidence mapper, the agent decides *what to read* (which repos, which files) with no fixed list. That makes caps and allowlists essential.
- **An `ask_user` tool**: the agent pauses and waits for a human answer. With LangGraph this is another interrupt, and you'll see the same pattern as step 11's review pause.
- **Prompt-injection hygiene.** READMEs and code are untrusted text. The agent's tools are read-only, its output is schema-checked, and nothing it writes is confirmed without you.

## Design

**Tools**

| Tool | Limit |
| --- | --- |
| `list_repos()` | your own public repos (and private ones only if a token is given), sorted by recent activity, max 30 |
| `read_readme(repo)` | first 20 KB |
| `list_files(repo, path)` | one directory |
| `read_file(repo, path)` | text files only, first 20 KB, at most 15 file reads per run |
| `get_contributors(repo)` | commit share per author, so "did you build this?" can be answered from data before asking |
| `ask_user(question, options)` | pauses the run; at most 5 questions per run |

**Output**: `CandidateFact` (step 3) with `source_type='github'` and `source_ref='github:<repo>/<path>'`, confirmed = false. A fact that duplicates an existing one (embedding similarity > 0.9) is attached as extra provenance instead of being added again.

**Budget**: 30 rounds max; GitHub responses cached for a day; `GITHUB_TOKEN` optional (without it, GitHub allows 60 requests an hour).

## Changes

| Where | Change |
| --- | --- |
| `migrations/016_profile_run.sql` | `users.profile_run` (JSONB): the agent's progress, its questions and your answers |
| `cv_tailor/profile_builder.py` | agent + GitHub client |
| `api.py` | `POST /api/facts/import-github` (`{username}`, starts a run), `GET /api/facts/import-github` (progress and open questions), `POST /api/facts/import-github/answers/{question_id}` |
| `CVPage.jsx` (Facts tab) | **Import from GitHub** → a username field → a live log ("Reading job-hunt-agent/README.md…") → question cards with option buttons → new facts appear grouped by repo with a *from GitHub* tag |

## Tests

`tests/test_profile_builder.py`: a fake GitHub client and a scripted model; the file-read cap; an ask_user pause and resume; duplicate facts merged into provenance; nothing created as confirmed.

## Done when

- Running it on your GitHub gives facts you'd actually put on a CV, and the build log notes how many were confirmed vs. deleted.

## Not in this step

Reading LinkedIn, or past CVs beyond the master CV (could be added later through the same "candidate fact" path).
