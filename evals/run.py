"""
run.py
------
Runs tailoring pipelines over the eval cases and scores them.

    uv run python -m evals.run                                 # every pipeline, every case
    uv run python -m evals.run --pipeline current --case acme  # just these (prints, saves nothing)
    uv run python -m evals.run --replay                        # cached answers only: zero API calls
    uv run python -m evals.run --refresh                       # ignore the cache, call Gemini again

Run `uv run python -m evals.prepare` first (see evals/cases.py for the case format).

Writes, for each pipeline:
    evals/results/<pipeline>.json        scores per case (gitignored: case names are companies)
    evals/results/reports/<pipeline>/    one readable report per case (gitignored: CV text)
and rebuilds evals/results/summary.md from all of them (averages only, tracked).
"""

import argparse
import json
import os
import time
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from evals.cases import Case, load_cases
from evals.llm_cache import CachedClient
from evals.metrics import mean, score_case
from evals.pipelines import PIPELINES, REFERENCE_PIPELINES
from job_hunt_agent.cv_tailor.rules import CheckContext, context_from_rules

RESULTS_DIR = Path(__file__).parent / "results"

# The rates that are averaged across cases, in summary-table order
RATE_KEYS = [
    "hard_pass_all", "hard_pass_changed", "unsupported_rate", "lost_number_rate",
    "similarity_to_final", "your_edits_also_made", "edits_you_did_not_make",
    "evidence_coverage",
]


def database():
    from supabase import create_client
    return create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"])


def load_facts(user_id: int) -> list[dict]:
    """Your confirmed facts from the fact bank (read only), shaped like the
    pipeline's state.facts. Empty if the database can't be reached."""
    try:
        rows = (
            database().table("fact_bank")
            .select("fact_id, project_or_role, text, tools, metrics, source_ref, embedding")
            .eq("user_id", user_id).eq("confirmed", True).order("fact_id").execute().data
        )
    except Exception as e:
        print(f"Could not load facts ({e}); claims are checked against the master CV only.")
        return []
    print(f"Using {len(rows)} confirmed facts: as support for claims, and for the evidence mapper.")
    return [{
        "id": r["fact_id"], "project": r["project_or_role"], "text": r["text"],
        "tools": r.get("tools") or [], "metrics": r.get("metrics") or [],
        "sourceRef": r.get("source_ref"), "embedding": r.get("embedding"),
    } for r in rows]


def facts_as_text(facts: list[dict]) -> str:
    """The facts as one text, so a claim backed by a fact isn't counted as unsupported."""
    return "\n".join(" ".join([f["text"], *f["tools"], *f["metrics"]]) for f in facts)


def load_rule_context(user_id: int) -> CheckContext:
    """Your rule settings (read only), so hard-rule pass rates use the rules
    you have on. The defaults if you have none saved yet or the database can't
    be reached."""
    try:
        users = database().table("users").select("rules").eq("user_id", user_id).execute().data
    except Exception as e:
        print(f"Could not load your rules ({e}); using the default rules.")
        return CheckContext()
    rules = (users[0].get("rules") if users else None) or []
    if not rules:
        print("No saved rules yet; using the default rules.")
        return CheckContext()
    print(f"Checking hard rules with your {sum(r['active'] for r in rules)} active rules.")
    return context_from_rules(rules)


def run_case(pipeline: str, case: Case, client: CachedClient, facts_text: str = "",
             ctx: CheckContext | None = None) -> tuple[dict, dict]:
    """(scores, details) for one pipeline on one case. A pipeline that fails
    gets an "error" instead of scores, which counts against it."""
    client.reset_usage()
    started = time.monotonic()
    try:
        output, notes = PIPELINES[pipeline](case, client)
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}, {}
    seconds = time.monotonic() - started
    usage = client.usage

    scores, details = score_case(case.master_cv, output, case.final_cv, facts_text, ctx)
    scores |= {
        **notes,
        "api_calls": usage.api_calls,
        "cached_calls": usage.cached_calls,
        "tokens_in": usage.tokens_in,
        "tokens_out": usage.tokens_out,
        "api_seconds": round(usage.api_seconds, 2),     # as recorded, so it's the same on replay
        "wall_seconds": round(seconds, 2),
    }
    return scores, details


def aggregate(per_case: dict[str, dict]) -> dict:
    ok = [s for s in per_case.values() if "error" not in s]
    return {
        "cases": len(per_case),
        "failed": len(per_case) - len(ok),
        **{key: mean(s.get(key) for s in ok) for key in RATE_KEYS},
        "tokens_per_case": mean(s["tokens_in"] + s["tokens_out"] for s in ok),
        "api_seconds_per_case": mean(s["api_seconds"] for s in ok),
        "api_calls": sum(s["api_calls"] for s in ok),
    }


def write_report(pipeline: str, case: Case, scores: dict, details: dict) -> None:
    folder = RESULTS_DIR / "reports" / pipeline
    folder.mkdir(parents=True, exist_ok=True)
    lines = [f"# {pipeline} on {case.name}", "", "```", json.dumps(scores, indent=2), "```", ""]
    if "error" in scores:
        lines += [f"Failed: {scores['error']}"]
    else:
        lines += ["## Changed bullets", ""]
        for change in details["changes"]:
            lines += [f"- **was:** {change['original'] or '(new bullet)'}", f"  **now:** {change['new']}"]
            if change["new"] in details["unsupported"]:
                lines += [f"  **not in the master CV:** {', '.join(details['unsupported'][change['new']])}"]
            if change["new"] in details["lost_numbers"]:
                lines += [f"  **numbers dropped:** {', '.join(details['lost_numbers'][change['new']])}"]
        lines += ["", "## Hard-rule problems", ""]
        lines += [f"- {p['bullet']}\n  -> {'; '.join(p['problems'])}" for p in details["hard_problems"]] or ["None"]
    (folder / f"{case.name}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def fmt(value, kind: str) -> str:
    if value is None:
        return "n/a"
    if kind == "pct":
        return f"{value:.0%}"
    if kind == "ratio":
        return f"{value:.2f}"
    if kind == "int":
        return f"{value:,.0f}"
    return f"{value:.1f}"


def write_summary() -> str:
    """Rebuilds summary.md from every results/<pipeline>.json."""
    results = {
        path.stem: json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(RESULTS_DIR.glob("*.json"))
    }
    order = [p for p in PIPELINES if p in results] + sorted(p for p in results if p not in PIPELINES)
    header = (
        "| Pipeline | Cases (failed) | Hard-rule pass, all bullets | Hard-rule pass, changed bullets "
        "| Changed bullets with unsupported claims | Changed bullets that lost a number | Similarity to your final CV "
        "| Your edits it also made | Its edits you didn't make | Requirements with evidence "
        "| Tokens per case | API seconds per case | Run on |"
    )
    rows = [header, "|" + " --- |" * 13]
    for name in order:
        r = results[name]
        a = r["aggregate"]
        rows.append(
            f"| {name} | {a['cases']} ({a['failed']}) | {fmt(a['hard_pass_all'], 'pct')} "
            f"| {fmt(a['hard_pass_changed'], 'pct')} | {fmt(a['unsupported_rate'], 'pct')} "
            f"| {fmt(a['lost_number_rate'], 'pct')} "
            f"| {fmt(a['similarity_to_final'], 'ratio')} | {fmt(a['your_edits_also_made'], 'pct')} "
            f"| {fmt(a['edits_you_did_not_make'], 'pct')} | {fmt(a['evidence_coverage'], 'pct')} "
            f"| {fmt(a['tokens_per_case'], 'int')} "
            f"| {fmt(a['api_seconds_per_case'], 'sec')} | {r['date']} |"
        )
    text = "\n".join([
        "# Eval summary",
        "",
        "Averages over the eval cases. Made by `uv run python -m evals.run`; per-case results are in the "
        "gitignored files next to this one.",
        "",
        *rows,
        "",
        "- **Hard-rule pass**: share of story bullets (Experience, Projects, Awards) with no hard-rule "
        "problem from `cv_tailor/rules.py`. Rules that can't be checked yet (one page, own work only, "
        "unused tools, explainable metrics) are not counted, so these rates are upper bounds.",
        "- **Unsupported claims**: a number or tool in a changed bullet that neither the master CV nor a "
        "confirmed fact mentions.",
        "- **Lost a number**: a changed bullet dropped a number its original had (e.g. a result like "
        "'runtime by 37%'). Sometimes that's a deliberate trim, so read the per-case reports.",
        "- **Similarity**: for each bullet in your final CV, how close the pipeline's nearest bullet is "
        "(difflib ratio, 1.0 = identical), averaged. Compare with `no_change`.",
        "- **Requirements with evidence**: share of the JD's skill / experience / education requirements "
        "matched to a confirmed fact (strong or partial). Only for pipelines with an evidence step.",
        "- **API seconds** are as recorded when each answer was first fetched, so replays report the same.",
        "",
    ])
    (RESULTS_DIR / "summary.md").write_text(text, encoding="utf-8")
    return text


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pipeline", action="append", choices=list(PIPELINES), help="repeat for several (default: all)")
    parser.add_argument("--case", action="append", help="repeat for several (default: all). Saves nothing.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--replay", action="store_true", help="answer only from the cache: zero API calls")
    mode.add_argument("--refresh", action="store_true", help="ignore the cache and call Gemini again")
    parser.add_argument("--min-interval", type=float, default=4.0, help="seconds between real API calls (default 4)")
    parser.add_argument("--user-id", type=int, default=1, help="whose facts and rules to use (default 1)")
    parser.add_argument("--no-facts", action="store_true", help="check claims against the master CV only")
    parser.add_argument("--default-rules", action="store_true", help="score with the default rules, not yours")
    args = parser.parse_args()

    load_dotenv()
    cases = load_cases(args.case)
    if not cases:
        raise SystemExit("No complete cases in evals/cases/. See evals/cases.py, then run evals.prepare.")

    cache_mode = "replay" if args.replay else "refresh" if args.refresh else "record"
    real = None
    if cache_mode != "replay":
        from google import genai
        real = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    client = CachedClient(real, mode=cache_mode, min_interval=args.min_interval)

    facts = [] if args.no_facts else load_facts(args.user_id)
    facts_text = facts_as_text(facts)
    for case in cases:
        case.facts = facts
    ctx = CheckContext() if args.default_rules else load_rule_context(args.user_id)
    pipelines = args.pipeline or list(PIPELINES)
    save = not args.case
    for pipeline in pipelines:
        print(f"\n== {pipeline} ({len(cases)} cases)")
        per_case = {}
        for case in cases:
            scores, details = run_case(pipeline, case, client, facts_text, ctx)
            per_case[case.name] = scores
            status = scores.get("error") or (
                f"{scores['changed']} changed, {scores['api_calls']} API calls, {scores['cached_calls']} cached"
            )
            print(f"  {case.name}: {status}")
            if save:
                write_report(pipeline, case, scores, details)
        summary = aggregate(per_case)
        print("  " + ", ".join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in summary.items()))
        if save:
            RESULTS_DIR.mkdir(parents=True, exist_ok=True)
            result = {"date": date.today().isoformat(), "mode": cache_mode, "aggregate": summary, "cases": per_case}
            (RESULTS_DIR / f"{pipeline}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")

    if save:
        write_summary()
        print(f"\nSummary: {RESULTS_DIR / 'summary.md'}")


if __name__ == "__main__":
    main()
