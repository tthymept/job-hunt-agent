"""
usage_report.py
---------------
How you've reviewed the planner's changes in real use (cv_feedback_events,
read only): how often each kind of change is accepted, edited or rejected,
and why. The evals measure quality on past cases; this measures it on the
applications you're making now.

    uv run python -m evals.usage_report
"""

import os
from collections import Counter, defaultdict

from dotenv import load_dotenv

ACTIONS = ("accept", "edit", "reject")


def summarise(rows: list[dict]) -> str:
    if not rows:
        return "No decisions yet: review some changes in the drawer first."
    lines = [f"{len(rows)} decisions on {len({r['run_id'] for r in rows})} runs", ""]
    by_type = defaultdict(Counter)
    for r in rows:
        by_type["all"][r["action"]] += 1
        by_type[r["change_type"]][r["action"]] += 1
    lines.append(f"{'change':<10} {'accepted':>9} {'edited':>8} {'rejected':>9}")
    for kind in ["all"] + sorted(k for k in by_type if k != "all"):
        counts = by_type[kind]
        total = sum(counts.values())
        lines.append(f"{kind:<10} " + " ".join(f"{counts[a] / total:>8.0%}" for a in ACTIONS))
    reasons = Counter(r["reason_tag"] for r in rows if r["action"] == "reject" and r.get("reason_tag"))
    if reasons:
        lines += ["", "Why changes were rejected: " + ", ".join(f"{tag} ({n})" for tag, n in reasons.most_common())]
    return "\n".join(lines)


def main() -> None:
    load_dotenv()
    from supabase import create_client
    db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"])
    rows = db.table("cv_feedback_events").select("run_id, change_type, action, reason_tag").eq("user_id", 1).execute().data
    print(summarise(rows))


if __name__ == "__main__":
    main()
