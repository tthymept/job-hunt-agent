from datetime import date
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from job_hunt_agent import api
from job_hunt_agent.cv_tailor import jd_parser
from job_hunt_agent.cv_tailor.eligibility import check_eligibility, clean_profile
from job_hunt_agent.cv_tailor.jd_parser import JDProfile, Quote, clean_months, description_hash, tidy

TODAY = date(2026, 12, 11)

ME = {
    "yearOfStudy": 2, "graduation": "2029-05",
    "availableFrom": "2027-05-25", "availableTo": "2027-07-31",
    "locations": ["Bangkok", "Thailand"], "workAuthorisation": ["Thailand"],
}


def jd(**fields) -> JDProfile:
    """A parsed JD that states nothing, apart from the fields given."""
    base = {
        "role_title": "Data Intern", "company_type": "bi_analytics", "requirements": [],
        "years_of_study": [], "relative_years": [], "graduation_from": None, "graduation_to": None,
        "min_duration_weeks": None, "start_earliest": None, "start_latest": None,
        "locations": [], "work_mode": "unknown", "work_authorisation": None, "quotes": [],
    }
    return JDProfile(**{**base, **fields})


def status(result, name):
    return next(c for c in result["checks"] if c["name"] == name)["status"]


def check(profile, me=ME):
    return check_eligibility(profile, me, TODAY)


# ---------------------------------------------------------------------------
# each check
# ---------------------------------------------------------------------------
def test_a_jd_that_states_nothing_is_eligible():
    result = check(jd())
    assert result["overall"] == "eligible"
    assert {c["status"] for c in result["checks"]} == {"unknown"}
    assert result["advice"] == []


@pytest.mark.parametrize("fields, expected", [
    ({"years_of_study": [2, 3]}, "pass"),
    ({"years_of_study": [3, 4]}, "block"),
    ({"relative_years": ["final"]}, "block"),              # graduating in 29 months
    ({"years_of_study": [3], "relative_years": ["penultimate"]}, "block"),
])
def test_year_of_study(fields, expected):
    assert status(check(jd(**fields)), "Year of study") == expected


def test_final_and_penultimate_year_come_from_the_graduation_date():
    final = jd(relative_years=["final"])
    penultimate = jd(relative_years=["penultimate"])
    graduating_soon = {**ME, "graduation": "2027-12"}   # 12 months away
    graduating_later = {**ME, "graduation": "2028-06"}  # 18 months away
    assert status(check(final, graduating_soon), "Year of study") == "pass"
    assert status(check(penultimate, graduating_soon), "Year of study") == "block"
    assert status(check(penultimate, graduating_later), "Year of study") == "pass"


def test_graduation_window():
    assert status(check(jd(graduation_from="2026-01", graduation_to="2027-12")), "Graduation") == "block"
    assert status(check(jd(graduation_from="2028-01", graduation_to="2029-12")), "Graduation") == "pass"
    # Only one end given: the other is open
    assert status(check(jd(graduation_from="2029-01")), "Graduation") == "pass"


def reason(result, name):
    return next(c for c in result["checks"] if c["name"] == name)["reason"]


def test_duration_against_availability():
    # 25 May to 31 Jul, counting both days: 68 days, 9.7 weeks
    blocked = check(jd(min_duration_weeks=12))
    assert status(blocked, "Duration") == "block"
    assert "available 9.7 weeks" in reason(blocked, "Duration")
    assert status(check(jd(min_duration_weeks=8)), "Duration") == "pass"


def test_a_few_days_short_is_worth_checking_not_blocked():
    # 10 May to 30 Jul is 82 days: 11.7 weeks, 2 days short of 12
    me = {**ME, "availableFrom": "2027-05-10", "availableTo": "2027-07-30"}
    result = check(jd(min_duration_weeks=12), me)
    assert status(result, "Duration") == "warn" and result["overall"] == "check"
    assert "available 11.7 weeks" in reason(result, "Duration") and "2 days short" in reason(result, "Duration")
    # Exactly 12 weeks passes
    exact = {**ME, "availableFrom": "2027-05-10", "availableTo": "2027-08-01"}
    assert status(check(jd(min_duration_weeks=12), exact), "Duration") == "pass"
    assert "available 12 weeks" in reason(check(jd(min_duration_weeks=12), exact), "Duration")


def test_a_course_length_is_not_a_year_of_study():
    misread = jd(years_of_study=[4], quotes=[Quote(field="years_of_study", quote="Currently enrolled in a 4-year degree program")])
    assert tidy(misread).years_of_study == []
    assert status(check(tidy(misread)), "Year of study") == "unknown"
    # A quote that names a year of study keeps it
    real = jd(years_of_study=[3], quotes=[Quote(field="years_of_study", quote="3rd-year students in a 4-year degree")])
    assert tidy(real).years_of_study == [3]


def test_start_window_must_overlap_availability():
    assert status(check(jd(start_earliest="2026-11", start_latest="2027-01")), "Start date") == "block"
    assert status(check(jd(start_earliest="2027-06", start_latest="2027-06")), "Start date") == "pass"
    # Starting in July still leaves room for 4 weeks, but not for 8
    assert status(check(jd(start_earliest="2027-07", min_duration_weeks=4)), "Start date") == "pass"
    assert status(check(jd(start_earliest="2027-07", min_duration_weeks=8)), "Start date") == "block"


def test_location_and_remote():
    assert status(check(jd(locations=["Bangkok, Thailand"])), "Location") == "pass"
    assert status(check(jd(locations=["Singapore"])), "Location") == "block"
    assert status(check(jd(locations=["Singapore"], work_mode="remote")), "Location") == "pass"


def location(job_places, my_places):
    return [c for c in check(jd(locations=job_places), me={**ME, "locations": my_places})["checks"]
            if c["name"] == "Location"][0]


def test_abbreviations_and_cities_inside_countries():
    # "Back-end Internship BKK": BKK is Bangkok
    bkk = location(["BKK"], ["Bangkok"])
    assert bkk["status"] == "pass" and bkk["reason"] == "In Bangkok, Thailand (BKK)."
    # A job somewhere in Thailand includes Bangkok, and "Thailand" covers any Thai city
    assert location(["Thailand"], ["Bangkok"])["status"] == "pass"
    assert location(["TH"], ["Bangkok"])["status"] == "pass"
    assert location(["Chiang Mai"], ["Thailand"])["status"] == "pass"
    assert location(["SG"], ["Singapore"])["status"] == "pass"
    # Still blocked: another country, or another city when you listed only Bangkok
    assert location(["Singapore"], ["Bangkok"])["status"] == "block"
    assert location(["Chiang Mai"], ["Bangkok"])["status"] == "block"
    # Short codes count only in capitals: the word "in" isn't India
    assert location(["in"], ["India"])["status"] == "block"
    # A place in no table still matches by its words
    assert location(["Springfield office"], ["Springfield"])["status"] == "pass"


def test_work_authorisation_only_warns():
    assert status(check(jd(work_authorisation="Must be eligible to work in Thailand")), "Work authorisation") == "pass"
    assert status(check(jd(work_authorisation="Right to work in TH required")), "Work authorisation") == "pass"
    result = check(jd(work_authorisation="Singapore citizens or PRs only"))
    assert status(result, "Work authorisation") == "warn" and result["overall"] == "check"


def test_missing_details_ask_for_about_me_instead_of_blocking():
    result = check(jd(years_of_study=[3], min_duration_weeks=12, locations=["Singapore"]), me={})
    assert result["overall"] == "eligible"
    assert all("About me" in c["reason"] for c in result["checks"] if c["status"] == "unknown"
               and c["name"] in ("Year of study", "Duration", "Location"))


def test_blocked_jobs_get_advice_and_quotes():
    profile = jd(min_duration_weeks=12, quotes=[Quote(field="min_duration_weeks", quote="a minimum of 12 weeks")])
    result = check(profile)
    assert result["overall"] == "blocked"
    duration = next(c for c in result["checks"] if c["name"] == "Duration")
    assert duration["quote"] == "a minimum of 12 weeks"
    assert len(result["advice"]) == 1 and "shorter placement" in result["advice"][0]


# ---------------------------------------------------------------------------
# the About me form
# ---------------------------------------------------------------------------
def test_about_me_is_cleaned_before_saving():
    cleaned = clean_profile({**ME, "locations": [" Bangkok ", ""], "yearOfStudy": 2})
    assert cleaned["locations"] == ["Bangkok"] and cleaned["graduation"] == "2029-05"
    assert clean_profile({"yearOfStudy": None, "graduation": ""}) == {"locations": [], "workAuthorisation": []}
    for bad in (
        {"yearOfStudy": 0},
        {"graduation": "May 2029"},
        {"availableFrom": "2027-08-01", "availableTo": "2027-05-01"},
        {"locations": "Bangkok"},
        {"favouriteColour": "blue"},
    ):
        with pytest.raises(ValueError):
            clean_profile(bad)


# ---------------------------------------------------------------------------
# reading the JD
# ---------------------------------------------------------------------------
def test_months_not_written_as_yyyy_mm_are_dropped():
    cleaned = clean_months(jd(start_earliest="summer 2027", start_latest="2027-07", graduation_to="2027-13"))
    assert (cleaned.start_earliest, cleaned.start_latest, cleaned.graduation_to) == (None, "2027-07", None)


def test_parse_jd_asks_with_today_and_the_company_types(monkeypatch):
    asked = {}

    def fake_call(node, prompt, schema):
        asked.update(node=node, prompt=prompt)
        return jd(start_earliest="next summer"), None

    monkeypatch.setattr(jd_parser, "call_structured", fake_call)
    profile = jd_parser.parse_jd("We hire interns.", "Data Intern", "Acme", today=TODAY)
    assert asked["node"] == "jd_parse"
    assert "Today is 2026-12-11" in asked["prompt"] and '"ai_research"' in asked["prompt"]
    assert profile.start_earliest is None


# ---------------------------------------------------------------------------
# the API
# ---------------------------------------------------------------------------
client = TestClient(api.app)
JD_TEXT = "Data intern in Bangkok. Minimum 12 weeks."


class FakeTable:
    def __init__(self, db, name):
        self.db, self.name, self.updating = db, name, None

    def __getattr__(self, method):
        return lambda *args, **kwargs: self

    def update(self, changes):
        self.updating = changes
        return self

    def execute(self):
        if self.updating is not None:
            self.db.updates.append((self.name, self.updating))
        return SimpleNamespace(data=self.db.tables.get(self.name, []))


def fake_db(monkeypatch, **tables):
    db = SimpleNamespace(tables=tables, updates=[])
    monkeypatch.setattr(api.supabase, "table", lambda name: FakeTable(db, name))
    monkeypatch.setattr(api, "APP_ACCESS_KEY", "")
    return db


def tracking_row(jd_profile=None, description=JD_TEXT):
    return {"tracking_id": 3, "jd_profile": jd_profile, "overrides": {},
            "jobs": {"job_title": "Data Intern", "employer_name": "Acme", "job_description": description}}


def test_fit_reads_a_new_description_once_and_saves_it(monkeypatch):
    db = fake_db(monkeypatch, user_job_tracking=[tracking_row()], users=[{"eligibility_profile": ME}])
    calls = []
    monkeypatch.setattr(api, "parse_jd", lambda *args: calls.append(args) or jd(min_duration_weeks=12))

    res = client.get("/api/tracker/3/fit").json()
    assert res["overall"] == "blocked" and res["companyTypeLabel"] == "BI / analytics engineering"
    assert len(calls) == 1
    [(table, saved)] = [u for u in db.updates if u[0] == "user_job_tracking"]
    assert saved["jd_profile"]["descHash"] == description_hash(JD_TEXT)


def test_fit_reuses_the_saved_reading_until_the_description_changes(monkeypatch):
    saved = {"descHash": description_hash(JD_TEXT), "version": jd_parser.PARSER_VERSION,
             "profile": jd(min_duration_weeks=12).model_dump()}
    fake_db(monkeypatch, user_job_tracking=[tracking_row(saved)], users=[{"eligibility_profile": ME}])
    monkeypatch.setattr(api, "parse_jd", lambda *args: pytest.fail("should use the saved reading"))
    assert client.get("/api/tracker/3/fit").json()["overall"] == "blocked"

    fake_db(monkeypatch, user_job_tracking=[tracking_row(saved, "An edited description")], users=[{}])
    calls = []
    monkeypatch.setattr(api, "parse_jd", lambda *args: calls.append(args) or jd())
    client.get("/api/tracker/3/fit")
    assert len(calls) == 1


def test_a_reading_by_an_older_parser_is_read_again(monkeypatch):
    old = {"descHash": description_hash(JD_TEXT), "version": 1, "profile": jd(years_of_study=[4]).model_dump()}
    fake_db(monkeypatch, user_job_tracking=[tracking_row(old)], users=[{"eligibility_profile": ME}])
    calls = []
    monkeypatch.setattr(api, "parse_jd", lambda *args: calls.append(args) or jd())
    assert client.get("/api/tracker/3/fit").json()["overall"] == "eligible"
    assert len(calls) == 1


def test_fit_without_a_description_or_for_a_guest(monkeypatch):
    fake_db(monkeypatch, user_job_tracking=[tracking_row(description="  ")])
    assert client.get("/api/tracker/3/fit").json() == {"noDescription": True}
    monkeypatch.setattr(api, "APP_ACCESS_KEY", "secret")
    assert client.get("/api/tracker/3/fit", headers={"X-Guest": "1"}).json() == {"locked": True}
    assert client.get("/api/me/eligibility", headers={"X-Guest": "1"}).json()["locked"] is True


def test_a_failed_reading_is_a_502(monkeypatch):
    fake_db(monkeypatch, user_job_tracking=[tracking_row()])

    def rate_limited(*args):
        raise RuntimeError("429")

    monkeypatch.setattr(api, "parse_jd", rate_limited)
    assert client.get("/api/tracker/3/fit").status_code == 502


def test_saving_about_me(monkeypatch):
    db = fake_db(monkeypatch, users=[{}])
    assert client.put("/api/me/eligibility", json={**ME, "locations": ["Bangkok", " "]}).status_code == 200
    [(table, changes)] = db.updates
    assert table == "users" and changes["eligibility_profile"]["locations"] == ["Bangkok"]
    assert client.put("/api/me/eligibility", json={"yearOfStudy": 99}).status_code == 400
