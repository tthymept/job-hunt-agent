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
"""

from datetime import datetime, timezone

from job_hunt_agent.cv_tailor.claims import unsupported_claims
from job_hunt_agent.cv_tailor.planner import apply_changes, cards_to_changes, from_one_source, locate
from job_hunt_agent.cv_tailor.rules import CheckContext, check_bullet, check_header_line, estimate_lines, section_kind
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
        return {"issues": [issue_payload(v) for v in check_header_line(text, ctx)], "lines": 1, "unsupported": []}
    loc = locate(cv, card["target"])
    section = cv["sections"][loc[0]]
    entry = section["entries"][loc[1]]
    source = " ".join([card.get("original") or "", entry.get("heading") or "", entry.get("subheading") or "",
                       *(fact_text(f) for f in facts)])
    return {
        "issues": [issue_payload(v) for v in check_bullet(text, section_kind(section.get("title")), ctx)],
        "lines": len(estimate_lines(text, ctx)),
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
