"""
eligibility.py
--------------
The eligibility gate: plain code, no LLM. It compares a parsed job description
(jd_parser.JDProfile) with what the user entered on the About me tab, and says
for each check whether they pass, should check, or are blocked, and why.

    status  pass     fine
            warn     unclear: worth checking before applying
            block    a hard blocker the JD states
            unknown  the JD doesn't say, or the user hasn't filled that in

Overall: "blocked" if any check blocks, "check" if any warns, else "eligible".
"Unknown" never blocks: a JD that says nothing isn't a reason not to apply.

The user's profile (users.eligibility_profile):
    {"yearOfStudy": 2, "graduation": "2029-05",
     "availableFrom": "2027-05-25", "availableTo": "2027-07-31",
     "locations": ["Bangkok", "Thailand"], "workAuthorisation": ["Thailand"]}
"""

import calendar
from dataclasses import asdict, dataclass
from datetime import date

from job_hunt_agent.cv_tailor.jd_parser import JDProfile
from job_hunt_agent.cv_tailor.places import location_ok, mentions_country, show, words_match


@dataclass
class Check:
    name: str
    status: str               # pass | warn | block | unknown
    reason: str
    quote: str | None = None  # the JD's words behind it


# What to say when a check blocks or warns (behaviour spec §2: "suggest whether
# to apply anyway, and how")
ADVICE = {
    "Year of study": "Some programmes still consider strong students outside the listed years. If you apply, "
                     "state your year and graduation date plainly in the cover letter.",
    "Graduation": "This targets a different graduating class. Look for this programme's intake for your year, "
                  "or ask the recruiter.",
    "Duration": "Ask whether a shorter placement is possible, and give your exact availability in the cover letter.",
    "Start date": "The dates don't overlap with when you're available. Ask whether another intake or start date exists.",
    "Location": "Check whether remote work or relocation is possible before applying.",
    "Work authorisation": "Check the visa or right-to-work requirement before applying.",
}


def parse_day(value: str | None, end_of_month: bool = False) -> date | None:
    """"2027-05" -> 1 May 2027 (or 31 May with end_of_month), "2027-05-25" -> 25 May 2027."""
    if not value:
        return None
    try:
        parts = [int(p) for p in value.split("-")]
        if len(parts) == 3:
            return date(*parts)
        year, month = parts
        day = calendar.monthrange(year, month)[1] if end_of_month else 1
        return date(year, month, day)
    except (ValueError, TypeError):
        return None


def show_month(day: date) -> str:
    return day.strftime("%b %Y")


def show_day(day: date) -> str:
    return f"{day.day} {day.strftime('%b %Y')}"


def months_between(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + end.month - start.month


def check_year(jd: JDProfile, me: dict, today: date) -> Check:
    name, quote = "Year of study", jd.quote("years_of_study") or jd.quote("relative_years")
    if not jd.years_of_study and not jd.relative_years:
        return Check(name, "unknown", "Not stated in the job description.")
    year, graduation = me.get("yearOfStudy"), parse_day(me.get("graduation"))
    wanted = [f"Year {' or '.join(str(y) for y in jd.years_of_study)}"] if jd.years_of_study else []
    wanted += [f"{r}-year" for r in jd.relative_years]
    wanted_text = " or ".join(wanted) + " students"

    fits = []
    if jd.years_of_study:
        if year is None:
            return Check(name, "unknown", "Add your year of study on the About me tab.", quote)
        fits.append(year in jd.years_of_study)
    if jd.relative_years:
        if graduation is None:
            return Check(name, "unknown", "Add your graduation month on the About me tab.", quote)
        # Final year: graduating within 12 months. Penultimate: within 13-24 months.
        left = months_between(today, graduation)
        fits.append(("final" in jd.relative_years and left <= 12)
                    or ("penultimate" in jd.relative_years and 12 < left <= 24))

    you = f"Year {year}" if year is not None else "Your year"
    you += f", graduating {show_month(graduation)}" if graduation else ""
    if any(fits):
        return Check(name, "pass", f"Wants {wanted_text}. You're {you}.", quote)
    return Check(name, "block", f"Wants {wanted_text}. You're {you}.", quote)


def check_graduation(jd: JDProfile, me: dict, today: date) -> Check:
    name, quote = "Graduation", jd.quote("graduation_from") or jd.quote("graduation_to")
    start, end = parse_day(jd.graduation_from), parse_day(jd.graduation_to, end_of_month=True)
    if not start and not end:
        return Check(name, "unknown", "Not stated in the job description.")
    graduation = parse_day(me.get("graduation"))
    if graduation is None:
        return Check(name, "unknown", "Add your graduation month on the About me tab.", quote)
    window = f"{show_month(start) if start else 'any time'} to {show_month(end) if end else 'any time'}"
    inside = (start is None or graduation >= start) and (end is None or graduation <= end)
    status = "pass" if inside else "block"
    return Check(name, status, f"Wants graduates from {window}. You graduate {show_month(graduation)}.", quote)


def available_days(me: dict) -> tuple[date | None, date | None]:
    return parse_day(me.get("availableFrom")), parse_day(me.get("availableTo"), end_of_month=True)


def available_weeks(start: date, end: date) -> float:
    """Weeks from start to end, counting both days: 10 May to 30 Jul is 82 days."""
    return ((end - start).days + 1) / 7


def show_weeks(weeks: float) -> str:
    return f"{weeks:.0f} weeks" if abs(weeks - round(weeks)) < 0.05 else f"{weeks:.1f} weeks"


def check_duration(jd: JDProfile, me: dict, today: date) -> Check:
    name, quote = "Duration", jd.quote("min_duration_weeks")
    if not jd.min_duration_weeks:
        return Check(name, "unknown", "Not stated in the job description.")
    start, end = available_days(me)
    if not start or not end:
        return Check(name, "unknown", "Add when you're available on the About me tab.", quote)
    weeks = available_weeks(start, end)
    short_by = jd.min_duration_weeks - weeks
    reason = (f"Needs at least {jd.min_duration_weeks} weeks. You're available {show_weeks(weeks)} "
              f"({show_day(start)} to {show_day(end)}).")
    if short_by <= 0:
        return Check(name, "pass", reason, quote)
    if short_by < 1:
        # A few days short is worth asking about, not a reason to give up
        return Check(name, "warn", f"{reason} That's {short_by * 7:.0f} days short.", quote)
    return Check(name, "block", reason, quote)


def check_start(jd: JDProfile, me: dict, today: date) -> Check:
    name, quote = "Start date", jd.quote("start_earliest") or jd.quote("start_latest")
    earliest = parse_day(jd.start_earliest or jd.start_latest)
    latest = parse_day(jd.start_latest or jd.start_earliest, end_of_month=True)
    if not earliest:
        return Check(name, "unknown", "Not stated in the job description.")
    start, end = available_days(me)
    if not start or not end:
        return Check(name, "unknown", "Add when you're available on the About me tab.", quote)
    window = show_month(earliest) if (earliest.year, earliest.month) == (latest.year, latest.month) \
        else f"{show_month(earliest)} to {show_month(latest)}"
    reason = f"Starts {window}. You're available {show_day(start)} to {show_day(end)}."
    # You can start any day from your first available day until late enough to
    # still fit the minimum duration before you're gone
    last_start = end
    if jd.min_duration_weeks:
        # (+ 1: the last available day counts, as in available_weeks)
        last_start = date.fromordinal(end.toordinal() + 1 - jd.min_duration_weeks * 7)
    overlaps = start <= latest and last_start >= earliest
    return Check(name, "pass" if overlaps else "block", reason, quote)


def check_location(jd: JDProfile, me: dict, today: date) -> Check:
    name, quote = "Location", jd.quote("locations") or jd.quote("work_mode")
    if jd.work_mode == "remote":
        return Check(name, "pass", "Remote.", quote)
    if not jd.locations:
        return Check(name, "unknown", "Not stated in the job description.")
    mine = me.get("locations") or []
    if not mine:
        return Check(name, "unknown", "Add the places you can work on the About me tab.", quote)
    # places.py knows that BKK is Bangkok and that Bangkok is in Thailand
    where = show(jd.locations) or ", ".join(jd.locations)
    if location_ok(jd.locations, mine):
        return Check(name, "pass", f"In {where}.", quote)
    return Check(name, "block", f"In {where}. You listed {', '.join(mine)}.", quote)


def check_work_authorisation(jd: JDProfile, me: dict, today: date) -> Check:
    name, quote = "Work authorisation", jd.quote("work_authorisation") or jd.work_authorisation
    if not jd.work_authorisation:
        return Check(name, "unknown", "Not stated in the job description.")
    mine = me.get("workAuthorisation") or []
    if any(words_match(c, jd.work_authorisation) for c in mine) or mentions_country(jd.work_authorisation, mine):
        return Check(name, "pass", f"Asks for: {jd.work_authorisation}", quote)
    # The requirement is free text, so a mismatch is worth checking, not a hard no
    return Check(name, "warn", f"Asks for: {jd.work_authorisation}", quote)


CHECKS = [check_year, check_graduation, check_duration, check_start, check_location, check_work_authorisation]


def check_eligibility(jd: JDProfile, me: dict | None, today: date | None = None) -> dict:
    """{overall, checks: [...], advice: [...]} for the Fit check card."""
    today = today or date.today()
    checks = [check(jd, me or {}, today) for check in CHECKS]
    statuses = {c.status for c in checks}
    overall = "blocked" if "block" in statuses else "check" if "warn" in statuses else "eligible"
    advice = [ADVICE[c.name] for c in checks if c.status in ("block", "warn")]
    return {"overall": overall, "checks": [asdict(c) for c in checks], "advice": advice}


PROFILE_FIELDS = ("yearOfStudy", "graduation", "availableFrom", "availableTo", "locations", "workAuthorisation")


def clean_profile(raw: dict) -> dict:
    """The About me form, checked before saving. Raises ValueError with a message for the UI."""
    unknown = set(raw) - set(PROFILE_FIELDS)
    if unknown:
        raise ValueError(f"Unknown field: {', '.join(sorted(unknown))}")
    profile = {}
    year = raw.get("yearOfStudy")
    if year not in (None, ""):
        if not isinstance(year, int) or isinstance(year, bool) or not 1 <= year <= 8:
            raise ValueError("Year of study must be a number from 1 to 8.")
        profile["yearOfStudy"] = year
    for field, label in (("graduation", "Graduation month"), ("availableFrom", "Available from"), ("availableTo", "Available to")):
        value = raw.get(field)
        if value in (None, ""):
            continue
        if not isinstance(value, str) or parse_day(value) is None:
            raise ValueError(f"{label} isn't a valid date.")
        profile[field] = value
    start, end = available_days(profile)
    if start and end and end < start:
        raise ValueError("Available to is before available from.")
    for field in ("locations", "workAuthorisation"):
        items = raw.get(field) or []
        if not isinstance(items, list) or not all(isinstance(i, str) for i in items) or len(items) > 30:
            raise ValueError(f"{field} must be a list of places.")
        cleaned = [i.strip() for i in items if i.strip()]
        if any(len(i) > 80 for i in cleaned):
            raise ValueError("A place name is too long.")
        profile[field] = cleaned
    return profile
