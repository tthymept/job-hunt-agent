"""
rules.py
--------
Rule checks for CV bullets, written as plain code with no LLM. Every check here
is exact, free and gives the same answer every time, so the LLM never has to
judge these rules. The rules come from docs/cv-tailoring/cv-revision-behavior.md
(sections 3 and 4).

Works on the cv_structure shape from extract_agent.py
(sections -> entries -> bullets).

    check_bullet(text, kind)  -> problems with one bullet on its own
    check_cv(cv)              -> every problem in a whole CV, including the
                                 ones that compare bullets (repeated verbs,
                                 skills with no bullet behind them)

Rules that need data this module doesn't have yet (the fact bank, a rendered
PDF) are listed in NOT_CHECKABLE_YET, so an eval reports them as unchecked
rather than passed.

Rule ids are stable: step 4 stores them per user in the database.
"""

import re
from dataclasses import dataclass, field, replace

from job_hunt_agent.cv_tailor import measure

HARD = "hard"
SOFT = "soft"


@dataclass(frozen=True)
class Violation:
    rule_id: str
    severity: str                                 # HARD or SOFT
    message: str                                  # short, shown on the badge
    where: str | None = None                      # "Internship Experience › EGCO › bullet 2"
    location: tuple[int, int, int] | None = None  # (section, entry, bullet) indexes


# Rejected in past revisions (behaviour spec §4), then common AI-sounding
# buzzwords (§6: "no buzzwords"). Editable per user from step 4.
DEFAULT_INFLATED_WORDS = [
    "trusted", "all Thai households", "replaced",
    "leveraged", "leveraging", "spearheaded", "seamless", "seamlessly", "robust",
    "cutting-edge", "state-of-the-art", "synergy", "utilized", "utilizing",
    "passionate", "innovative", "world-class",
]

# skill -> other words in a bullet that show it
DEFAULT_SKILL_ALIASES = {
    "git": ["GitHub"],
    "postgresql": ["Postgres"],
    "ci/cd": ["CI"],
    "llm evaluation": ["eval"],
    "llm agents": ["agent"],
    "tool calling": ["tool"],
    "pytorch": ["CNN"],
}


@dataclass
class CheckContext:
    """How the checks run for one user. The field names match the `params` of
    the rules in default_rules.py, so a user's saved settings drop straight in
    (see context_from_rules)."""
    # A greedy word wrap at 113 characters reproduces every line break in
    # examples/cv.pdf. The estimate used when the CV's layout isn't known.
    chars_per_line: int = 113
    # A second line shorter than this share of a line is an orphan
    orphan_fraction: float = 0.25
    inflated_words: list[str] = field(default_factory=lambda: list(DEFAULT_INFLATED_WORDS))
    skill_aliases: dict[str, list[str]] = field(default_factory=lambda: dict(DEFAULT_SKILL_ALIASES))
    # The check ids to run (keys of BULLET_CHECKS and CV_CHECKS). None runs them all.
    active: set[str] | None = None
    # The CV's layout, read from its PDF (measure.read_layout). When known,
    # lines are measured in its font and width instead of estimated.
    layout: dict | None = None

    def runs(self, check_id: str) -> bool:
        return self.active is None or check_id in self.active


# Rules checked by code outside the text checks: one page is measured from
# the CV's PDF (measure.py) by the plan's line budget and by Finish review
CHECKED_ELSEWHERE = {"one_page"}

# Hard rules from the spec that can't be checked from the CV text alone yet
NOT_CHECKABLE_YET = {
    "own_work_only": "needs the fact bank (step 3)",
    "no_unused_tools": "needs the fact bank (step 3)",
    "explainable_metrics": "needs the fact bank (step 3)",
    "confirm_new_claims": "needs the fact bank (step 3)",
    "academic_standing": "needs the eligibility profile (step 5)",
    "contact_line": "the CV structure has no contact line yet",
}


# ---------------------------------------------------------------------------
# SECTION KINDS -- which rules apply depends on what a section holds
# ---------------------------------------------------------------------------
# First match wins: "Projects Experiences" is projects, not experience
SECTION_KINDS = [
    ("skills", ("skill", "proficienc")),
    ("education", ("education", "coursework")),
    ("projects", ("project",)),
    ("experience", ("experience", "employment", "work", "intern")),
    ("awards", ("award", "achievement", "leadership", "co-curricular", "activit")),
]

# Behaviour spec §3: Education → Skills → Work Experience → Projects → Awards
DEFAULT_SECTION_ORDER = ["education", "skills", "experience", "projects", "awards"]

# Sections made of sentences about what you did. Skills and education are
# label lines ("Programming: ...", "Cumulative GPA: ..."), where colons are fine.
STORY_KINDS = {"experience", "projects", "awards", "other"}
# Sections where every bullet should open with a verb and carry a number
WORK_KINDS = {"experience", "projects"}


def section_kind(title: str | None) -> str:
    t = (title or "").lower()
    for kind, words in SECTION_KINDS:
        if any(w in t for w in words):
            return kind
    return "other"


# ---------------------------------------------------------------------------
# ONE BULLET AT A TIME
# ---------------------------------------------------------------------------
def wrap_lines(text: str, ctx: CheckContext) -> list[str]:
    """The lines a bullet takes, wrapped the way a word processor would:
    measured in the CV's own font and width when its layout is known
    (measure.py), otherwise estimated from its number of characters."""
    if ctx.layout:
        return measure.wrap(text, ctx.layout)
    return measure.guess_wrap(text, ctx.chars_per_line)


def last_line_fill(lines: list[str], ctx: CheckContext) -> float:
    """How full the last line is, 0 to 1."""
    if not lines:
        return 0.0
    if ctx.layout:
        return measure.fill(lines[-1], ctx.layout)
    return len(lines[-1]) / ctx.chars_per_line


def page_room(ctx: CheckContext) -> int:
    """Whole lines free at the bottom of the page: how many a plan may add.
    0 when the layout isn't known (the CV may not get longer at all) or the
    CV is already over a page."""
    if not ctx.layout or ctx.layout["pages"] != 1:
        return 0
    return max(0, int(ctx.layout["spareLines"]))


def with_layout(ctx: CheckContext, layout: dict | None) -> CheckContext:
    """The same checks, measuring lines with this layout (if there is one)."""
    return replace(ctx, layout=layout) if layout else ctx


def check_no_colons(text: str, ctx: CheckContext) -> list[Violation]:
    found = []
    if ":" in text:
        found.append(Violation("no_colons", HARD, "Colon inside a bullet"))
    if ";" in text:
        found.append(Violation("no_colons", HARD, "Semicolon inside a bullet"))
    return found


def check_no_dashes(text: str, ctx: CheckContext) -> list[Violation]:
    if re.search(r"[—–]", text):
        return [Violation("no_dashes", HARD, "Em or en dash: use a plain hyphen")]
    return []


def check_max_two_lines(text: str, ctx: CheckContext) -> list[Violation]:
    lines = wrap_lines(text, ctx)
    if len(lines) > 2:
        return [Violation("max_two_lines", HARD, f"{'' if ctx.layout else 'About '}{len(lines)} lines (max 2)")]
    filled = last_line_fill(lines, ctx)
    if len(lines) == 2 and filled < ctx.orphan_fraction:
        detail = f"fills {filled:.0%} of the line" if ctx.layout else f"{len(lines[1])} characters"
        return [Violation("max_two_lines", HARD, f"Short second line ({detail}): tighten to 1 line or fill 2")]
    return []


def check_inflated_words(text: str, ctx: CheckContext) -> list[Violation]:
    found = []
    for phrase in ctx.inflated_words:
        if re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text, re.IGNORECASE):
            found.append(Violation("inflated_words", SOFT, f"'{phrase}' sounds inflated or AI-written"))
    return found


# Past tenses that don't end in -ed
IRREGULAR_VERBS = {
    "began", "brought", "built", "cut", "drew", "drove", "gave", "grew", "held", "kept",
    "made", "ran", "rebuilt", "sold", "spun", "taught", "took", "won", "wrote",
}


def opening_verb(text: str) -> str | None:
    """The bullet's first word when it reads as a past-tense action verb."""
    match = re.match(r"\s*([A-Za-z][A-Za-z-]*)", text)
    if not match:
        return None
    word = match.group(1)
    if word.lower().endswith("ed") or word.lower() in IRREGULAR_VERBS:
        return word.capitalize()
    return None


def check_starts_with_verb(text: str, ctx: CheckContext) -> list[Violation]:
    if opening_verb(text) is None:
        return [Violation("starts_with_verb", SOFT, "Doesn't open with an action verb")]
    return []


def check_has_metric(text: str, ctx: CheckContext) -> list[Violation]:
    if not re.search(r"\d", text):
        return [Violation("has_metric", SOFT, "No number: quantify it if there's an honest one")]
    return []


# rule id -> (check, the section kinds it applies to)
BULLET_CHECKS = {
    "no_colons": (check_no_colons, STORY_KINDS),
    "no_dashes": (check_no_dashes, STORY_KINDS | {"skills", "education"}),
    "max_two_lines": (check_max_two_lines, STORY_KINDS),
    "inflated_words": (check_inflated_words, STORY_KINDS | {"education"}),
    "starts_with_verb": (check_starts_with_verb, WORK_KINDS),
    "has_metric": (check_has_metric, WORK_KINDS),
}


def check_bullet(text: str, kind: str = "experience", ctx: CheckContext | None = None) -> list[Violation]:
    """Problems with one bullet on its own. kind is its section's kind (see
    section_kind), since colons are fine in Skills but not in Experience."""
    ctx = ctx or CheckContext()
    found = []
    for check_id, (check, kinds) in BULLET_CHECKS.items():
        if kind in kinds and ctx.runs(check_id):
            found += check(text, ctx)
    return found


# ---------------------------------------------------------------------------
# THE WHOLE CV -- rules that compare bullets with each other
# ---------------------------------------------------------------------------
def bullet_name(section: dict, entry: dict, index: int) -> str:
    """A readable location: "Internship Experience › EGCO › bullet 2"."""
    title = (section.get("title") or "Untitled section").strip().title()
    heading = (entry.get("heading") or "").strip()
    return f"{title} › {heading} › bullet {index + 1}" if heading else f"{title} › bullet {index + 1}"


def walk_bullets(cv: dict):
    """Yields (location, where, kind, text) for every bullet in the CV."""
    for si, section in enumerate(cv.get("sections", [])):
        kind = section_kind(section.get("title"))
        for ei, entry in enumerate(section.get("entries", [])):
            for bi, text in enumerate(entry.get("bullets") or []):
                yield (si, ei, bi), bullet_name(section, entry, bi), kind, text


def check_repeated_verbs(cv: dict, ctx: CheckContext) -> list[Violation]:
    """Behaviour spec §3: no verb should open more than one bullet if possible
    (soft), and a verb opening 3 or more is always flagged (hard)."""
    by_verb = {}
    for location, where, kind, text in walk_bullets(cv):
        verb = opening_verb(text) if kind in STORY_KINDS else None
        if verb:
            by_verb.setdefault(verb, []).append((location, where))

    found = []
    for verb, uses in by_verb.items():
        if len(uses) < 2:
            continue
        severity = HARD if len(uses) >= 3 else SOFT
        for location, where in uses:
            others = [w for loc, w in uses if loc != location]
            found.append(Violation(
                "repeated_verb", severity,
                f"'{verb}' also opens {'; '.join(others)}" if len(others) == 1
                else f"'{verb}' opens {len(uses)} bullets",
                where, location,
            ))
    return found


# Words after a skill that mean it's a spoken language: "Thai (native)"
LANGUAGE_LEVELS = {"native", "fluent", "conversational", "basic", "intermediate", "proficient", "business"}
# Skills lines that aren't tools or methods, so no bullet is expected to show them
SKIP_SKILL_HEADINGS = ("soft", "community", "outreach", "interpersonal", "interest")


def split_top_level(line: str) -> list[str]:
    """Splits on commas that aren't inside parentheses."""
    parts, depth, current = [], 0, ""
    for char in line:
        depth += (char == "(") - (char == ")")
        if char == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    parts.append(current)
    return [p.strip() for p in parts if p.strip()]


def skill_items(line: str) -> list[str]:
    """"Python (pandas, NumPy), SQL, Thai (native)" -> ["Python", "pandas", "NumPy", "SQL"]."""
    match = re.match(r"\s*([^:,()]{1,40}):\s*(.*)", line)
    label, rest = (match.group(1), match.group(2)) if match else ("", line)
    if label.strip().lower() in ("language", "languages"):
        return []
    items = []
    for part in split_top_level(rest):
        inner = re.match(r"(.*?)\s*\((.*)\)\s*$", part)
        if not inner:
            items.append(part)
            continue
        name, extras = inner.group(1).strip(), [e.strip() for e in inner.group(2).split(",")]
        if all(e.lower() in LANGUAGE_LEVELS for e in extras):
            continue
        items += [name] + extras
    return [i for i in items if i]


def mentions(text: str, phrase: str) -> bool:
    """Whether lowercase text names the phrase. Long names may take an ending
    ("Docker" in "Dockerised", "Embeddings" in "embedding"); short ones must be
    a whole word ("SQL" isn't in "SQLite", "C" isn't in "CNN")."""
    p = phrase.lower().strip()
    if len(p) > 4 and p.endswith("s"):
        p = p[:-1]
    end = "" if len(p) >= 4 else r"(?![a-z0-9+#])"
    return re.search(rf"(?<![a-z0-9]){re.escape(p)}{end}", text) is not None


NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")


def numbers(text: str) -> set[str]:
    """Every number in the text, commas dropped: "240M+ rows, 1,111 items" -> {"240", "1111"}."""
    return {n.replace(",", "") for n in NUMBER_RE.findall(text)}


def check_skills_backed(cv: dict, ctx: CheckContext) -> list[Violation]:
    """Behaviour spec §4: anything in Skills should appear in a bullet. The
    entry headings count too, e.g. a tech-stack line under a job title."""
    evidence = []
    for section in cv.get("sections", []):
        if section_kind(section.get("title")) == "skills":
            continue
        for entry in section.get("entries", []):
            evidence += [entry.get("heading") or "", entry.get("subheading") or ""]
            evidence += entry.get("bullets") or []
    evidence_text = " ".join(evidence).lower()

    found = []
    for si, section in enumerate(cv.get("sections", [])):
        if section_kind(section.get("title")) != "skills":
            continue
        for ei, entry in enumerate(section.get("entries", [])):
            if any(w in (entry.get("heading") or "").lower() for w in SKIP_SKILL_HEADINGS):
                continue
            for bi, line in enumerate(entry.get("bullets") or []):
                for skill in skill_items(line):
                    names = [skill] + ctx.skill_aliases.get(skill.lower(), [])
                    if not any(mentions(evidence_text, n) for n in names):
                        found.append(Violation(
                            "skills_backed", HARD, f"'{skill}' is in Skills but no bullet shows it",
                            bullet_name(section, entry, bi), (si, ei, bi),
                        ))
    return found


def check_section_order(cv: dict, ctx: CheckContext) -> list[Violation]:
    kinds = [section_kind(s.get("title")) for s in cv.get("sections", [])]
    ranks = [DEFAULT_SECTION_ORDER.index(k) for k in kinds if k in DEFAULT_SECTION_ORDER]
    if ranks != sorted(ranks):
        return [Violation(
            "section_order", SOFT,
            "Sections aren't in the usual order (Education, Skills, Experience, Projects, Awards). "
            "Fine for leadership-heavy programmes.",
        )]
    return []


# "AI Engineering · Data Engineering | Summer 2027 (May - Jul)"
HEADER_RE = re.compile(
    r"(?P<focus>[^|]+?) \| (?:Summer|Winter|Spring|Autumn|Fall) \d{4} \([A-Z][a-z]{2} - [A-Z][a-z]{2}\)"
)


def check_header_line(text: str, ctx: CheckContext | None = None) -> list[Violation]:
    match = HEADER_RE.fullmatch(text.strip())
    if not match:
        return [Violation(
            "header_format", HARD,
            "Header should look like 'Focus A · Focus B | Summer 2027 (May - Jul)'", "Header line",
        )]
    focus = [f.strip() for f in match.group("focus").split("·")]
    # "&" and "and" join words, they aren't words: "Back-End & AI Engineering" is 3
    words = lambda f: [w for w in f.split() if w.lower() not in ("&", "and")]
    if len(focus) > 3 or any(len(words(f)) > 3 for f in focus):
        return [Violation(
            "header_format", HARD,
            "Header focus areas are too long: use short focus areas, not the job title", "Header line",
        )]
    return []


def check_header(cv: dict, ctx: CheckContext) -> list[Violation]:
    # The CV structure gets a header_line in step 8; until then there's nothing to check
    header = cv.get("header_line")
    return check_header_line(header, ctx) if header else []


CV_CHECKS = {
    "repeated_verb": check_repeated_verbs,
    "skills_backed": check_skills_backed,
    "section_order": check_section_order,
    "header_format": check_header,
}


def check_cv(cv: dict, ctx: CheckContext | None = None) -> list[Violation]:
    """Every problem in the CV: each bullet on its own, then the rules that
    compare bullets."""
    ctx = ctx or CheckContext()
    found = []
    for location, where, kind, text in walk_bullets(cv):
        for v in check_bullet(text, kind, ctx):
            found.append(Violation(v.rule_id, v.severity, v.message, where, location))
    for check_id, check in CV_CHECKS.items():
        if ctx.runs(check_id):
            found += check(cv, ctx)
    return found


# ---------------------------------------------------------------------------
# A USER'S RULES -- rows of the user_rules table (see default_rules.py)
# ---------------------------------------------------------------------------
def context_from_rules(rows: list[dict]) -> CheckContext:
    """The CheckContext for a user's saved rules: only the active rules' checks
    run, and each rule's params (e.g. chars_per_line) replace the defaults."""
    ctx = CheckContext(active=set())
    for row in rows:
        check_id = row.get("check_fn")
        if not check_id or not row.get("active"):
            continue
        ctx.active.add(check_id)
        for name, value in (row.get("params") or {}).items():
            if hasattr(ctx, name):
                setattr(ctx, name, value)
    # Saved aliases are typed by the user: key them the way check_skills_backed looks them up
    ctx.skill_aliases = {k.lower(): v for k, v in ctx.skill_aliases.items()}
    return ctx


def rules_for_prompt(rows: list[dict], company_type: str | None = None) -> list[str]:
    """The text of every active rule that applies to this job, for an LLM
    prompt: rules for all jobs, plus the ones for this company type."""
    wanted = {"all", f"company_type:{company_type}"} if company_type else {"all"}
    return [r["rule_text"] for r in rows if r.get("active") and r.get("scope", "all") in wanted]
