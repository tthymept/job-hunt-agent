"""
jd_parser.py
------------
Reads a job description into fields: role, company type, requirements, and
everything the eligibility gate needs (years of study, graduation window,
duration, start dates, location, work authorisation).

The LLM only extracts what the JD says, and quotes where it says it. Whether
the user is eligible is decided in code (eligibility.py), never here.

One call per description. The result is saved with a hash of the description
it came from, so it's only read again after the description changes.
"""

import hashlib
import re
from datetime import date
from typing import Literal

from pydantic import BaseModel

from job_hunt_agent.cv_tailor.default_rules import COMPANY_TYPES
from job_hunt_agent.cv_tailor.llm import MODELS, DEFAULT_MODEL, call_structured

# The company types the rules know (default_rules.COMPANY_TYPES), plus "other"
CompanyType = Literal[tuple(COMPANY_TYPES) + ("other",)]


class Requirement(BaseModel):
    text: str
    kind: Literal["must", "nice"]
    category: Literal["skill", "experience", "education", "other"]


class Quote(BaseModel):
    field: str   # which field this backs up, e.g. "min_duration_weeks"
    quote: str   # the JD's own words


class JDProfile(BaseModel):
    role_title: str
    company_type: CompanyType
    requirements: list[Requirement]
    # Year of study the JD asks for, as numbers ("Year 3-4" -> [3, 4])
    years_of_study: list[int]
    # ...or in words relative to graduation
    relative_years: list[Literal["final", "penultimate"]]
    # Graduation window, as "YYYY-MM" ("2026/2027 graduates" -> 2026-01 .. 2027-12)
    graduation_from: str | None
    graduation_to: str | None
    min_duration_weeks: int | None
    # Earliest and latest start month the JD allows, as "YYYY-MM"
    start_earliest: str | None
    start_latest: str | None
    locations: list[str]
    work_mode: Literal["onsite", "hybrid", "remote", "unknown"]
    work_authorisation: str | None
    quotes: list[Quote]

    def quote(self, field: str) -> str | None:
        return next((q.quote for q in self.quotes if q.field == field), None)


PROMPT = """You are reading an internship job description to fill in fields for an
eligibility check. Extract only what the text states. If something isn't
stated, leave it empty (null or []). Never guess.

Today is {today}. Use it to turn relative dates into months ("next summer").

Fields:
- role_title: the role, as the JD names it.
- company_type: the closest of: {company_types}, or "other".
- requirements: each skill, experience or qualification asked for. kind "must"
  if required, "nice" if preferred or a plus.
- years_of_study: year numbers the JD accepts ("Year 3 or 4" -> [3, 4]).
- relative_years: "final" and/or "penultimate" if it asks for final-year or
  penultimate-year students.
- graduation_from / graduation_to: the graduation window as "YYYY-MM"
  ("2026 and 2027 graduates" -> "2026-01" and "2027-12").
- min_duration_weeks: the minimum internship length in weeks (3 months = 13).
- start_earliest / start_latest: earliest and latest start month, as "YYYY-MM".
  For a fixed period ("June to August 2027") both are the start month.
- locations: the cities or countries the job is in.
- work_mode: onsite, hybrid, remote, or unknown.
- work_authorisation: any visa or right-to-work requirement, in the JD's words.
- quotes: for every field above that you filled except role_title, company_type
  and requirements, the JD's exact words that show it (field = the field name).

JOB: {title} at {employer}

JOB DESCRIPTION:
{description}
"""

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def description_hash(description: str) -> str:
    return hashlib.sha256(description.strip().encode("utf-8")).hexdigest()


def clean_months(profile: JDProfile) -> JDProfile:
    """Drops any month the model didn't write as YYYY-MM, so code never has to
    guess what "summer" means."""
    fields = ("graduation_from", "graduation_to", "start_earliest", "start_latest")
    return profile.model_copy(update={
        f: getattr(profile, f) if getattr(profile, f) and MONTH_RE.match(getattr(profile, f)) else None
        for f in fields
    })


def parse_jd(description: str, title: str = "", employer: str = "", today: date | None = None) -> JDProfile:
    prompt = PROMPT.format(
        today=(today or date.today()).isoformat(),
        company_types=", ".join(f'"{k}" ({v})' for k, v in COMPANY_TYPES.items()),
        title=title or "unknown role",
        employer=employer or "unknown company",
        description=description.strip(),
    )
    profile, _ = call_structured("jd_parse", prompt, JDProfile)
    return clean_months(profile)


def model_name() -> str:
    return MODELS.get("jd_parse", DEFAULT_MODEL)
