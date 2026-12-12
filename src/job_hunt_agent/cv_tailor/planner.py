"""
planner.py
----------
The planner: one LLM call that turns the CV, the job, the evidence (step 7),
the user's facts and rules into a short, prioritised change list with exact
replacement text, the way a good CV reviewer works (behaviour spec §2.3).

It is NOT an agent. It sees everything at once and makes one decision;
nothing needs looking up, so a loop would add cost and nothing else.

What the LLM is bad at, code does (check_plan, line_growth, make_verdict):
    targets   every change must point at a bullet / entry / section that exists
    rules     every new text is checked against the user's rules (badges)
    claims    every number and tool in a new text must be in the bullet it
              replaces or in a confirmed fact it cites, or it's "confirm first"
    budget    the changes must not make the CV longer: if they do, the
              planner is asked once more, then it becomes a must-fix item
    verdict   no must-fix items = "ready to send" (+ at most 3 optional)

Ids in the prompt: "2" is a section, "2.1" an entry, "2.1.3" a bullet, all
counted from 0 in the CV as it was read.
"""

import copy
from dataclasses import dataclass
import json
import re
from typing import Literal

from pydantic import BaseModel

from job_hunt_agent.cv_tailor import llm
from job_hunt_agent.cv_tailor.claims import unsupported_claims
from job_hunt_agent.cv_tailor.default_rules import COMPANY_TYPES
from job_hunt_agent.cv_tailor.eligibility import parse_day
from job_hunt_agent.cv_tailor.rules import (
    CheckContext, bullet_name, check_bullet, check_header_line, numbers, page_room, section_kind, walk_bullets,
    wrap_lines,
)
from job_hunt_agent.cv_tailor.suggestions import issue_payload

MAX_CHANGES = 8
MAX_OPTIONAL_SHOWN = 3  # behaviour spec §2.7: "ready to send" plus 0-3 small optional items


class Change(BaseModel):
    type: Literal["rewrite", "add", "cut", "skills", "header", "reorder"]
    target: str | None          # bullet / entry / section id (see the module docstring)
    new_text: str | None
    order: list[str] | None     # reorder: the section's entry ids in their new order
    reason: str
    priority: Literal["must_fix", "optional"]
    fact_ids: list[int]


class Keep(BaseModel):
    target: str
    why: str


class ChangePlan(BaseModel):
    changes: list[Change]
    keep_as_is: list[Keep]


# ---------------------------------------------------------------------------
# FINDING THINGS IN THE CV
# ---------------------------------------------------------------------------
def locate(cv: dict, target: str | None) -> tuple[int, ...] | None:
    """"2.1.3" -> (2, 1, 3) if that bullet exists; "2.1" -> (2, 1); "2" -> (2,). Else None."""
    try:
        parts = tuple(int(p) for p in (target or "").split("."))
    except ValueError:
        return None
    sections = cv.get("sections", [])
    if not 1 <= len(parts) <= 3 or parts[0] < 0 or parts[0] >= len(sections):
        return None
    if len(parts) >= 2:
        entries = sections[parts[0]].get("entries", [])
        if parts[1] < 0 or parts[1] >= len(entries):
            return None
        if len(parts) == 3:
            bullets = entries[parts[1]].get("bullets") or []
            if parts[2] < 0 or parts[2] >= len(bullets):
                return None
    return parts


def label(cv: dict, loc: tuple[int, ...]) -> str:
    section = cv["sections"][loc[0]]
    title = (section.get("title") or "Untitled section").strip().title()
    if len(loc) == 1:
        return title
    entry = section["entries"][loc[1]]
    if len(loc) == 2:
        return f"{title} › {(entry.get('heading') or '').strip()}"
    return bullet_name(section, entry, loc[2])


def total_lines(cv: dict, ctx: CheckContext) -> int:
    """The CV's length in lines, counting every bullet (measured when the
    layout is known). The header line isn't counted: a CV always has one (even
    when it was read before header lines were extracted), so a new header
    replaces it, never adds."""
    return sum(len(wrap_lines(text, ctx)) for _, _, _, text in walk_bullets(cv))


def cv_for_prompt(cv: dict, ctx: CheckContext) -> str:
    lines = [f"HEADER LINE: {cv.get('header_line') or '(none)'}"]
    for si, section in enumerate(cv.get("sections", [])):
        lines.append(f"[{si}] {section.get('title')}")
        for ei, entry in enumerate(section.get("entries", [])):
            about = " | ".join(p for p in (entry.get("heading"), entry.get("subheading"), entry.get("dates")) if p)
            lines.append(f"  [{si}.{ei}] {about}")
            for bi, text in enumerate(entry.get("bullets") or []):
                lines.append(f"    [{si}.{ei}.{bi}] ({len(wrap_lines(text, ctx))} lines) {text}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# THE LLM CALL
# ---------------------------------------------------------------------------
PROMPT = """You are reviewing a student's one-page CV for one internship application and
proposing a short, prioritised change list, not a rewrite.

JOB: {role} ({company_type})
CANDIDATE'S AVAILABILITY (for the header line's dates): {availability}

REQUIREMENTS AND THE EVIDENCE FOR EACH (from the candidate's confirmed facts):
{evidence}

THE CANDIDATE'S CONFIRMED FACTS (the only claims you may add):
{facts}

THE CV (ids in brackets, lines per bullet). It is {lines} lines long and {room}:
{cv}

THE CANDIDATE'S RULES (follow every one):
{rules}

How to plan:
- Look at, in this order: the header line, section and project order, bullets to
  rewrite, add or cut, the skills lines, then what to keep.
- Each change has the exact replacement text, a one-line reason tied to this job,
  and a priority. must_fix is only for what would hurt this application if left:
  a header that doesn't match the role, a must-have requirement the candidate can
  prove but the CV doesn't show, a broken rule. Everything else is optional. Most
  changes should be optional.
- Change types:
    rewrite  target = a bullet id; new_text = the new bullet
    add      target = an entry id (adds at its end) or a bullet id (adds after it); new_text
    cut      target = a bullet id
    skills   target = a Skills line id; new_text = the whole new line
    header   target = null; new_text = the new header line
    reorder  target = a section id; order = that section's entry ids in the new order
- Every number, tool and result in new_text must come from the bullet you rewrite or
  from a fact you cite in fact_ids. Never add a claim, tool or metric that isn't there.
  A requirement with no evidence is left for the cover letter, not filled in.
- Keep each result with the work it belongs to: never put one fact's numbers in a
  bullet about different work. A bullet goes under the entry of its own project: if
  that project isn't on the CV, don't add the bullet somewhere else.
- Line budget: the CV must fit on one page ({room}). Adding or lengthening a
  bullet beyond that means cutting or shortening another, usually in the least
  relevant project.
- At most {max_changes} changes. If the CV already fits the job, propose few or none:
  don't nitpick a finished CV.
- keep_as_is: what you deliberately leave alone (an id and a short reason).
"""


def evidence_lines(evidence: list[dict]) -> str:
    if not evidence:
        return "(no requirements matched)"
    out = []
    for e in evidence:
        facts = "; ".join(f"fact #{f['id']}" for f in e["facts"])
        line = f"- [{e['kind']}] {e['requirement']}: {e['strength']}" + (f", {facts}" if facts else "")
        if e.get("coverLetterHint"):
            line += f" (closest honest equivalent: {e['coverLetterHint']})"
        out.append(line)
    return "\n".join(out)


def fact_lines(facts: list[dict]) -> str:
    if not facts:
        return "(none confirmed yet)"
    return "\n".join(f"#{f['id']} [{f['project']}] {f['text']}" for f in facts)


def availability(me: dict) -> str:
    """The About me dates the way a header line writes them: "May - Jul 2027"."""
    start, end = parse_day(me.get("availableFrom")), parse_day(me.get("availableTo"))
    if not start or not end:
        return "not given: keep the header's dates as they are"
    years = f"{end.year}" if start.year == end.year else f"{start.year}-{end.year}"
    return f"{start:%b} - {end:%b} {years} (write it as '(May - Jul)' style in the header)"


def draft_plan(cv: dict, jd_profile, evidence: list[dict], facts: list[dict], rule_texts: list[str],
               ctx: CheckContext, me: dict | None = None, retry_note: str | None = None) -> ChangePlan:
    prompt = PROMPT.format(
        role=jd_profile.role_title,
        company_type=COMPANY_TYPES.get(jd_profile.company_type, "other"),
        availability=availability(me or {}),
        evidence=evidence_lines(evidence or []),
        facts=fact_lines(facts),
        lines=total_lines(cv, ctx),
        room=room_text(ctx),
        cv=cv_for_prompt(cv, ctx),
        rules="\n".join(f"- {r}" for r in rule_texts),
        max_changes=MAX_CHANGES,
    )
    if retry_note:
        prompt += f"\n{retry_note}\n"
    plan, _ = llm.call_structured("planner", prompt, ChangePlan, temperature=0.2)
    return plan


def room_text(ctx: CheckContext) -> str:
    """The line budget in words, for the planner."""
    room = page_room(ctx)
    if room:
        return f"the page has room for {room} more line{'s' if room != 1 else ''}, no more"
    return "must not get longer"


def budget_note(plan: ChangePlan, over_by: int) -> str:
    return (f"YOUR LAST PLAN MADE THE CV {over_by} LINE{'S' if over_by != 1 else ''} LONGER THAN THE PAGE ALLOWS:\n"
            f"{json.dumps(plan.model_dump()['changes'], ensure_ascii=False)}\n"
            "Return a new plan that fits: cut or shorten a less relevant bullet for every "
            "line you add beyond the room left.")


# ---------------------------------------------------------------------------
# APPLYING CHANGES (for the line budget, and later the final CV)
# ---------------------------------------------------------------------------
def is_valid(cv: dict, change: Change) -> str | None:
    """Why the change can't be applied to this CV, or None if it can."""
    loc = locate(cv, change.target)
    needs_text = change.type in ("rewrite", "add", "skills", "header")
    if needs_text and not (change.new_text or "").strip():
        return "no new text"
    if change.type in ("rewrite", "cut", "skills") and (loc is None or len(loc) != 3):
        return f"no bullet {change.target}"
    if change.type == "skills" and section_kind(cv["sections"][loc[0]].get("title")) != "skills":
        return f"{change.target} isn't a Skills line"
    if change.type == "add" and (loc is None or len(loc) < 2):
        return f"no entry or bullet {change.target}"
    if change.type == "reorder":
        if loc is None or len(loc) != 1:
            return f"no section {change.target}"
        entries = [locate(cv, e) for e in change.order or []]
        if len(entries) < 2 or any(e is None or len(e) != 2 or e[0] != loc[0] for e in entries):
            return "the new order must list entries of that section"
    return None


def apply_changes(cv: dict, changes: list[Change]) -> dict:
    """The CV with the changes made. Ids refer to the CV as it was, so cuts
    and adds are worked out before anything moves."""
    out = copy.deepcopy(cv)
    sections = out.get("sections", [])
    cuts, adds = set(), {}
    for c in changes:
        loc = locate(cv, c.target)
        if c.type in ("rewrite", "skills"):
            sections[loc[0]]["entries"][loc[1]]["bullets"][loc[2]] = c.new_text.strip()
        elif c.type == "cut":
            cuts.add(loc)
        elif c.type == "add":
            after = loc[2] if len(loc) == 3 else None
            adds.setdefault(loc[:2], []).append((after, c.new_text.strip()))
        elif c.type == "header":
            out["header_line"] = c.new_text.strip()
    for si, section in enumerate(sections):
        for ei, entry in enumerate(section.get("entries", [])):
            old, new = entry.get("bullets") or [], []
            pending = adds.get((si, ei), [])
            for bi, text in enumerate(old):
                if (si, ei, bi) not in cuts:
                    new.append(text)
                new += [t for after, t in pending if after == bi]
            new += [t for after, t in pending if after is None]
            entry["bullets"] = new
    for c in changes:
        if c.type == "reorder":
            si = int(c.target)
            entries = sections[si]["entries"]
            picked = [int(e.split(".")[1]) for e in c.order]
            sections[si]["entries"] = [entries[i] for i in picked] + [e for i, e in enumerate(entries) if i not in picked]
    return out


def line_growth(cv: dict, plan: ChangePlan, ctx: CheckContext) -> int:
    """How many lines the plan's valid changes add (negative when it shortens the CV)."""
    valid = [c for c in plan.changes[:MAX_CHANGES] if is_valid(cv, c) is None]
    return total_lines(apply_changes(cv, valid), ctx) - total_lines(cv, ctx)


def lines_over(cv: dict, plan: ChangePlan, ctx: CheckContext) -> int:
    """How many lines the plan adds beyond the room left on the page (just
    the lines it adds, when the room isn't measured)."""
    return line_growth(cv, plan, ctx) - page_room(ctx)


# ---------------------------------------------------------------------------
# CHECKS IN CODE -> the change cards the drawer shows
# ---------------------------------------------------------------------------
def from_one_source(text: str, sources: list[str]) -> bool:
    """Whether all the text's numbers appear together in a single source."""
    wanted = numbers(text)
    return not wanted or any(wanted <= numbers(s) for s in sources if s)


# Words too common in job and project names to show two names are the same thing
NAME_STOPWORDS = {"intern", "internship", "engineering", "engineer", "data", "project", "projects",
                  "experience", "team", "the", "and", "for", "with"}


def same_project(fact_project: str, entry_name: str) -> bool:
    """Whether a fact's project is this CV entry: one name inside the other, or
    a shared distinctive word ("EGCO" in "Data Engineering Intern, EGCO")."""
    a, b = fact_project.lower().strip(), entry_name.lower().strip()
    if not a or a in b or (b and b in a):
        return True
    words = lambda s: {w for w in re.findall(r"[a-z0-9]+", s) if len(w) >= 3 and w not in NAME_STOPWORDS}
    return bool(words(a) & words(b))


@dataclass
class TextCheck:
    """What one change's text breaks. Shared by check_plan (the cards) and the
    writer agent (writer.py), which keeps rewriting until it passes."""
    original: str | None        # the CV line the change replaces, if any
    cited: list[dict]           # the confirmed facts the change cites
    issues: list[dict]          # rule problems (issue_payload)
    unsupported: list[str]      # numbers and tools no source backs
    warnings: list[str]         # numbers from two works, facts from another project

    @property
    def hard_issues(self) -> list[dict]:
        return [i for i in self.issues if i["severity"] == "hard"]

    @property
    def mixed_sources(self) -> bool:
        return any(w.startswith("Mixes numbers") for w in self.warnings)

    @property
    def passes(self) -> bool:
        """Nothing the writer could fix by rewording: no hard rule broken, no
        unbacked claim, no numbers from two works. (A fact from another project
        is about where the bullet goes, which rewording can't fix.)"""
        return not self.hard_issues and not self.unsupported and not self.mixed_sources


def check_change_text(change: Change, text: str | None, cv: dict, by_id: dict[int, dict], ctx: CheckContext) -> TextCheck:
    loc = locate(cv, change.target)
    original = None
    if loc and len(loc) == 3:
        original = cv["sections"][loc[0]]["entries"][loc[1]]["bullets"][loc[2]]
    cited = [by_id[i] for i in change.fact_ids if i in by_id]
    issues, unsupported, warnings = [], [], []
    if change.type == "header":
        issues = [issue_payload(v) for v in check_header_line(text or "", ctx)]
    elif text:
        kind = section_kind(cv["sections"][loc[0]].get("title"))
        issues = [issue_payload(v) for v in check_bullet(text, kind, ctx)]
        entry = cv["sections"][loc[0]]["entries"][loc[1]]
        entry_name = f"{entry.get('heading') or ''} {entry.get('subheading') or ''}"
        fact_texts = [" ".join([f["text"], *f.get("tools", []), *f.get("metrics", [])]) for f in cited]
        unsupported = unsupported_claims(text, " ".join([original or "", entry_name, *fact_texts]))
        # Every number must come from ONE source: numbers from two pieces of
        # work in one bullet claim one's results for the other
        if not unsupported and not from_one_source(text, [original or "", *fact_texts]):
            warnings.append("Mixes numbers from different facts: check each result belongs to this work")
        foreign = sorted({f["project"] for f in cited if not same_project(f["project"], entry_name)})
        if foreign and change.type in ("rewrite", "add"):
            warnings.append(f"Uses facts from {', '.join(foreign)}, not this entry's project")
    return TextCheck(original, cited, issues, unsupported, warnings)


def check_plan(plan: ChangePlan, cv: dict, facts: list[dict], ctx: CheckContext,
               writer_notes: dict[int, dict] | None = None) -> tuple[list[dict], list[dict], list[dict]]:
    """(cards, keep-as-is, dropped). A card is one change, checked: its rule
    problems, and any claim no source backs (then it's "confirm_first").
    writer_notes: what the writer agent did, by change index (step 10)."""
    by_id = {f["id"]: f for f in facts}
    cards, dropped = [], []
    for n, change in enumerate(plan.changes[:MAX_CHANGES], 1):
        problem = is_valid(cv, change)
        if problem:
            dropped.append({"change": change.model_dump(), "reason": problem})
            continue
        loc = locate(cv, change.target)
        text = (change.new_text or "").strip() or None
        checked = check_change_text(change, text, cv, by_id, ctx)
        card = {
            "id": f"c{n}",
            "type": change.type,
            "priority": change.priority,
            "target": change.target,
            "where": "Header line" if change.type == "header" else label(cv, loc),
            "original": checked.original,
            "newText": text,
            "order": [label(cv, locate(cv, e)) for e in change.order] if change.type == "reorder" else None,
            "orderIds": change.order if change.type == "reorder" else None,
            "reason": change.reason,
            "facts": [{"id": f["id"], "text": f["text"]} for f in checked.cited],
            "issues": checked.issues,
            "unsupported": checked.unsupported,
            "warnings": checked.warnings,
            "status": "confirm_first" if checked.unsupported or checked.warnings else "ok",
        }
        note = (writer_notes or {}).get(n - 1)
        if note:
            card["writer"] = {**note, "passed": checked.passes}
        cards.append(card)
    keep = []
    for k in plan.keep_as_is:
        loc = locate(cv, k.target)
        if loc:
            keep.append({"where": label(cv, loc), "why": k.why})
    return cards, keep, dropped


def cards_to_changes(cards: list[dict]) -> list[Change]:
    """Cards back into changes, e.g. to apply the ones the user accepts."""
    return [Change(type=c["type"], target=c["target"], new_text=c["newText"], order=c["orderIds"],
                   reason=c["reason"], priority=c["priority"], fact_ids=[f["id"] for f in c["facts"]])
            for c in cards if c["type"] != "budget"]


def make_verdict(cards: list[dict], over_by: int, measured: bool = False) -> dict:
    """Behaviour spec §2.7: "ready to send" plus 0-3 optional items, or the
    must-fix items. A plan still too long becomes a must-fix of its own."""
    if over_by > 0:
        lines = f"{over_by} line{'s' if over_by != 1 else ''}"
        cards.insert(0, {
            "id": "budget", "type": "budget", "priority": "must_fix", "target": None, "where": "Whole CV",
            "original": None, "newText": None, "order": None, "orderIds": None,
            "reason": (f"These changes need {lines} more than the page has room for. " if measured
                       else f"These changes make the CV about {lines} longer. ")
                      + "Cut or shorten a less relevant bullet so it stays on one page.",
            "facts": [], "issues": [], "unsupported": [], "warnings": [], "status": "ok",
        })
    must = sum(c["priority"] == "must_fix" for c in cards)
    optional = len(cards) - must
    return {
        "status": "ready" if must == 0 else "needs_changes",
        "mustFix": must,
        "optional": optional,
        "optionalShown": min(optional, MAX_OPTIONAL_SHOWN) if must == 0 else 0,
    }
