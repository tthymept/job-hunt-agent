import pytest

from job_hunt_agent.cv_tailor import pipeline
from job_hunt_agent.cv_tailor.measure import LayoutError, family, pieces, read_layout, text_width, wrap
from job_hunt_agent.cv_tailor.pipeline import RunContext
from job_hunt_agent.cv_tailor.planner import Change, ChangePlan, lines_over, make_verdict
from job_hunt_agent.cv_tailor.review import finish_review
from job_hunt_agent.cv_tailor.rules import CheckContext, check_max_two_lines, page_room, with_layout, wrap_lines
from job_hunt_agent.cv_tailor.state import TailorState

CALIBRI = {"font": "Calibri", "size": 10.0, "pages": 1, "bulletWidth": 474.2, "lineHeight": 15.24, "spareLines": 1.87}


# ---------------------------------------------------------------------------
# widths and wrapping
# ---------------------------------------------------------------------------
def test_letters_have_their_own_widths():
    # Calibri's real widths (Carlito): a W is almost 4 times as wide as an i
    assert round(text_width("W", "Calibri", 10), 2) == 8.9
    assert round(text_width("i", "Calibri", 10), 2) == 2.29
    # So two lines of the same length in characters aren't the same width
    assert text_width("W" * 20, "Calibri", 10) > 3 * text_width("i" * 20, "Calibri", 10)


def test_a_line_may_break_after_a_hyphen_inside_a_word():
    assert pieces("fault-tolerant ~3K -99%") == [("fault-", ""), ("tolerant", " "), ("~3K", " "), ("-99%", " ")]
    narrow = {**CALIBRI, "bulletWidth": text_width("Built a fault-tolerant", "Calibri", 10) - 1}
    assert wrap("Built a fault-tolerant framework", narrow) == ["Built a fault-", "tolerant framework"]


def test_measuring_and_guessing_disagree_on_wide_letters():
    # 100 characters: the guess (113 a line) says 1 line; measured, capitals need 2
    wide = "WORKED ON MANAGEMENT SYSTEMS WITH MAXIMUM OWNERSHIP AND MEASURABLE OUTCOMES ACROSS WAREHOUSE MODULES"
    assert len(wrap_lines(wide, CheckContext())) == 1
    assert len(wrap_lines(wide, CheckContext(layout=CALIBRI))) == 2


def test_rules_measure_when_the_layout_is_known():
    ctx = CheckContext(layout=CALIBRI)
    one_line = "Built a near-real-time lakehouse for 10 power plants, cutting data delay from one day to 5 minutes"
    assert check_max_two_lines(one_line, ctx) == []
    # Add words until one spills onto a second line: that line is an orphan
    orphan = one_line
    while len(wrap_lines(orphan, ctx)) == 1:
        orphan += " and"
    [v] = check_max_two_lines(orphan, ctx)
    assert v.message.startswith("Short second line (fills ") and "% of the line)" in v.message
    # Without the layout: the old estimate, in characters
    [v] = check_max_two_lines(orphan, CheckContext())
    assert "characters" in v.message


def test_the_page_room_is_whole_free_lines_on_a_one_page_cv():
    assert page_room(CheckContext()) == 0
    assert page_room(CheckContext(layout=CALIBRI)) == 1
    assert page_room(CheckContext(layout={**CALIBRI, "pages": 2})) == 0
    assert with_layout(CheckContext(), None).layout is None


def test_pdf_font_names_map_to_a_font_we_can_measure():
    assert family("BCDGEE+Calibri") == "Calibri" and family("CDEEE+Calibri-Bold") == "Calibri"
    assert family("ArialMT") == "Arial" and family("TimesNewRomanPSMT") == "Times New Roman"
    assert family("Helvetica") == "Arial" and family("Cambria,Bold") == "Cambria"
    assert family("Garamond") is None


# ---------------------------------------------------------------------------
# reading a PDF
# ---------------------------------------------------------------------------
def make_pdf(rows, font="Helvetica", width=595, height=842) -> bytes:
    """A one-page PDF with text at the given (x, y, text) positions, in a
    standard font (no font file needed). \\x95 is a bullet in WinAnsi."""
    stream = "".join(f"BT /F1 10 Tf {x} {y} Td ({t}) Tj ET\n" for x, y, t in rows).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] /Contents 4 0 R "
        f"/Resources << /Font << /F1 5 0 R >> >> >>".encode(),
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"endstream",
        f"<< /Type /Font /Subtype /Type1 /BaseFont /{font} /Encoding /WinAnsiEncoding >>".encode(),
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return out


TRUE_WIDTH = 470  # the width the "word processor" wrapped these bullets at
BULLETS = [
    "Developed a master data platform combining finance hierarchies with exchange rates for 40 currencies",
    "Launched a near-real-time lakehouse for 10 power plants, cutting data delay from one day to 5 minutes, "
    "with a retry framework reloading only failed slots",
    "Consolidated 10 plant notebooks into one parameterised pipeline, cutting capacity 86% and runtime 37% "
    "for the whole data platform team at the company",
]


def cv_pdf(font="Helvetica"):
    layout = {"font": "Arial", "size": 10.0, "bulletWidth": TRUE_WIDTH}
    rows, y = [(42, 790, "EXPERIENCE")], 770
    for bullet in BULLETS:
        for i, line in enumerate(wrap(bullet, layout)):
            if i == 0:
                rows.append((60, y, "\x95"))
            rows.append((78, y, line))
            y -= 14
    return make_pdf(rows, font), y + 14


def test_the_layout_is_read_from_the_pdf():
    pdf, lowest = cv_pdf()
    layout = read_layout(pdf)
    assert (layout["font"], layout["size"], layout["pages"], layout["lineHeight"]) == ("Arial", 10.0, 1, 14.0)
    # Where its own bullets wrap pins down the width they had
    assert abs(layout["bulletWidth"] - TRUE_WIDTH) < 10
    assert layout["check"]["bullets"] == 3 and layout["check"]["measuredRight"] == 3
    # Room left: from the lowest text down to a bottom margin like the left one (42)
    assert 0 < layout["spareLines"] and abs(layout["spareLines"] - (lowest - 2.2 - 42) / 14) < 1


def test_a_pdf_that_cant_be_measured_says_why():
    with pytest.raises(LayoutError, match="couldn't be read"):
        read_layout(b"not a pdf")
    with pytest.raises(LayoutError, match="Courier"):
        read_layout(cv_pdf(font="Courier")[0])
    with pytest.raises(LayoutError, match="no bullet points"):
        read_layout(make_pdf([(42, 700, "Just a line of text")]))


def test_read_cv_measures_the_pdf_for_the_rest_of_the_run():
    pdf, _ = cv_pdf()
    ctx = RunContext(rules=CheckContext())
    ctx.trace = [{"node": "read_cv"}]
    ctx._entry = ctx.trace[0]
    state = pipeline.read_cv(TailorState(run_id="r", tracking_id=1, cv={"sections": []}, jd_text="jd", cv_pdf=pdf), ctx)
    assert state.layout["font"] == "Arial" and ctx.rules.layout == state.layout and state.cv_pdf is None
    assert "measured from its PDF: Arial 10 pt" in ctx.trace[0]["note"]
    assert "line breaks match on 3 of 3 bullets" in ctx.trace[0]["note"]


# ---------------------------------------------------------------------------
# the page budget and the final check
# ---------------------------------------------------------------------------
CV = {"sections": [{"title": "Experience", "entries": [{"heading": "EGCO", "bullets": [
    "Built a retry framework cutting retry compute 99%",
]}]}]}


def add_one_line():
    return ChangePlan(changes=[Change(type="add", target="0.0", new_text="Merged 10 notebooks into one pipeline",
                                      order=None, reason="why", priority="optional", fact_ids=[])], keep_as_is=[])


def test_a_plan_may_use_the_room_left_on_the_page():
    assert lines_over(CV, add_one_line(), CheckContext()) == 1  # not measured: may not get longer
    assert lines_over(CV, add_one_line(), CheckContext(layout=CALIBRI)) == 0  # 1 line free: fits
    cards = []
    make_verdict(cards, 2, measured=True)
    assert cards[0]["reason"].startswith("These changes need 2 lines more than the page has room for.")


def test_finishing_says_whether_it_still_fits_on_one_page():
    add = {"id": "c1", "type": "add", "target": "0.0", "newText": "Merged 10 notebooks into one pipeline",
           "orderIds": None, "reason": "why", "priority": "optional", "facts": [],
           "decision": {"action": "accept", "finalText": None}}
    fits = finish_review(CV, [add], CheckContext(layout=CALIBRI))
    assert fits["page"] == {"pages": 1, "spareLines": 0.87} and fits["status"] == "ready"
    tight = finish_review(CV, [add], CheckContext(layout={**CALIBRI, "spareLines": 0.5}))
    assert tight["page"]["spareLines"] == -0.5 and tight["status"] == "check"
