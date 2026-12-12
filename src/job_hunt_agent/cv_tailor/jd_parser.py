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
- years_of_study: the year of study a student must be in ("Year 3 or 4 students",
  "3rd-year students" -> [3, 4] / [3]). A course LENGTH is not a year of study:
  "enrolled in a 4-year degree program" means any year of a 4-year course -> [].
- relative_years: "final" and/or "penultimate" if it asks for final-year or
  penultimate-year students.
- graduation_from / graduation_to: the graduation window as "YYYY-MM"
  ("2026 and 2027 graduates" -> "2026-01" and "2027-12").
- min_duration_weeks: the minimum internship length in weeks (3 months = 13).
- start_earliest / start_latest: earliest and latest start month, as "YYYY-MM".
  For a fixed period ("June to August 2027") both are the start month.
- locations: the cities or countries the job is in, each written out in full with
  its country, not abbreviated ("BKK" -> "Bangkok, Thailand", "SG" -> "Singapore",
  "TH" -> "Thailand"). A code in the job title counts too ("Intern BKK").
- work_mode: onsite, hybrid, remote, or unknown.
- work_authorisation: any visa or right-to-work requirement, in the JD's words.
- quotes: for every field above that you filled except role_title, company_type
  and requirements, the JD's exact words that show it (field = the field name).

JOB: {title} at {employer}

JOB DESCRIPTION:
{description}
"""

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")

# Bump when the prompt or the checks below change in a way that makes saved
# readings wrong: every saved reading with an older version is read again.
PARSER_VERSION = 3  # 3: locations written out in full (BKK -> Bangkok, Thailand)

# "a 4-year degree program" is a course length...
COURSE_LENGTH_RE = re.compile(r"\b\d\s*-?\s*years?\s+(?:degree|program|programme|course|bachelor)", re.I)
# ...while these name a year of study
YEAR_OF_STUDY_RE = re.compile(
    r"\b(?:year\s*\d|\d(?:st|nd|rd|th)\s*-?\s*year|(?:first|second|third|fourth|final|penultimate)\s*-?\s*year)", re.I,
)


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


def drop_course_length(profile: JDProfile) -> JDProfile:
    """Drops years_of_study read from a course length ("4-year degree" read as
    "Year 4"), a mistake that would wrongly block a student in any other year.
    Kept when the quote also names a year of study, or there's no quote to check."""
    quote = profile.quote("years_of_study") or ""
    if profile.years_of_study and COURSE_LENGTH_RE.search(quote) and not YEAR_OF_STUDY_RE.search(quote):
        return profile.model_copy(update={"years_of_study": []})
    return profile


def tidy(profile: JDProfile) -> JDProfile:
    """The checks every reading goes through, new or saved."""
    return drop_course_length(clean_months(profile))


def parse_jd(description: str, title: str = "", employer: str = "", today: date | None = None) -> JDProfile:
    prompt = PROMPT.format(
        today=(today or date.today()).isoformat(),
        company_types=", ".join(f'"{k}" ({v})' for k, v in COMPANY_TYPES.items()),
        title=title or "unknown role",
        employer=employer or "unknown company",
        description=description.strip(),
    )
    profile, _ = call_structured("jd_parse", prompt, JDProfile)
    return tidy(profile)


def model_name() -> str:
    return MODELS.get("jd_parse", DEFAULT_MODEL)
