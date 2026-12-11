"""
suggestions.py
--------------
Turns the tailor agent's output into what the drawer shows: one group per
tailored CV entry, each rewrite next to the line it came from, with the rule
problems found in it. Used by the classic Generate button (api.py) and by the
pipeline's rule_check step (pipeline.py).
"""

import re

from job_hunt_agent.cv_tailor.rules import CheckContext, Violation, check_bullet, check_cv, section_kind
from job_hunt_agent.tailor_agent import apply_rewrites


def issue_payload(v: Violation) -> dict:
    return {"ruleId": v.rule_id, "severity": v.severity, "message": v.message}


def rewrite_issues(tailored: dict, ctx: CheckContext | None = None) -> dict[tuple[int, int, int], list[dict]]:
    """Checks the CV as it would read with every paired rewrite in place, and
    returns the rule problems on each rewritten bullet, keyed by its position.
    Rules that compare bullets count too, e.g. a rewrite opening with a verb
    that another bullet already opens with."""
    cv, rewritten = apply_rewrites(tailored)
    issues = {}
    for v in check_cv(cv, ctx):
        if v.location in rewritten:
            issues.setdefault(v.location, []).append(issue_payload(v))
    return issues


def tailored_groups(tailored: dict, ctx: CheckContext | None = None) -> list[dict]:
    """Turns the tailor agent's sections -> entries output into
    [{label, lines: [{text, original, issues}]}] groups for the drawer: one group
    per CV entry that was tailored. `original` is the CV line a rewrite came
    from, or None for results saved before rewrites were paired with their
    lines. `issues` are the rule problems found in the rewrite (cv_tailor/rules.py),
    under the user's rules (ctx; the defaults if None)."""
    issues_at = rewrite_issues(tailored, ctx)
    groups = []
    for si, section in enumerate(tailored.get("sections", [])):
        kind = section_kind(section.get("title"))
        for ei, entry in enumerate(section.get("entries", [])):
            bullets = entry.get("bullets") or []
            pairs = entry.get("tailored_pairs")
            if pairs:
                lines = [
                    {"text": p["rewritten"], "original": p.get("original")}
                    for p in pairs
                    if p.get("rewritten")
                ]
            else:
                text = entry.get("tailored_bullets") or ""
                lines = [re.sub(r"^\s*[-•*]\s*", "", line).strip() for line in text.splitlines()]
                lines = [{"text": line, "original": None} for line in lines if line]
            if not lines:
                continue
            for line in lines:
                if line["original"] in bullets:
                    line["issues"] = issues_at.get((si, ei, bullets.index(line["original"])), [])
                else:
                    # No place in the CV to put it: check the line on its own
                    line["issues"] = [issue_payload(v) for v in check_bullet(line["text"], kind, ctx)]
            heading = (entry.get("heading") or "").strip()
            sub = entry.get("subheading")
            label = f"{heading} — {sub}" if sub else heading
            groups.append({"label": label or section.get("title", ""), "lines": lines})
    return groups
