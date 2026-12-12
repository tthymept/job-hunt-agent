from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from evals.metrics import score_case
from job_hunt_agent import api
from job_hunt_agent.cv_tailor.default_rules import (
    DEFAULT_RULES, DEFAULTS_BY_KEY, check_params, is_edited, missing_defaults,
)
from job_hunt_agent.cv_tailor.rules import (
    BULLET_CHECKS, CHECKED_ELSEWHERE, CV_CHECKS, NOT_CHECKABLE_YET, CheckContext, check_bullet, context_from_rules, rules_for_prompt,
)


def saved(key, **changes):
    """A user's saved copy of a default rule, as the database returns it."""
    return {**DEFAULTS_BY_KEY[key], "id": key, "source": "default", "active": True, **changes}


# ---------------------------------------------------------------------------
# the default pack
# ---------------------------------------------------------------------------
def test_every_check_has_a_default_rule_and_every_hard_rule_is_covered():
    check_fns = {r["check_fn"] for r in DEFAULT_RULES if r["check_fn"]}
    assert check_fns == set(BULLET_CHECKS) | set(CV_CHECKS)
    unchecked_hard = {r["rule_key"] for r in DEFAULT_RULES if r["kind"] == "hard" and not r["check_fn"]}
    assert unchecked_hard == set(NOT_CHECKABLE_YET) | CHECKED_ELSEWHERE
    assert len(DEFAULTS_BY_KEY) == len(DEFAULT_RULES)  # keys are unique


def test_missing_defaults_are_only_the_ones_not_saved_yet():
    assert missing_defaults(set()) == DEFAULT_RULES
    have = {r["rule_key"] for r in DEFAULT_RULES[1:]}
    assert [r["rule_key"] for r in missing_defaults(have)] == [DEFAULT_RULES[0]["rule_key"]]


def test_edited_means_different_from_the_pack():
    assert not is_edited(saved("bullet_shape"))
    assert is_edited(saved("bullet_shape", rule_text="Shorter bullets."))
    assert is_edited(saved("max_two_lines", params={"chars_per_line": 100, "orphan_fraction": 0.25}))
    assert not is_edited({"rule_key": None, "rule_text": "mine", "params": {}})


def test_params_must_match_the_default_settings():
    assert check_params("max_two_lines", {"chars_per_line": 100}) == {"chars_per_line": 100}
    assert check_params("inflated_words", {"inflated_words": [" utilize ", ""]}) == {"inflated_words": ["utilize"]}
    assert check_params("skills_backed", {"skill_aliases": {" Git ": ["GitLab"]}}) == {"skill_aliases": {"Git": ["GitLab"]}}
    for bad in (
        {"chars_per_line": 5},           # out of range
        {"chars_per_line": "wide"},      # wrong type
        {"line_height": 2},              # not a setting of this rule
    ):
        with pytest.raises(ValueError):
            check_params("max_two_lines", bad)
    with pytest.raises(ValueError):
        check_params("inflated_words", {"inflated_words": "utilize"})  # a list, not a string


# ---------------------------------------------------------------------------
# a user's rules -> what runs
# ---------------------------------------------------------------------------
def test_a_rule_turned_off_is_not_checked():
    ctx = context_from_rules([saved("no_dashes", active=False), saved("no_colons")])
    assert ctx.active == {"no_colons"}
    assert check_bullet("Built 3 pipelines — fast", ctx=ctx) == []
    assert [v.rule_id for v in check_bullet("Built 3 pipelines: fast", ctx=ctx)] == ["no_colons"]


def test_saved_settings_replace_the_defaults():
    ctx = context_from_rules([
        saved("inflated_words", params={"inflated_words": ["utilize"]}),
        saved("skills_backed", params={"skill_aliases": {"Git": ["GitLab"]}}),
        saved("max_two_lines", params={"chars_per_line": 20, "orphan_fraction": 0.25}),
    ])
    assert ctx.inflated_words == ["utilize"]
    assert ctx.skill_aliases == {"git": ["GitLab"]}  # keyed the way the check looks skills up
    assert ctx.chars_per_line == 20
    assert [v.rule_id for v in check_bullet("Utilize the tools", "awards", ctx)] == ["inflated_words"]


def test_rules_without_settings_mean_every_check_runs():
    assert CheckContext().runs("no_dashes")


def test_prompt_rules_follow_the_company_type():
    rows = [saved("bullet_shape"), saved("lead_ai_research"), saved("lead_finance"), saved("plain_wording", active=False)]
    assert rules_for_prompt(rows) == [DEFAULTS_BY_KEY["bullet_shape"]["rule_text"]]
    assert rules_for_prompt(rows, "ai_research") == [
        DEFAULTS_BY_KEY["bullet_shape"]["rule_text"], DEFAULTS_BY_KEY["lead_ai_research"]["rule_text"],
    ]


def test_evals_score_with_your_rules():
    cv = {"sections": [{"title": "Experience", "entries": [{"heading": "EGCO", "bullets": ["Built 3 pipelines — fast"]}]}]}
    assert score_case(cv, cv, cv)[0]["hard_pass_all"] == 0.0
    dashes_off = context_from_rules([saved("no_dashes", active=False)])
    assert score_case(cv, cv, cv, ctx=dashes_off)[0]["hard_pass_all"] == 1.0


# ---------------------------------------------------------------------------
# the API
# ---------------------------------------------------------------------------
client = TestClient(api.app)


class FakeUsers:
    """The users table, holding one user's rules list. Records each save."""

    def __init__(self, db):
        self.db, self.saving = db, None

    def select(self, *args):
        return self

    def eq(self, *args):
        return self

    def update(self, changes):
        self.saving = changes["rules"]
        return self

    def execute(self):
        if isinstance(self.db.rules, Exception):
            raise self.db.rules
        if self.saving is not None:
            self.db.rules = self.saving
            self.db.saves += 1
        return SimpleNamespace(data=[{"rules": self.db.rules}])


def fake_db(monkeypatch, rules):
    db = SimpleNamespace(rules=rules, saves=0)

    def table(name):
        assert name == "users", "rules live on the users row"
        return FakeUsers(db)

    monkeypatch.setattr(api.supabase, "table", table)
    monkeypatch.setattr(api, "APP_ACCESS_KEY", "")
    return db


def all_defaults(**changes_by_key):
    return [saved(r["rule_key"], **changes_by_key.get(r["rule_key"], {})) for r in DEFAULT_RULES]


def test_first_load_copies_in_the_default_pack(monkeypatch):
    db = fake_db(monkeypatch, None)  # the column is empty for a new user
    rules = client.get("/api/rules").json()["rules"]
    assert len(rules) == len(DEFAULT_RULES) and db.saves == 1
    assert all(r["source"] == "default" and r["active"] for r in rules)
    # A default's id is its key, so it stays the same for good
    assert {r["id"] for r in rules} == set(DEFAULTS_BY_KEY)

    # Second load: nothing missing, nothing saved
    client.get("/api/rules")
    assert db.saves == 1


def test_a_default_added_later_is_copied_in_and_your_changes_kept(monkeypatch):
    db = fake_db(monkeypatch, all_defaults(no_dashes={"active": False})[1:])
    rules = {r["id"]: r for r in client.get("/api/rules").json()["rules"]}
    assert DEFAULT_RULES[0]["rule_key"] in rules and db.saves == 1
    assert rules["no_dashes"]["active"] is False


def test_rule_payload_says_how_each_rule_is_checked(monkeypatch):
    fake_db(monkeypatch, all_defaults())
    rules = {r["key"]: r for r in client.get("/api/rules").json()["rules"]}
    assert rules["no_dashes"]["checked"] == "code"
    assert rules["one_page"]["checked"] == "code"  # measured from the PDF (step 12)
    assert rules["bullet_shape"]["checked"] is None
    assert rules["lead_finance"]["scope"] == "company_type:finance"


def test_guests_get_no_rules_and_cannot_change_them(monkeypatch):
    fake_db(monkeypatch, all_defaults())
    monkeypatch.setattr(api, "APP_ACCESS_KEY", "secret")
    guest = {"X-Guest": "1"}
    assert client.get("/api/rules", headers=guest).json()["rules"] == []
    assert client.patch("/api/rules/no_dashes", headers=guest, json={"active": False}).status_code == 403


def test_a_rule_you_add_is_soft_and_yours(monkeypatch):
    db = fake_db(monkeypatch, all_defaults())
    res = client.post("/api/rules", json={"text": " Never use 'utilize' ", "scope": "company_type:finance"}).json()
    assert res["kind"] == "soft" and res["source"] == "user" and res["text"] == "Never use 'utilize'"
    assert res["id"].startswith("mine-")
    assert db.rules[-1]["id"] == res["id"] and len(db.rules) == len(DEFAULT_RULES) + 1
    assert client.post("/api/rules", json={"text": "x", "scope": "company_type:spaceships"}).status_code == 400
    assert client.post("/api/rules", json={"text": "  "}).status_code == 400


def test_what_can_change_on_a_default_rule(monkeypatch):
    db = fake_db(monkeypatch, all_defaults())
    assert client.patch("/api/rules/no_dashes", json={"active": False}).json()["active"] is False
    assert find(db, "no_dashes")["active"] is False
    # A hard rule's wording describes its check, and a default keeps its scope
    assert client.patch("/api/rules/no_dashes", json={"text": "Dashes are fine"}).status_code == 400
    assert client.patch("/api/rules/lead_finance", json={"scope": "all"}).status_code == 400
    assert client.delete("/api/rules/no_dashes").status_code == 400
    assert client.patch("/api/rules/nope", json={"active": False}).status_code == 404

    assert client.patch("/api/rules/max_two_lines", json={"params": {"chars_per_line": 3}}).status_code == 400
    ok = client.patch("/api/rules/max_two_lines", json={"params": {"chars_per_line": 100}}).json()
    assert ok["params"] == {"chars_per_line": 100} and ok["edited"] is True


def test_reset_puts_a_default_back(monkeypatch):
    fake_db(monkeypatch, all_defaults(bullet_shape={"rule_text": "My wording"}))
    res = client.patch("/api/rules/bullet_shape", json={"reset": True}).json()
    assert res["text"] == DEFAULTS_BY_KEY["bullet_shape"]["rule_text"] and res["edited"] is False


def test_your_own_rules_can_be_deleted(monkeypatch):
    mine = {**saved("bullet_shape"), "id": "mine-1", "rule_key": None, "source": "user"}
    db = fake_db(monkeypatch, all_defaults() + [mine])
    assert client.delete("/api/rules/mine-1").status_code == 200
    assert all(r["id"] != "mine-1" for r in db.rules)


def test_checking_a_line_uses_your_rules(monkeypatch):
    fake_db(monkeypatch, all_defaults(no_dashes={"active": False}))
    issues = client.post("/api/rules/check", json={"text": "Built 3 pipelines — fast: really"}).json()["issues"]
    assert [i["ruleId"] for i in issues] == ["no_colons"]


def test_the_dashboard_still_works_before_the_rules_column_exists(monkeypatch):
    fake_db(monkeypatch, RuntimeError("column users.rules does not exist"))
    assert api.rule_context(1).active is None  # every default check runs


def find(db, rule_id):
    return next(r for r in db.rules if r["id"] == rule_id)
