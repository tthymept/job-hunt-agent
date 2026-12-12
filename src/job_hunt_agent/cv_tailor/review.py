"""
review.py
---------
Human review: the user accepts, edits or rejects each change the planner
suggested, and gets the final CV. The run waits on the user here; their
decisions are its last input, and they're saved as feedback events (the raw
material for learning in step 13).

All code, no LLM:
    check_text   what an edited text breaks: rules, line count, claims no
                 confirmed fact backs (shown while typing; the user's own
                 words are theirs to save)
    decide       applies a decision to a change card, refusing to accept a
                 "check before using" change until its claims are backed
    final_cv     the CV the run started from, with every accepted or edited
                 change made
    finish_review  what "Finish review" does: checks the final CV as a whole
                 (its length, rules that compare lines with each other), which
                 no single change card can
"""

from datetime import datetime, timezone

from job_hunt_agent.cv_tailor.claims import unsupported_claims
from job_hunt_agent.cv_tailor.planner import apply_changes, cards_to_changes, from_one_source, locate, total_lines
from job_hunt_agent.cv_tailor.rules import (
    HARD, CheckContext, check_bullet, check_cv, check_header_line, section_kind, wrap_lines,
)
from job_hunt_agent.cv_tailor.suggestions import issue_payload

ACTIONS = ("accept", "edit", "reject")
REASON_TAGS = ("too_long", "not_my_wording", "not_true", "not_relevant", "other")
# Changes with text the user can edit; a cut or a reorder can only be accepted or rejected
TEXT_TYPES = ("rewrite", "add", "skills", "header")
MAX_TEXT_CHARS = 600


def fact_text(fact: dict) -> str:
    return " ".join([fact["text"], *fact.get("tools", []), *fact.get("metrics", [])])


def check_text(card: dict, text: str, cv: dict, facts: list[dict], ctx: CheckContext) -> dict:
    """What a text for this change breaks: {issues, lines, unsupported}.
    A claim counts as backed if the line it replaces, the entry's heading or
    any confirmed fact has it."""
    if card["type"] == "header":
        return {"issues": [issue_payload(v) for v in check_header_line(text, ctx)], "lines": 1, "unsupported": [],
                "measured": bool(ctx.layout)}
    loc = locate(cv, card["target"])
    section = cv["sections"][loc[0]]
    entry = section["entries"][loc[1]]
    source = " ".join([card.get("original") or "", entry.get("heading") or "", entry.get("subheading") or "",
                       *(fact_text(f) for f in facts)])
    return {
        "issues": [issue_payload(v) for v in check_bullet(text, section_kind(section.get("title")), ctx)],
        "lines": len(wrap_lines(text, ctx)),
        "measured": bool(ctx.layout),
        "unsupported": unsupported_claims(text, source),
    }


def can_accept(card: dict, cv: dict, facts: list[dict], ctx: CheckContext) -> str | None:
    """Why the suggestion can't be accepted as it is, or None if it can. A
    "check before using" change becomes acceptable once the user has confirmed
    the facts it needs; one mixing works or projects has to be edited."""
    if card["status"] == "ok" or not card.get("newText"):
        return None
    if card.get("warnings"):
        return "Edit this change first: " + " ".join(card["warnings"])
    still = check_text(card, card["newText"], cv, facts, ctx)["unsupported"]
    if still:
        return (f"Not in a confirmed fact yet: {', '.join(still)}. Add it as a fact, or edit the change.")
    sources = [card.get("original") or "", *(fact_text(f) for f in facts)]
    if not from_one_source(card["newText"], sources):
        return "Edit this change first: its numbers come from different facts."
    return None


def decide(card: dict, action: str, final_text: str | None, reason_tag: str | None,
           cv: dict, facts: list[dict], ctx: CheckContext) -> dict:
    """The decision to store on the card. Raises ValueError with a message for
    the user when it can't be made."""
    if card["type"] == "budget":
        raise ValueError("This one is a note about length, not a change: cut or shorten another bullet instead.")
    if action not in ACTIONS:
        raise ValueError(f"Unknown action {action}.")
    if action == "accept":
        problem = can_accept(card, cv, facts, ctx)
        if problem:
            raise ValueError(problem)
        final = card.get("newText")
    elif action == "edit":
        if card["type"] not in TEXT_TYPES:
            raise ValueError("Only a change with text can be edited.")
        final = (final_text or "").strip()
        if not final:
            raise ValueError("The edited text is empty. Reject the change instead.")
        if len(final) > MAX_TEXT_CHARS:
            raise ValueError(f"The edited text can be up to {MAX_TEXT_CHARS} characters.")
    else:
        final = None
    if reason_tag is not None and reason_tag not in REASON_TAGS:
        raise ValueError("Unknown reason.")
    return {
        "action": action,
        "finalText": final,
        "reasonTag": reason_tag if action == "reject" else None,
        "at": datetime.now(timezone.utc).isoformat(),
    }


def final_cv(cv: dict, cards: list[dict]) -> dict:
    """The CV with every accepted or edited change made: {cv, changed}, where
    changed lists the new or rewritten lines (for "copy changed bullets only")."""
    kept = []
    for card in cards:
        decision = card.get("decision") or {}
        if decision.get("action") in ("accept", "edit"):
            kept.append({**card, "newText": decision.get("finalText") or card.get("newText")})
    result = apply_changes(cv, cards_to_changes(kept))
    changed = [c["newText"] for c in kept if c["type"] in ("rewrite", "add", "skills") and c.get("newText")]
    return {"cv": result, "changed": changed, "header": result.get("header_line")}


def finish_review(cv: dict, cards: list[dict], ctx: CheckContext) -> dict:
    """The final check when the user finishes reviewing: the final CV's length
    against the CV the run started from, and every hard rule broken anywhere in
    it (e.g. the same verb opening 3 bullets, which no single card shows).
    Only problems the review brought in decide the verdict: ones already in
    the starting CV are listed, not counted (behaviour spec: don't nitpick a
    finished CV). Changes left undecided are left out, like rejected ones.
    When the layout was measured, page is whether it still fits on one page:
    {pages, spareLines} (negative spareLines: that many lines over)."""
    final = final_cv(cv, cards)["cv"]
    before = {(v.rule_id, v.message) for v in check_cv(cv, ctx) if v.severity == HARD}
    problems = [
        {"rule": v.rule_id, "message": v.message, "where": v.where, "new": (v.rule_id, v.message) not in before}
        for v in check_cv(final, ctx) if v.severity == HARD
    ]
    line_delta = total_lines(final, ctx) - total_lines(cv, ctx)
    page = None
    if ctx.layout:
        page = {"pages": ctx.layout["pages"], "spareLines": round(ctx.layout["spareLines"] - line_delta, 2)}
        fits = page["pages"] == 1 and page["spareLines"] >= 0
    else:
        fits = line_delta <= 0
    decidable = [c for c in cards if c["type"] != "budget"]
    return {
        "status": "ready" if not any(p["new"] for p in problems) and fits else "check",
        "lineDelta": line_delta,
        "page": page,
        "problems": problems,
        "applied": sum((c.get("decision") or {}).get("action") in ("accept", "edit") for c in decidable),
        "undecided": sum(not c.get("decision") for c in decidable),
    }


def review_progress(cards: list[dict]) -> dict:
    decidable = [c for c in cards if c["type"] != "budget"]
    return {"reviewed": sum(bool(c.get("decision")) for c in decidable), "total": len(decidable)}


def event_row(uid: int, tracking_id: int, run: dict, card: dict, decision: dict) -> dict:
    """The cv_feedback_events row for one decision."""
    return {
        "user_id": uid,
        "tracking_id": tracking_id,
        "run_id": run["runId"],
        "change_id": card["id"],
        "change_type": card["type"],
        "original_text": card.get("original"),
        "generated_text": card.get("newText") if card["type"] != "reorder" else ", ".join(card.get("order") or []),
        "final_text": decision["finalText"],
        "action": decision["action"],
        "reason_tag": decision["reasonTag"],
        "company_type": (run.get("result") or {}).get("companyType"),
        "updated_at": decision["at"],
    }
