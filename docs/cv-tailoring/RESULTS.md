# CV tailoring: results

What was built, what was tried, what won, what it costs, and what isn't proven yet. Every number here comes from a real run recorded in the [build log](BUILD_LOG.md), on Gemini's free tier (`gemini-3.5-flash-lite`). The step plans are in [steps/](steps/).

## Summary

- **The problem:** tailor a one-page CV to each internship honestly, the way I do it by hand: check fit first, map the job's requirements to real evidence, propose a short change list with exact text, keep it on one page, never claim what I can't defend.
- **What exists now:** a 7-step pipeline with two small agents, run in the background and reviewed by me change by change, plus an agent that reads my GitHub for new facts. The AI extracts and writes; code checks and decides.
- **What the numbers show:** code checks catch what prompts don't (numbers moved between pieces of work, bullets under the wrong project, dashes a model calls fine). Agents with exact tools beat an AI critic (6/6 drafts fixed vs 0/6). A framework (LangGraph) gave identical results to 40 lines of plain Python, at a real cost.
- **What isn't proven:** the head-to-head against the old tailor agent and a single prompt on my ~15 real applications. The eval harness is built, but the cases aren't in yet, so this write-up has no "the new pipeline is X% better" number. See [What's missing](#whats-missing).

## Why not one prompt

The old feature rewrote CV bullets one entry at a time. Checked by the step 1 rule checker on the two jobs it had saved:

| Old tailor agent | Result |
| --- | --- |
| Rewrites checked | 52 |
| Break at least one hard rule (dashes, 3-line bullets, short second lines...) | **12 (23%)** |
| Have any issue (hard or style, e.g. "leveraged", "robust", no number) | 22 (42%) |

A single prompt with the whole CV, the job and the rules (the eval harness's `single_prompt` baseline) was cheaper but **silently dropped real results** from the bullets it rewrote: "and runtime by 37%" disappeared (29% of its rewrites in a smoke test, which isn't a real result: one made-up case).

The deeper problem: a prompt can be *told* "don't invent numbers" and "one page", but nothing *checks* it. Most of my rules are checkable by code, and the rest need data (confirmed facts) and a human.

## The pipeline

```mermaid
flowchart TD
    CV["Reading your CV<br/>(code: measure the PDF)"] --> JD["Reading the job description<br/>(1 AI call, cached by content)"]
    JD --> FIT{"Checking eligibility<br/>(code)"}
    FIT -- blocked --> STOP[Stop, or Tailor anyway]
    FIT -- ok --> EV["Matching your facts<br/>AGENT: search_facts, get_fact"]
    EV --> PL["Planning changes<br/>(1 AI call, asked again once if too long)"]
    PL --> WR["Polishing the wording<br/>AGENT per failing draft: check_rules,<br/>count_lines, verify_numbers, lookup_fact"]
    WR --> VF["Checking the plan<br/>(code: rules, claims, one source, page room)"]
    VF --> HR["You: accept / edit / reject<br/>(saved as feedback events)"]
    HR --> FR["Finish review<br/>(code: whole-CV rules, one page)"]

    FB[("Fact bank<br/>you confirm each fact")] --> EV & PL & WR
    GH["Import from GitHub<br/>AGENT per repo: read_file"] --> FB
    CVF[Find facts in my CV] --> FB
```

**Which steps are agents, and why only those:** an agent (a loop where the model calls tools until it's done) is used only where the number of lookups or attempts isn't known in advance: finding evidence for an unknown set of requirements, fixing a draft until it passes, and exploring a repo. Everything else runs in a fixed order. Every pass/fail decision (eligibility, rules, claims, one page, final verdict) is code or me, never the model.

**Guardrails on every run:** a budget of 60 AI calls and 150,000 tokens, caps on agent turns, schema-checked outputs, retries on rate limits, and only confirmed facts as a source of claims.

## Results, step by step

In the order they were built, including what lost.

| Step | What was tried | Result |
| --- | --- | --- |
| 1. Rule checker | My formatting rules as code (no LLM) | 10 rules checked exactly and instantly. The old agent: 23% of rewrites broke a hard rule. My own CV broke several of its rules too. |
| 3. Fact bank | One AI call splits CV lines into facts; code drops any with a number or tool its line lacks | First run read the CV wrong in 4 ways ("The student...", every tool tagged on every fact, "completed" a degree ending in 2029). After fixes: 16 facts, all correct, ~2,700 tokens. |
| 5. JD parser + fit check | AI reads the JD into fields with quotes; code compares them with my details | Every field right on a test JD, blocked for 3 correct reasons. Real use then caught a course length read as year of study: fixed with a code check behind the prompt. |
| 6. Pipeline + runs | 60-line hand-built runner, background runs, trace per step | The first trace showed writing took 13 of 15 s and 15 of 16 calls. |
| 7. Evidence mapper | **Agent** vs plain similarity search | See the comparison below: the agent won. |
| 8. Planner | One call for a change list, checked by code | ~9 calls a run instead of 16. Reading the first real plan led to two new code checks (numbers from one source, bullets under their own project). |
| 9. Review | Accept / edit / reject, with reasons | Decisions saved as feedback events for learning later. |
| 10. Writer | **Agent with code tools** vs **AI critic** | See the comparison below: tools won 6/6 to 0/6. |
| 11. LangGraph | Same pipeline as a graph with a pause for review | Identical results; plain kept as the default. See below. |
| 12. Measured lines | Lines and page room measured from the CV's own PDF | Exact on my CV. The old character guess was too, but only because it was tuned on it: wrong on 22% of texts in another font. |
| 14. GitHub facts | One read-only agent per repo, facts checked against their sources | 7-12 usable facts from 4 repos per run. Caught the model copying claims from my existing facts. |

### Agent vs. retrieval (step 7)

Matching 8 job requirements (2 deliberate gaps) to 13 confirmed facts:

| | Agent (search, then judge) | Retrieval only (nearest facts) |
| --- | --- | --- |
| AI calls / tokens | 4 / ~5,600 | 1 / ~50 |
| Result | 6 strong, 2 gaps, **all correct**, each citing the right fact | 3 strong, 3 partial, 2 gaps: underrated "Python and SQL", cited unrelated facts |
| Fit | 85% | 62% |

The agent made all its searches in the first turn and never looped. What won wasn't looping but **judgement**: similarity scores couldn't tell a real match (0.56) from a non-match (0.53), and reading the facts could.

### Agent with tools vs. AI critic (step 10)

Six drafts that each failed a check (a short second line, a dash, a colon, a made-up number, a 3-line bullet, a wrong header):

| | Tools (first version) | Tools (code decides when done) | Critic + one rewrite |
| --- | --- | --- | --- |
| Drafts that pass afterwards | 4/6 | **6/6** | **0/6** |
| AI calls / tokens | 30 / ~29,500 | 10 / ~10,400 | 8 / ~4,100 |

The critic often answered "NO PROBLEMS" for a bullet with a dash in it. Exact feedback ("second line is 11 characters") beats vague feedback, and **code deciding when the agent is done** cut the calls from 30 to 10.

### Plain Python vs. LangGraph (step 11)

| | Plain runner | LangGraph |
| --- | --- | --- |
| Result on a real run (16 AI calls) | | **identical final state and trace** |
| Engine code | ~40 lines | ~150 lines (graph, pause, a custom saver to avoid 3 extra tables) |
| Pause for review, resume after a restart | not possible | yes (interrupt + checkpoint, ~21 KB per paused run) |
| Start-up cost | none | ~3 s and ~26 MB on a 512 MB server |

Kept **plain** as the default: the pipeline is a straight line with one early exit and one retry, and review happens at the end, so the pause isn't needed yet. LangGraph stays behind `PIPELINE_ENGINE`, off and free when unused.

### Measured vs. estimated lines (step 12)

| | Result |
| --- | --- |
| Letter widths (Carlito, free, same widths as Calibri) vs the PDF's own | match on all 1,980 characters |
| PDF bullets re-wrapped with the measurement | 19/19 right |
| The old 113-character guess, on my Calibri CV | 18/18 AI-written texts right (it was tuned on this CV) |
| The same guess if the CV were Arial 10 pt | **wrong on 4/18 (22%)** |

The measurement adapts to each CV; the guess needed hand-tuning for one.

## Cost and latency

One full run (v4, real Gemini, free tier), from the step 11 and 12 runs:

| Step | AI calls | Tokens |
| --- | --- | --- |
| Reading the job description | 1 (0 when cached) | ~900 |
| Matching your facts (agent) | 5-7 | ~3,400 |
| Planning changes | 1-2 | ~4,000-8,000 |
| Polishing the wording (agent) | 5-8 | ~11,000 |
| Everything else (code) | 0 | 0 |
| **Total** | **14-16** | **~23,000** |

17-20 seconds a run, in the background. Measuring the CV's PDF adds ~1 s and no AI. A GitHub import takes 17-35 s, 7-18 AI calls and 25-70k tokens; GitHub allows about 2 imports an hour without a token.

## What I learned

- **LLM extracts and writes, code checks and decides.** Every check that moved from a prompt into code (numbers from one source, bullets under their own project, eligibility, one page) became exact, testable and free.
- **Read the real output.** Almost every fix in this project came from reading one real run, not from tests: mixed-up numbers, wrong projects, rounded durations, copied claims, a stale eval cache.
- **Most steps shouldn't be agents.** Three things needed a loop; everything else is one call or no call.
- **Let code decide when an agent is done.** It's cheaper and more reliable than the model's own judgement.
- **Measure, then compare honestly.** An estimate tuned on one example looks perfect on that example.
- **A framework is worth it for what it adds, not for what it replaces.** LangGraph's pause and resume are real; for a straight pipeline, plain code was smaller and lighter.

## What's missing

- **The eval on real applications.** The harness scores pipelines against what I actually sent, with record/replay so re-scoring is free, but `evals/cases/` is empty. Until it's filled, there's no measured answer to "is the new pipeline better than the old agent or a single prompt?". That's also why the old **Classic** flow is still in the app: the plan was to retire it only if the eval says so.
- **Learning from my reviews (step 13)** isn't built: 3 review decisions so far, all accepts, is nothing to learn from. So there's no learning curve.
- **Known weak spots** from real runs: the planner marks too many changes "must fix"; the writer sometimes can't fix a short second line in 4 tries; the page check assumes the bottom margin matches the side ones and measures bold text as regular.
- **Single user**, no real accounts; one model for every step.

## Next

1. Add the ~15 past applications to `evals/cases/` and run every pipeline (`current`, `single_prompt`, `pipeline_v3`, `pipeline_v4_tools`, `pipeline_v4_critic`, `pipeline_v4_langgraph`). Then retire Classic if v4 wins on hard-rule pass rate and unsupported claims without losing similarity, or write down why not.
2. Build step 13 once there are 5-10 real reviews with edits and rejections.
3. Try a stronger model for the planner or writer only if the eval shows it's worth paying for.
4. Real accounts (Supabase Auth) and a generic onboarding for other users.
