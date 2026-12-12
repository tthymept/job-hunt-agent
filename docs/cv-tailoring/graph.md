# The tailoring graph (LangGraph engine)

The pipeline as LangGraph runs it (`src/job_hunt_agent/cv_tailor/graph.py`, step 11). Drawn by LangGraph from the code itself:

```
uv run python -m job_hunt_agent.cv_tailor.graph
```

**How to read it**
- A solid arrow always runs. A dotted arrow is a choice the graph makes after the step.
- Any step can end the run (`__end__`): a job the fit check blocks, the AI budget running out, Gemini's limit not clearing, or an error.
- `plan_changes → plan_changes`: the planner's second try, when its first plan makes the CV longer. It runs at most once.
- `verify_plan → human_review`: the graph **pauses** here. It's saved (`user_job_tracking.tailor_checkpoint`) and waits for you to review the changes. **Finish review** resumes it with your decisions, and `finish_review` checks the final CV as a whole.
- A run with nothing to review (no plan) ends after `verify_plan` instead of pausing.

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	read_cv(read_cv)
	read_jd(read_jd)
	check_fit(check_fit)
	map_evidence(map_evidence)
	plan_changes(plan_changes)
	write_changes(write_changes)
	verify_plan(verify_plan)
	human_review(human_review)
	finish_review(finish_review)
	__end__([<p>__end__</p>]):::last
	__start__ --> read_cv;
	check_fit -.-> __end__;
	check_fit -.-> map_evidence;
	human_review --> finish_review;
	map_evidence -.-> __end__;
	map_evidence -.-> plan_changes;
	plan_changes -.-> __end__;
	plan_changes -.-> write_changes;
	read_cv -.-> __end__;
	read_cv -.-> read_jd;
	read_jd -.-> __end__;
	read_jd -.-> check_fit;
	verify_plan -.-> __end__;
	verify_plan -.-> human_review;
	write_changes -.-> __end__;
	write_changes -.-> verify_plan;
	finish_review --> __end__;
	plan_changes -.-> plan_changes;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```
