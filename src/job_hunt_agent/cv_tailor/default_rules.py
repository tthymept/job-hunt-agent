"""
default_rules.py
----------------
The rule pack every user starts with, from docs/cv-tailoring/cv-revision-behavior.md
(sections 3-5), written in general terms. Rules naming the user's own projects
("lead with project X") belong in their own rules, not here: this file is public.

Each rule has two parts:
    rule_text  what the LLM is told (every active rule goes into the prompts)
    check_fn   the check in rules.py that verifies it in code, if one exists

    kind "hard"  must hold. Checked by code, or (for the honesty rules) from a
                 later step: see rules.NOT_CHECKABLE_YET.
    kind "soft"  a style preference. Some have a check that shows an amber
                 badge; the rest are instructions for the LLM only.

`key` never changes: it's how a user's saved copy of a default rule is matched
back to this file. Adding a rule here gives it to every user the next time
their rules load.
"""

from job_hunt_agent.cv_tailor.rules import DEFAULT_INFLATED_WORDS, DEFAULT_SKILL_ALIASES, CheckContext

_CTX = CheckContext()  # the checks' built-in settings, the starting point for each rule's params

# What the JD parser (step 5) sorts jobs into, from behaviour spec §5
COMPANY_TYPES = {
    "tech_ai": "Tech product, AI/LLM",
    "bi_analytics": "BI / analytics engineering",
    "ai_research": "AI research / model teams",
    "finance": "Banks / finance",
    "telecom_hardware": "Telecom / hardware",
    "energy_industrial": "Energy / industrial",
    "it_consulting": "IT services / consulting",
}


def rule(key, kind, text, check_fn=None, params=None, scope="all"):
    return {
        "rule_key": key, "kind": kind, "rule_text": text, "check_fn": check_fn,
        "params": params or {}, "scope": scope,
    }


DEFAULT_RULES = [
    # --- Hard, checked by code (rules.py) ---
    rule("no_colons", "hard",
         "No colons or semicolons inside bullets. Labels in Skills or Education (e.g. 'Programming:') are fine.",
         check_fn="no_colons"),
    rule("no_dashes", "hard", "No em or en dashes. Use a plain hyphen.", check_fn="no_dashes"),
    rule("max_two_lines", "hard",
         "Each bullet is at most 2 lines, ideally 1. No short second line: tighten it to 1 line or let it fill 2.",
         check_fn="max_two_lines",
         params={"chars_per_line": _CTX.chars_per_line, "orphan_fraction": _CTX.orphan_fraction}),
    rule("repeated_verb", "hard",
         "Vary the action verbs: no verb opens more than one bullet if possible, and never three.",
         check_fn="repeated_verb"),
    rule("skills_backed", "hard", "Every skill listed in Skills is shown by at least one bullet.",
         check_fn="skills_backed", params={"skill_aliases": dict(DEFAULT_SKILL_ALIASES)}),
    rule("header_format", "hard",
         "Header line: 'Focus A · Focus B | Summer 2027 (May - Jul)'. Use short focus areas that match the "
         "roles applied for, not the pasted job title, and dates that match the application form.",
         check_fn="header_format"),

    # --- Hard, checked from a later step (rules.NOT_CHECKABLE_YET) ---
    rule("one_page", "hard", "The CV fits on one page. Adding a bullet means cutting one elsewhere."),
    rule("own_work_only", "hard", "Claim only your own work. For a group project, state exactly your part."),
    rule("no_unused_tools", "hard", "Never list a tool you haven't used."),
    rule("explainable_metrics", "hard", "No metric you couldn't explain in an interview."),
    rule("confirm_new_claims", "hard",
         "Never add a claim that isn't in a confirmed fact. Flag it for the user to confirm first."),
    rule("academic_standing", "hard",
         "Describe academic standing as current standing (e.g. 'First-Class Honours standing'), not an awarded degree."),
    rule("contact_line", "hard", "Contact line: the local phone number first for roles in that country."),

    # --- Soft, with a style check (amber badges) ---
    rule("starts_with_verb", "soft", "Open each bullet with a past-tense action verb.", check_fn="starts_with_verb"),
    rule("has_metric", "soft", "Quantify every bullet where there's an honest number.", check_fn="has_metric"),
    rule("inflated_words", "soft", "No inflated, unverifiable or AI-sounding words.",
         check_fn="inflated_words", params={"inflated_words": list(DEFAULT_INFLATED_WORDS)}),
    rule("section_order", "soft",
         "Section order: Education, Skills, Work Experience, Projects, Awards. Put leadership first only for "
         "leadership-heavy programmes.",
         check_fn="section_order"),

    # --- Soft, instructions for the LLM ---
    rule("bullet_shape", "soft",
         "Bullet shape: action verb + what was built + key tech or method + measurable result, as one plain sentence."),
    rule("plain_wording", "soft",
         "Plain, natural wording a person would write: no buzzwords or jargon the user couldn't explain."),
    rule("most_relevant_first", "soft",
         "Put the most JD-relevant project first. Trim the least relevant one to 1-2 bullets to free up lines."),
    rule("rename_sections", "soft",
         "Rename a section to match the job's domain when it helps (e.g. 'Data Engineering' to 'Data & Analytics' "
         "for BI roles)."),
    rule("two_strong_cocurriculars", "soft", "For technical roles, two strong co-curriculars beat four thin ones."),
    rule("review_style", "soft",
         "Give a short prioritised change list, not a rewrite: exact replacement text, a one-line reason tied to "
         "the JD, and must-fix or optional for each. If nothing major is wrong, say it's ready to send and leave "
         "it alone."),

    # --- Soft, only for one company type (behaviour spec §5) ---
    rule("lead_tech_ai", "soft",
         "Lead with hands-on LLM and agent projects (tool calling, MCP, full-stack apps). Demote research detail.",
         scope="company_type:tech_ai"),
    rule("lead_bi_analytics", "soft",
         "Lead with text-to-SQL and analytics work over business data, and data quality testing (CI, pytest). "
         "Describe web apps as internal portals. Demote data ingestion detail.",
         scope="company_type:bi_analytics"),
    rule("lead_ai_research", "soft",
         "Lead with evaluation rigour: eval sets, benchmarking models, leakage and seed-variance findings. "
         "Demote business and web deployment bullets.",
         scope="company_type:ai_research"),
    rule("lead_finance", "soft",
         "Lead with finance data work (master data, exchange rates, Power BI) and finance-related agents. "
         "Demote pure web or AI infrastructure detail.",
         scope="company_type:finance"),
    rule("lead_telecom_hardware", "soft",
         "Lead with relevant coursework (DSA, Signals and Systems) and signal-data or 1-D CNN work. "
         "Cut web app projects to 1-2 bullets.",
         scope="company_type:telecom_hardware"),
    rule("lead_energy_industrial", "soft",
         "Lead with industrial and plant data work, then fault prediction, and Microsoft Fabric / Power BI. "
         "Demote web app bullets.",
         scope="company_type:energy_industrial"),
    rule("lead_it_consulting", "soft",
         "Lead with full-stack delivery and production reliability. Demote research.",
         scope="company_type:it_consulting"),
]

DEFAULTS_BY_KEY = {r["rule_key"]: r for r in DEFAULT_RULES}


def missing_defaults(existing_keys: set[str]) -> list[dict]:
    """Default rules the user doesn't have yet: all of them the first time, and
    any added to this file since."""
    return [r for r in DEFAULT_RULES if r["rule_key"] not in existing_keys]


def is_edited(row: dict) -> bool:
    """Whether a default rule's text or settings differ from this file's."""
    default = DEFAULTS_BY_KEY.get(row.get("rule_key"))
    if default is None:
        return False
    return row["rule_text"] != default["rule_text"] or (row.get("params") or {}) != default["params"]


MAX_LIST_ITEMS = 300
MAX_ITEM_CHARS = 80
NUMBER_LIMITS = {"chars_per_line": (40, 250), "orphan_fraction": (0.0, 0.9)}


def check_params(rule_key: str | None, params: dict) -> dict:
    """The params a user may save for a default rule: the same names and types
    as the default's, within limits. Raises ValueError with a message for the UI."""
    default = DEFAULTS_BY_KEY.get(rule_key, {}).get("params") or {}
    if set(params) - set(default):
        raise ValueError(f"Unknown setting: {', '.join(sorted(set(params) - set(default)))}")
    cleaned = {}
    for name, value in params.items():
        expected = default[name]
        if isinstance(expected, (int, float)) and not isinstance(expected, bool):
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise ValueError(f"{name} must be a number")
            low, high = NUMBER_LIMITS.get(name, (float("-inf"), float("inf")))
            if not low <= value <= high:
                raise ValueError(f"{name} must be between {low} and {high}")
            cleaned[name] = type(expected)(value)
        elif isinstance(expected, list):
            cleaned[name] = clean_words(value, name)
        elif isinstance(expected, dict):
            if not isinstance(value, dict) or len(value) > MAX_LIST_ITEMS:
                raise ValueError(f"{name} must be a list of skills with their other words")
            cleaned[name] = {k.strip(): clean_words(v, name) for k, v in value.items() if k.strip()}
    return cleaned


def clean_words(value, name: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError(f"{name} must be a list of words")
    words = [v.strip() for v in value if v.strip()]
    if len(words) > MAX_LIST_ITEMS or any(len(w) > MAX_ITEM_CHARS for w in words):
        raise ValueError(f"{name} has too many or too long entries")
    return words
