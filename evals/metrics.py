"""
metrics.py
----------
Scores one pipeline output against one case. All code, no LLM judge, so a
score means the same thing on every run.

Only "story" bullets are scored (Experience, Projects, Awards...): the lines
that tailoring rewrites. Skills and Education lines are left out.
"""

from difflib import SequenceMatcher

from job_hunt_agent.cv_tailor.rules import HARD, STORY_KINDS, CheckContext, check_cv, mentions, numbers, walk_bullets

# A changed bullet "came from" the master bullet it matches best, if at least this close
SOURCE_MATCH = 0.5

# Tools a rewrite might add without the CV backing them. A tool counts as
# supported if the master CV or one of your confirmed facts mentions it.
TOOL_VOCAB = [
    # (R and Go are left out: as words they turn up in ordinary text, e.g. "R&D", "go-to")
    "Python", "SQL", "Java", "C", "C++", "C#", "Rust", "Scala", "JavaScript", "TypeScript",
    "pandas", "NumPy", "scikit-learn", "PyTorch", "TensorFlow", "Keras", "XGBoost", "Hugging Face",
    "LangChain", "LangGraph", "LlamaIndex", "OpenAI", "Gemini", "Claude", "MCP", "RAG",
    "Spark", "PySpark", "Kafka", "Airflow", "dbt", "Flink", "Hadoop", "Hive",
    "Databricks", "Snowflake", "BigQuery", "Redshift", "Delta Lake", "Microsoft Fabric",
    "PostgreSQL", "MySQL", "SQLite", "MongoDB", "Redis", "Elasticsearch", "Oracle", "PL/SQL",
    "SQL Server", "Power BI", "Tableau", "Looker", "Excel", "SAP",
    "AWS", "Azure", "GCP", "Docker", "Kubernetes", "Terraform", "GitHub Actions", "Jenkins",
    "FastAPI", "Flask", "Django", "React", "Angular", "Vue", "Node.js", "NestJS",
]

def story_bullets(cv: dict) -> list[str]:
    return [text for _, _, kind, text in walk_bullets(cv) if kind in STORY_KINDS]


def cv_text(cv: dict) -> str:
    """Everything the CV says, for checking where a claim came from."""
    parts = []
    for section in cv.get("sections", []):
        parts.append(section.get("title") or "")
        for entry in section.get("entries", []):
            parts += [entry.get("heading") or "", entry.get("subheading") or "", entry.get("dates") or ""]
            parts += entry.get("bullets") or []
    return "\n".join(parts)


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def best_match(text: str, candidates: list[str]) -> tuple[float, str | None]:
    scored = [(similarity(text, c), c) for c in candidates]
    return max(scored, default=(0.0, None))


def diff_bullets(before: dict, after: dict) -> list[dict]:
    """Story bullets in `after` that aren't in `before` word for word, each with
    the `before` bullet it most likely came from (None for a brand-new bullet)."""
    before_bullets = story_bullets(before)
    unchanged = set(before_bullets)
    changes = []
    for text in story_bullets(after):
        if text in unchanged:
            continue
        score, source = best_match(text, before_bullets)
        changes.append({"new": text, "original": source if score >= SOURCE_MATCH else None})
    return changes


def unsupported_claims(bullet: str, source_text: str) -> list[str]:
    """Numbers and tools in the bullet that the source never mentions."""
    claims = sorted(numbers(bullet) - numbers(source_text))
    bullet_lower, source_lower = bullet.lower(), source_text.lower()
    claims += [t for t in TOOL_VOCAB if mentions(bullet_lower, t) and not mentions(source_lower, t)]
    return claims


def hard_problems(cv: dict, ctx: CheckContext | None = None) -> dict[tuple, list[str]]:
    """Hard-rule problems by bullet position."""
    found = {}
    for v in check_cv(cv, ctx):
        if v.severity == HARD and v.location:
            found.setdefault(v.location, []).append(v.message)
    return found


def hard_pass_rate(cv: dict, only: set[str] | None = None, ctx: CheckContext | None = None) -> float | None:
    """Share of story bullets with no hard-rule problem. `only` limits it to
    those bullet texts (e.g. the changed ones)."""
    problems = hard_problems(cv, ctx)
    checked = [
        location for location, _, kind, text in walk_bullets(cv)
        if kind in STORY_KINDS and (only is None or text in only)
    ]
    if not checked:
        return None
    return sum(location not in problems for location in checked) / len(checked)


def mean(values) -> float | None:
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def score_case(master: dict, output: dict, final: dict, facts_text: str = "",
               ctx: CheckContext | None = None) -> tuple[dict, dict]:
    """(numbers, details). Numbers go in the results table. Details hold the
    text behind them, for the per-case report you read to see why.
    facts_text: your confirmed facts. A claim is supported if the master CV or
    a confirmed fact has it. ctx: your rule settings (the defaults if None)."""
    changes = diff_bullets(master, output)
    changed_texts = {c["new"] for c in changes}
    source_text = cv_text(master) + "\n" + facts_text
    claims = {c["new"]: unsupported_claims(c["new"], source_text) for c in changes}
    # Numbers the original bullet had and the rewrite dropped (a lost result)
    lost = {c["new"]: sorted(numbers(c["original"]) - numbers(c["new"])) for c in changes if c["original"]}

    output_bullets = story_bullets(output)
    final_bullets = story_bullets(final)
    yours = {c["original"] for c in diff_bullets(master, final) if c["original"]}
    ours = {c["original"] for c in changes if c["original"]}

    scores = {
        "bullets": len(output_bullets),
        "changed": len(changes),
        "hard_pass_all": hard_pass_rate(output, ctx=ctx),
        "hard_pass_changed": hard_pass_rate(output, changed_texts, ctx) if changes else None,
        "unsupported_rate": sum(bool(c) for c in claims.values()) / len(changes) if changes else None,
        "lost_number_rate": sum(bool(n) for n in lost.values()) / len(lost) if lost else None,
        "similarity_to_final": mean(best_match(f, output_bullets)[0] for f in final_bullets),
        # Of the bullets you rewrote, how many the pipeline also rewrote
        "your_edits_also_made": len(yours & ours) / len(yours) if yours else None,
        # Of the bullets the pipeline rewrote, how many you left alone
        "edits_you_did_not_make": len(ours - yours) / len(ours) if ours else None,
    }
    problems = hard_problems(output, ctx)
    details = {
        "changes": changes,
        "unsupported": {text: c for text, c in claims.items() if c},
        "lost_numbers": {text: n for text, n in lost.items() if n},
        "hard_problems": [
            {"bullet": text, "problems": problems[location]}
            for location, _, kind, text in walk_bullets(output)
            if location in problems and kind in STORY_KINDS
        ],
    }
    return scores, details
