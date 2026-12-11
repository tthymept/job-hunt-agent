"""
writer.py
---------
The writer: an agent that rewrites one change's text until it passes every
check. The second agent in the pipeline.

The planner (planner.py) decides WHAT to change and writes a first draft.
Code then checks the draft (planner.check_change_text). A draft that passes
is kept as it is, with no extra calls. A draft that fails (a hard rule, a
claim no fact backs, numbers from two works) goes to the writer, one change
at a time:

    1. The model gets the draft, why the change is wanted, the facts it may
       use, and four tools. All four are plain code it can't argue with:
         check_rules(text)     the user's hard rules, e.g. "no dashes"
         count_lines(text)     estimated lines and how full the last one is
         verify_numbers(text)  numbers and tools no cited fact backs
         lookup_fact(fact_id)  one of this change's cited facts, in full
    2. It checks a draft, rewrites, checks again (at most MAX_ROUNDS turns).
    3. As soon as a version it checked passes every check in CODE, the loop
       stops and uses it: no waiting for the model to say it's done.
       Otherwise it answers "FINAL: <text>".
    4. Code checks the final text again anyway: the agent saying it's done
       doesn't prove it. A text that still fails is shown as "needs your edit".

write_with_critic does the same job without tools: a critic model reads the
draft and lists problems, then one rewrite. The evals compare the two.
"""

import re

from google.genai import types

from job_hunt_agent.cv_tailor import llm
from job_hunt_agent.cv_tailor.claims import unsupported_claims
from job_hunt_agent.cv_tailor.planner import Change, check_change_text, from_one_source, locate
from job_hunt_agent.cv_tailor.rules import CheckContext, check_bullet, check_header_line, estimate_lines, section_kind
from job_hunt_agent.cv_tailor.suggestions import issue_payload

MAX_ROUNDS = 4
FINAL_RE = re.compile(r"FINAL:\s*(.+)", re.S)

TOOLS = types.Tool(function_declarations=[
    types.FunctionDeclaration(
        name="check_rules",
        description="Checks a version of the line against the candidate's hard CV rules. Returns the problems, if any.",
        parameters=types.Schema(type="OBJECT", properties={"text": types.Schema(type="STRING")}, required=["text"]),
    ),
    types.FunctionDeclaration(
        name="count_lines",
        description="Estimates how many lines the text takes on the CV and how full its last line is.",
        parameters=types.Schema(type="OBJECT", properties={"text": types.Schema(type="STRING")}, required=["text"]),
    ),
    types.FunctionDeclaration(
        name="verify_numbers",
        description="Lists numbers and tools in the text that neither the current line nor the cited facts back, "
                    "and says whether its numbers come from different facts.",
        parameters=types.Schema(type="OBJECT", properties={"text": types.Schema(type="STRING")}, required=["text"]),
    ),
    types.FunctionDeclaration(
        name="lookup_fact",
        description="Returns one of this change's cited facts in full.",
        parameters=types.Schema(type="OBJECT", properties={"fact_id": types.Schema(type="INTEGER")}, required=["fact_id"]),
    ),
])


class WriterTools:
    """The four tools, for one change. Facts are limited to the ones it cites."""

    def __init__(self, change: Change, cv: dict, cited: list[dict], original: str | None, ctx: CheckContext):
        self.change, self.cv, self.ctx = change, cv, ctx
        self.cited = {f["id"]: f for f in cited}
        self.original = original or ""
        self.fact_texts = [" ".join([f["text"], *f.get("tools", []), *f.get("metrics", [])]) for f in cited]
        loc = locate(cv, change.target)
        self.kind = section_kind(cv["sections"][loc[0]].get("title")) if loc else "experience"
        entry = cv["sections"][loc[0]]["entries"][loc[1]] if loc and len(loc) >= 2 else {}
        self.entry_name = f"{entry.get('heading') or ''} {entry.get('subheading') or ''}"
        self.log: list[dict] = []
        self.checked: list[str] = []  # every version the model checked, in order

    def check_rules(self, text: str) -> dict:
        if self.change.type == "header":
            found = check_header_line(text, self.ctx)
        else:
            found = [v for v in check_bullet(text, self.kind, self.ctx) if v.severity == "hard"]
        return {"problems": [issue_payload(v)["message"] for v in found]}

    def count_lines(self, text: str) -> dict:
        lines = estimate_lines(text, self.ctx)
        last = len(lines[-1]) if lines else 0
        return {
            "lines": len(lines),
            "characters_per_line": self.ctx.chars_per_line,
            "last_line_characters": last,
            "short_last_line": len(lines) == 2 and last < self.ctx.orphan_fraction * self.ctx.chars_per_line,
        }

    def verify_numbers(self, text: str) -> dict:
        if self.change.type == "header":
            # A header's numbers are its dates, from About me, not claims a fact must back
            return {"not_in_sources": [], "numbers_from_different_facts": False}
        source = " ".join([self.original, self.entry_name, *self.fact_texts])
        return {
            "not_in_sources": unsupported_claims(text, source),
            "numbers_from_different_facts": not from_one_source(text, [self.original, *self.fact_texts]),
        }

    def lookup_fact(self, fact_id) -> dict:
        fact = self.cited.get(int(fact_id or -1))
        return {"text": fact["text"], "project": fact["project"]} if fact else {"error": "Not one of this change's facts."}

    def run(self, calls) -> list[types.Part]:
        parts = []
        for call in calls:
            args = dict(call.args or {})
            if call.name in ("check_rules", "count_lines", "verify_numbers"):
                text = str(args.get("text", ""))
                if text and text not in self.checked:
                    self.checked.append(text)
                result = getattr(self, call.name)(text)
            elif call.name == "lookup_fact":
                result = self.lookup_fact(args.get("fact_id"))
            else:
                result = {"error": f"Unknown tool {call.name}."}
            self.log.append({"tool": call.name, "args": args, "result": short(result)})
            parts.append(types.Part.from_function_response(name=call.name, response={"result": result}))
        return parts


def short(result: dict) -> str:
    """One line about a tool's answer, for the trace."""
    if "problems" in result:
        return "passes" if not result["problems"] else "; ".join(result["problems"])
    if "lines" in result:
        return f"{result['lines']} lines" + (", short last line" if result["short_last_line"] else "")
    if "not_in_sources" in result:
        bad = result["not_in_sources"]
        return ("not backed: " + ", ".join(bad)) if bad else (
            "numbers from different facts" if result["numbers_from_different_facts"] else "all backed")
    return "found" if "text" in result else result.get("error", "")


PROMPT = """You are polishing one line of a student's CV for a job application, so that it
passes every check. Keep what the draft is trying to say.

CHANGE: {kind} at {where}
CURRENT LINE: {original}
DRAFT: {draft}
WHY THIS CHANGE: {reason}
FACTS YOU MAY USE (the only source of numbers, tools and results, with the current line):
{facts}
THE CANDIDATE'S HARD RULES:
{rules}

Work like this: check a version by calling check_rules, count_lines and
verify_numbers on it together, in one turn. If anything fails, write a better
version and check it the same way. Prefer one line; if it
needs two, fill most of the second. Never add a number, tool or result that isn't in
the current line or the facts, and keep each result with the work it belongs to.
When a version passes every check, reply with FINAL: followed by the line and nothing
else. If you can't make it pass, reply with FINAL: and your best version.
"""


def final_text(response) -> str | None:
    match = FINAL_RE.search(response.text or "")
    return match.group(1).strip().strip('"') if match else None


def write_change(change: Change, cv: dict, facts_by_id: dict[int, dict], rule_texts: list[str],
                 ctx: CheckContext, where: str) -> tuple[str, list[dict], int]:
    """(text, tool log, turns) for one change whose draft fails a check."""
    checked = check_change_text(change, change.new_text, cv, facts_by_id, ctx)
    tools = WriterTools(change, cv, checked.cited, checked.original, ctx)
    prompt = PROMPT.format(
        kind=change.type, where=where, original=checked.original or "(a new line)", draft=change.new_text,
        reason=change.reason, rules="\n".join(f"- {r}" for r in rule_texts) or "(none)",
        facts="\n".join(f"#{f['id']} {f['text']}" for f in checked.cited) or "(none: use only the current line)",
    )
    contents = [types.Content(role="user", parts=[types.Part(text=prompt)])]
    config = types.GenerateContentConfig(
        temperature=0.3, tools=[TOOLS],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    model = llm.MODELS["writer"]
    for turn in range(1, MAX_ROUNDS + 1):
        response = llm.generate(model, contents, config)
        calls = response.function_calls or []
        if not calls:
            return final_text(response) or change.new_text, tools.log, turn
        contents.append(response.candidates[0].content)
        contents.append(types.Content(role="user", parts=tools.run(calls)))
        # Stop as soon as a version it checked passes in code (the newest first)
        for text in reversed(tools.checked):
            if text != change.new_text and check_change_text(change, text, cv, facts_by_id, ctx).passes:
                return text, tools.log, turn
    # Out of turns: one last answer, without tools
    contents.append(types.Content(role="user", parts=[types.Part(text="Reply now with FINAL: and your best version.")]))
    response = llm.generate(model, contents, types.GenerateContentConfig(temperature=0.3))
    return final_text(response) or change.new_text, tools.log, MAX_ROUNDS + 1


# ---------------------------------------------------------------------------
# WITHOUT TOOLS -- a critic model instead, for comparison in the evals
# ---------------------------------------------------------------------------
CRITIC_PROMPT = """You are reviewing one line of a student's CV against their rules.

LINE: {draft}
CURRENT LINE IT REPLACES: {original}
FACTS IT MAY USE: {facts}
RULES:
{rules}

List every problem: a broken rule, a line that's too long or leaves a short second line
(about {chars} characters fit on a line), or a number or tool not in the current line or
the facts. Reply "NO PROBLEMS" if there are none."""

REWRITE_PROMPT = """Rewrite this CV line to fix the problems below, keeping what it says and using
only the current line and the facts for numbers, tools and results.

LINE: {draft}
CURRENT LINE IT REPLACES: {original}
FACTS: {facts}
PROBLEMS: {problems}

Reply with FINAL: followed by the line and nothing else."""


def write_with_critic(change: Change, cv: dict, facts_by_id: dict[int, dict], rule_texts: list[str],
                      ctx: CheckContext, where: str) -> tuple[str, list[dict], int]:
    """A critic reads the draft and lists problems in words, then one rewrite."""
    checked = check_change_text(change, change.new_text, cv, facts_by_id, ctx)
    fields = {
        "draft": change.new_text, "original": checked.original or "(a new line)",
        "facts": "; ".join(f["text"] for f in checked.cited) or "(none)",
    }
    config = types.GenerateContentConfig(temperature=0.3)
    critique = llm.generate(llm.MODELS["writer"], CRITIC_PROMPT.format(
        **fields, rules="\n".join(f"- {r}" for r in rule_texts), chars=ctx.chars_per_line), config).text or ""
    log = [{"tool": "critic", "args": {}, "result": critique.strip()[:200]}]
    if "NO PROBLEMS" in critique.upper():
        return change.new_text, log, 1
    response = llm.generate(llm.MODELS["writer"], REWRITE_PROMPT.format(**fields, problems=critique), config)
    return final_text(response) or change.new_text, log, 2
