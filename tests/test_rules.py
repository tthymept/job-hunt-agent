from job_hunt_agent.cv_tailor.rules import (
    HARD,
    SOFT,
    CheckContext,
    check_bullet,
    check_cv,
    check_header_line,
    estimate_lines,
    mentions,
    section_kind,
    skill_items,
)


def rule_ids(violations):
    return [v.rule_id for v in violations]


def test_a_clean_bullet_has_no_problems():
    assert check_bullet("Built a FastAPI app serving 30 endpoints with 95% test coverage") == []


def test_colons_and_semicolons_break_a_bullet_but_not_a_skills_line():
    assert rule_ids(check_bullet("Built 3 pipelines: bronze, silver, gold")) == ["no_colons"]
    assert rule_ids(check_bullet("Built 3 pipelines; tested each one")) == ["no_colons"]
    assert check_bullet("Programming: Python, SQL", kind="skills") == []
    assert check_bullet("Cumulative GPA: 4.60 / 5.00", kind="education") == []


def test_em_and_en_dashes_are_flagged_but_hyphens_are_fine():
    assert rule_ids(check_bullet("Built 3 pipelines — fast ones")) == ["no_dashes"]
    assert rule_ids(check_bullet("Built a 4–5B market model")) == ["no_dashes"]
    assert check_bullet("Built a text-to-SQL agent with 96% accuracy") == []


def test_lines_wrap_on_whole_words():
    ctx = CheckContext(chars_per_line=10)
    assert estimate_lines("aaa bbb ccc ddd", ctx) == ["aaa bbb", "ccc ddd"]
    # A word longer than a line still gets a line of its own
    assert estimate_lines("abcdefghijkl x", ctx) == ["abcdefghijkl", "x"]


def test_wrap_matches_the_real_cv_line_break():
    # From examples/cv.pdf: this bullet breaks before "automated", leaving a
    # 24-character second line
    bullet = ("Developed incremental ETL pipelines processing 240M+ rolling records, "
              "replacing full-table refreshes with automated daily loading.")
    assert estimate_lines(bullet, CheckContext())[1] == "automated daily loading."
    [problem] = check_bullet(bullet)
    assert problem.rule_id == "max_two_lines" and problem.severity == HARD
    assert "24 characters" in problem.message


def test_orphan_boundary_and_three_lines():
    ctx = CheckContext(chars_per_line=20, orphan_fraction=0.25)  # orphan: under 5 characters
    assert rule_ids(check_bullet("Built 12345678901234 abcd", ctx=ctx)) == ["max_two_lines"]
    assert check_bullet("Built 12345678901234 abcde", ctx=ctx) == []
    [problem] = check_bullet("Built 1 " + "word " * 12, ctx=ctx)
    assert problem.message.startswith("About 4 lines")


def test_inflated_words_match_whole_words_only():
    assert rule_ids(check_bullet("Leveraged Python to cut runtime 37%")) == ["inflated_words"]
    assert rule_ids(check_bullet("Built a trusted source for 40+ currencies")) == ["inflated_words"]
    # "replacing" isn't "replaced"
    assert check_bullet("Built 3 loaders replacing full-table refreshes") == []


def test_verb_and_metric_checks_are_soft_and_only_for_work_sections():
    problems = check_bullet("Responsible for the data platform")
    assert {(v.rule_id, v.severity) for v in problems} == {("starts_with_verb", SOFT), ("has_metric", SOFT)}
    assert check_bullet("Hall Council, Social Secretary", kind="awards") == []
    assert check_bullet("Led 100 facilitators") == []  # irregular past tense


def test_section_kinds():
    assert section_kind("SKILLS & PROFICIENCIES") == "skills"
    assert section_kind("Projects Experiences") == "projects"
    assert section_kind("Internship Experience") == "experience"
    assert section_kind("Achievements & Leadership") == "awards"
    assert section_kind("Hobbies") == "other"


def test_skill_items_split_groups_and_drop_spoken_languages():
    assert skill_items("Python (pandas, NumPy), SQL, GitHub Actions (CI/CD)") == [
        "Python", "pandas", "NumPy", "SQL", "GitHub Actions", "CI/CD",
    ]
    assert skill_items("Programming: Java, C") == ["Java", "C"]
    assert skill_items("Thai (native), English (fluent)") == []
    assert skill_items("Languages: Thai, English") == []


def test_mentions_short_names_need_a_whole_word():
    assert mentions("a text-to-sql agent", "SQL")
    assert not mentions("a sqlite catalogue", "SQL")
    assert not mentions("trained 1-d cnns", "C")
    assert mentions("a dockerised fastapi app", "Docker")
    assert mentions("gemini embedding retrieval", "Embeddings")


def make_cv(skills, bullets):
    return {"sections": [
        {"title": "Skills", "entries": [{"heading": "Technical", "bullets": skills}]},
        {"title": "Experience", "entries": [
            {"heading": "EGCO", "subheading": "Microsoft Fabric · Power BI", "bullets": bullets},
        ]},
    ]}


def test_every_skill_needs_a_bullet_or_heading_behind_it():
    cv = make_cv(
        ["Python, SQL, Power BI, Excel, Git"],
        ["Built 3 Python pipelines in SQL", "Shipped 2 apps through GitHub Actions"],
    )
    problems = [v for v in check_cv(cv) if v.rule_id == "skills_backed"]
    # Power BI is backed by the tech-stack subheading, Git by its GitHub alias
    assert [p.message for p in problems] == ["'Excel' is in Skills but no bullet shows it"]
    assert problems[0].severity == HARD
    assert problems[0].location == (0, 0, 0)
    assert problems[0].where == "Skills › Technical › bullet 1"


def test_soft_skill_lines_are_not_checked():
    cv = make_cv(["Python"], ["Built 3 Python tools"])
    cv["sections"][0]["entries"].append({"heading": "Project & Soft Skills", "bullets": ["Public Speaking"]})
    assert [v for v in check_cv(cv) if v.rule_id == "skills_backed"] == []


def test_a_verb_opening_two_bullets_is_soft_and_three_is_hard():
    two = make_cv(["Python"], ["Built 3 Python tools", "Built 2 dashboards", "Shipped 1 app"])
    repeats = [v for v in check_cv(two) if v.rule_id == "repeated_verb"]
    assert [(v.severity, v.location) for v in repeats] == [(SOFT, (1, 0, 0)), (SOFT, (1, 0, 1))]
    assert repeats[0].message == "'Built' also opens Experience › EGCO › bullet 2"

    three = make_cv(["Python"], ["Built 3 Python tools", "Built 2 dashboards", "Built 1 app"])
    repeats = [v for v in check_cv(three) if v.rule_id == "repeated_verb"]
    assert {v.severity for v in repeats} == {HARD} and len(repeats) == 3


def test_check_cv_places_each_bullet_problem():
    cv = make_cv(["Python"], ["Built 3 Python tools", "Shipped 2 apps — quickly"])
    [dash] = [v for v in check_cv(cv) if v.rule_id == "no_dashes"]
    assert dash.location == (1, 0, 1)
    assert dash.where == "Experience › EGCO › bullet 2"


def test_section_order():
    cv = {"sections": [{"title": "Experience", "entries": []}, {"title": "Education", "entries": []}]}
    assert rule_ids(check_cv(cv)) == ["section_order"]
    cv["sections"].reverse()
    assert check_cv(cv) == []


def test_header_line_format():
    assert check_header_line("AI Engineering · Data Engineering | Summer 2027 (May - Jul)") == []
    assert rule_ids(check_header_line("AI Engineering | Summer 2027 (May – Jul)")) == ["header_format"]
    too_long = check_header_line("AI & Analytics Engineering Internship · BI | Summer 2027 (May - Jul)")
    assert "too long" in too_long[0].message
    # "&" joins words, it isn't one: this focus area is 3 words
    assert check_header_line("Back-End & AI Engineering | Summer 2027 (May - Jul)") == []
