"""
facts.py
--------
The fact bank: small, true, standalone facts about the user, each traced to
where it came from. Later steps may only write claims that a confirmed fact
backs up.

Seeding from the CV is the only LLM part:

    LLM:  split each CV line into atomic facts (one claim each)
    code: drop any fact with a number the line doesn't have, or a tool its
          line and entry never mention (an invented claim)

Every seeded fact starts unconfirmed. The user confirms, edits or deletes each
one on the My CV page; nothing here marks a seeded fact as true.

Database access stays in api.py, like every other table.
"""

from dataclasses import dataclass

from pydantic import BaseModel

from job_hunt_agent.cv_tailor.llm import Usage, call_structured
from job_hunt_agent.cv_tailor.rules import mentions, numbers, walk_bullets


class CandidateFact(BaseModel):
    line_id: str           # the CV line it came from, e.g. "L4"
    text: str
    tools: list[str]
    metrics: list[str]


class CandidateFacts(BaseModel):
    facts: list[CandidateFact]


@dataclass
class SourceLine:
    id: str
    text: str     # the CV line itself
    where: str    # "Internship Experience › EGCO › bullet 2"
    entry: str    # the entry's heading, subheading and dates, e.g. a job title, its tech stack, "May 2026 - Jul 2026"
    project: str  # the entry's name, which groups its facts: "Data Engineering Intern, EGCO"


def source_lines(cv: dict, skip_texts: set[str] = frozenset()) -> list[SourceLine]:
    """The CV lines facts can come from: everything but the Skills section
    (a skills list is a claim to check, not a fact). Lines in skip_texts were
    read before and are left out."""
    lines = []
    sections = cv.get("sections", [])
    for (si, ei, _), where, kind, text in walk_bullets(cv):
        if kind == "skills" or text in skip_texts:
            continue
        section, entry = sections[si], sections[si]["entries"][ei]
        context = " | ".join(p for p in (entry.get("heading"), entry.get("subheading"), entry.get("dates")) if p)
        # Set here rather than by the LLM, so facts from one entry always group together.
        # Extraction sometimes folds the subheading into the heading after a " | ".
        project = (entry.get("heading") or section.get("title") or "Other").split(" | ")[0].strip()
        lines.append(SourceLine(f"L{len(lines) + 1}", text, where, context, project))
    return lines


SEED_PROMPT = """You are building a fact bank from a student's CV: small, true, standalone facts
that a CV writer may later use for job applications.

Turn each CV line below into facts: one fact per separate piece of work.
Keep the results of a piece of work in the same fact (a line saying a pipeline
cut compute 86% and runtime 37% is ONE fact). Split a line only when it
describes separate pieces of work. Most lines give exactly one fact.

Rules:
- Use only what the line states. Never add a number, tool, result or detail it
  doesn't have. Keep every number exactly as written.
- Write each fact like a CV line: start with the past-tense verb, with no subject
  ("Built a pipeline...", never "The student built..."). It must make sense on its
  own: name the project or system instead of writing "it".
- Education: use the entry's dates. A course still in progress ("- Present", or an
  expected graduation) is current standing: "Studying a Bachelor of ... (GPA 4.60 /
  5.00, graduating May 2029)", never "Completed" or "Graduated". A course with an
  end date in the past is finished: "Completed ...".
- tools: only the tools, languages, frameworks and platforms this fact's own text
  names. Don't add tools from the entry's tech-stack line unless the fact names them.
- metrics: each number or measurable result in the fact, as written (e.g. "86%",
  "240M+ rows", "one day to 5 minutes"). Empty if there is none.
- line_id: the id of the line the fact came from.

CV LINES (id [entry] text):
{lines}
"""


def build_prompt(lines: list[SourceLine]) -> str:
    return SEED_PROMPT.format(lines="\n".join(f"{l.id} [{l.entry}] {l.text}" for l in lines))


def check_candidates(candidates: list[CandidateFact], lines: list[SourceLine]) -> tuple[list[dict], list[dict]]:
    """(kept, dropped). Kept facts are rows ready for fact_bank (without user_id).
    Each dropped one says why, so a bad seed run can be looked into."""
    by_id = {l.id: l for l in lines}
    kept, dropped, seen = [], [], set()
    for c in candidates:
        line = by_id.get(c.line_id)
        if line is None:
            dropped.append({"text": c.text, "reason": f"unknown line {c.line_id}"})
            continue
        source = f"{line.text} {line.entry}"
        invented = numbers(" ".join([c.text, *c.metrics])) - numbers(source)
        if invented:
            dropped.append({"text": c.text, "reason": f"numbers not in the CV line: {', '.join(sorted(invented))}"})
            continue
        text = c.text.strip()
        unknown_tools = [t for t in c.tools if not mentions(source.lower(), t)]
        if any(mentions(text.lower(), t) for t in unknown_tools):
            dropped.append({"text": text, "reason": f"tools not in the CV line: {', '.join(unknown_tools)}"})
            continue
        if not text or text.lower() in seen:
            continue
        seen.add(text.lower())
        kept.append({
            "project_or_role": line.project,
            "text": text,
            # Only tools the fact itself names: a job's whole tech stack isn't
            # evidence that each piece of work used every tool in it
            "tools": [t.strip() for t in c.tools if t.strip() and mentions(text.lower(), t)],
            "metrics": [m.strip() for m in c.metrics if m.strip()],
            "source_type": "cv",
            "source_ref": line.where,
            "source_text": line.text,
            "confirmed": False,
        })
    return kept, dropped


def find_facts(cv: dict, skip_texts: set[str] = frozenset()) -> tuple[list[dict], list[dict], Usage]:
    """Candidate facts from every CV line not read before: (kept, dropped, usage).
    One LLM call for the whole CV."""
    lines = source_lines(cv, skip_texts)
    if not lines:
        return [], [], Usage()
    parsed, usage = call_structured("fact_seed", build_prompt(lines), CandidateFacts)
    kept, dropped = check_candidates(parsed.facts, lines)
    return kept, dropped, usage
