"""
measure.py
----------
Line counts measured, not guessed (step 12). Until now a bullet's lines were
estimated from its number of characters; but in Calibri a "W" is more than four
times as wide as an "i", so new wording, or a CV with other margins, could
wrap differently from the guess.

    widths       each character's width in the CV's font. Calibri, Arial, Times
                 New Roman and Cambria can't be shipped, but free fonts with the
                 same letter widths can: Carlito, Arimo, Tinos and Caladea (all
                 SIL Open Font License). font_widths.json holds only their widths.
    wrap         wraps text at a width in points, word by word (and after a
                 hyphen inside a word), the way Word and Google Docs do
    read_layout  reads the CV's own PDF: the font, the width a bullet's text can
                 use, the line spacing and the room left at the bottom of the
                 page. The width is taken from where the PDF's own bullets wrap,
                 and wrapping them again with the widths shows how well the
                 measurement matches the real page.

The layout is a small dict, saved with the run: {font, size, pages, bulletWidth,
lineHeight, spareLines, check}. All code, no LLM.

Rebuild font_widths.json from the font files (fonttools, a dev dependency):
    uv run python -m job_hunt_agent.cv_tailor.measure Carlito-Regular.ttf ...
"""

import io
import json
import re
import statistics
from functools import cache
from pathlib import Path

WIDTHS_FILE = Path(__file__).with_name("font_widths.json")

# The free font with the same letter widths as each common CV font. Keys are
# font names squashed (lowercase, no spaces or dashes), as a PDF names them.
FONT_FAMILIES = {
    "calibri": "Calibri", "carlito": "Calibri",
    "arial": "Arial", "arialmt": "Arial", "helvetica": "Arial", "arimo": "Arial", "liberationsans": "Arial",
    "timesnewroman": "Times New Roman", "timesnewromanpsmt": "Times New Roman", "times": "Times New Roman",
    "timesroman": "Times New Roman", "tinos": "Times New Roman", "liberationserif": "Times New Roman",
    "cambria": "Cambria", "caladea": "Cambria",
}
# What makes a line start with a bullet: a bullet character, or any character
# from a symbol font (Word's bullet is a Symbol-font glyph)
BULLETS = "•●▪◦‣∙·-–*"
SYMBOL_FONTS = ("symbol", "wingding", "zapf")


class LayoutError(Exception):
    """The PDF can't be measured (not readable, an unknown font, no bullets);
    line counts stay estimated."""


@cache
def widths() -> dict:
    return json.loads(WIDTHS_FILE.read_text(encoding="utf-8"))


def text_width(text: str, font: str, size: float) -> float:
    """The width of text in points, in this font and size."""
    table = widths()[font]
    chars = table["widths"]
    default = table["default"]
    return sum(chars.get(c, default) for c in text) * size / table["unitsPerEm"]


def pieces(text: str) -> list[tuple[str, str]]:
    """The places a line may break: (piece, what joins it to the next), where
    the join is a space, or nothing after a hyphen inside a word
    ("fault-" + "tolerant")."""
    found = []
    for word in text.split():
        parts = re.split(r"(?<=[A-Za-z0-9]-)(?=[A-Za-z0-9])", word)
        found += [(p, "") for p in parts[:-1]] + [(parts[-1], " ")]
    return found


def wrap(text: str, layout: dict) -> list[str]:
    """The lines text takes in a bullet of this layout: each line holds as many
    whole pieces as fit in its width."""
    font, size, width = layout["font"], layout["size"], layout["bulletWidth"]
    lines, current, join = [], "", ""
    for piece, after in pieces(text):
        candidate = current + join + piece if current else piece
        if current and text_width(candidate, font, size) > width:
            lines.append(current)
            candidate = piece
        current, join = candidate, after
    if current:
        lines.append(current)
    return lines


def fill(line: str, layout: dict) -> float:
    """How much of a bullet's width a line uses, 0 to 1."""
    return text_width(line, layout["font"], layout["size"]) / layout["bulletWidth"]


# ---------------------------------------------------------------------------
# READING THE CV'S PDF
# ---------------------------------------------------------------------------
def family(fontname: str) -> str | None:
    """"ABCDEF+Calibri-Bold" -> "Calibri", if we have its widths."""
    name = fontname.split("+")[-1]
    name = re.split(r"[-,]", name)[0]
    key = re.sub(r"[\s_]", "", name).lower()
    for suffix in ("", "mt", "psmt"):
        if key.removesuffix(suffix) in FONT_FAMILIES:
            return FONT_FAMILIES[key.removesuffix(suffix)]
    return None


def is_bullet(char) -> bool:
    text = char.get_text()
    return (text in BULLETS or any(s in char.fontname.lower() for s in SYMBOL_FONTS)
            or (len(text) == 1 and 0xE000 <= ord(text) <= 0xF8FF))


def rows_of(page, LTChar) -> list[list]:
    """The page's characters as rows of text (one per baseline), top to
    bottom, each sorted left to right."""
    chars = []

    def walk(obj):
        if isinstance(obj, LTChar):
            chars.append(obj)
        elif hasattr(obj, "__iter__"):
            for child in obj:
                walk(child)
    walk(page)
    rows = []
    for char in sorted(chars, key=lambda c: -c.y0):
        if rows and abs(rows[-1][0].y0 - char.y0) < 1.5:
            rows[-1].append(char)
        else:
            rows.append([char])
    return [sorted(row, key=lambda c: c.x0) for row in rows]


def row_text(chars) -> str:
    """A row's text, with a space wherever the PDF leaves a gap between
    characters (PDFs often don't store spaces)."""
    out = ""
    for prev, char in zip([None, *chars], chars):
        if prev is not None and char.x0 - prev.x1 > 0.15 * char.size and not out.endswith(" "):
            out += " "
        out += char.get_text()
    return re.sub(r"\s+", " ", out).strip()


def paragraphs(rows: list[list], size: float) -> list[dict]:
    """The bullets on a page: a row starting with a bullet, plus the rows under
    it that start where its text starts. Each is {x, rows}, where x is where
    the text starts and rows are lists of the text's characters."""
    found, current = [], None
    for row in rows:
        body = [c for c in row if abs(c.size - size) < 0.6 and c.get_text().strip()]
        if not body:
            current = None
            continue
        if is_bullet(body[0]):
            text = [c for c in body[1:] if not is_bullet(c)]
            current = {"x": text[0].x0, "rows": [text]} if text else None
            if current:
                found.append(current)
        elif current and abs(body[0].x0 - current["x"]) < 2 and current["rows"][-1][0].y0 - body[0].y0 < 2.5 * size:
            current["rows"].append(body)
        else:
            current = None
    return found


def read_layout(pdf: bytes) -> dict:
    """The layout of the CV in this PDF (see the module docstring). Raises
    LayoutError when it can't be measured."""
    from pdfminer.high_level import extract_pages  # loaded only when a CV is measured
    from pdfminer.layout import LTChar

    try:
        pages = list(extract_pages(io.BytesIO(pdf)))
    except Exception as e:
        raise LayoutError(f"the PDF couldn't be read ({type(e).__name__})") from e
    if not pages:
        raise LayoutError("the PDF has no pages")
    page_rows = [rows_of(p, LTChar) for p in pages]
    chars = [c for rows in page_rows for row in rows for c in row if c.get_text().strip()]
    if not chars:
        raise LayoutError("the PDF has no text (a scan?)")

    # The body text: the most common size, and its most common font
    size = statistics.mode(round(c.size, 1) for c in chars)
    body = [c for c in chars if abs(c.size - size) < 0.6 and not is_bullet(c)]
    names = statistics.mode(c.fontname.split("+")[-1] for c in body)
    font = family(names)
    if font is None:
        raise LayoutError(f"its font ({names}) can't be measured yet")

    found = [p for rows in page_rows for p in paragraphs(rows, size)]
    if not found:
        raise LayoutError("no bullet points were found in it")

    # The width a bullet's text can use: each wrapped line fits in it, and
    # wouldn't have with the next piece too. Positions come from the PDF itself.
    space = text_width(" ", font, size)
    low, high = 0.0, float("inf")
    for p in found:
        for row, below in zip(p["rows"], p["rows"][1:]):
            used = row[-1].x1 - p["x"]
            first = pieces(row_text(below))[0][0]
            joined_by = "" if row_text(row).endswith("-") else space
            low = max(low, used)
            high = min(high, used + (joined_by and space) + text_width(first, font, size))
        low = max(low, p["rows"][-1][-1].x1 - p["x"])
    # A first guess from even margins (the right one the same as the left),
    # moved into the range the PDF's own wrapping allows
    margin = min(c.x0 for c in chars)
    guess = pages[0].width - margin - min(p["x"] for p in found)
    bullet_width = min(max(guess, low), high - 0.05) if low < high else guess

    # Line spacing: between lines of the same bullet
    gaps = [a[0].y0 - b[0].y0 for p in found for a, b in zip(p["rows"], p["rows"][1:])]
    line_height = statistics.median(gaps) if gaps else size * 1.2

    # Room at the bottom of the last page, taking the bottom margin to be the
    # same as the left one (the cautious reading: most CVs use even margins)
    last = [c for row in page_rows[-1] for c in row if c.get_text().strip()]
    spare = (min(c.y0 for c in last) - margin) / line_height

    layout = {"font": font, "size": size, "pages": len(pages), "bulletWidth": round(bullet_width, 2),
              "lineHeight": round(line_height, 2), "spareLines": round(spare, 2)}
    layout["check"] = check_against_pdf(found, layout)
    return layout


def check_against_pdf(found: list[dict], layout: dict, chars_per_line: int = 113) -> dict:
    """Wraps each of the PDF's own bullets again: how many come out with the
    same number of lines as on the page, measured and with the old character
    guess (the step 1 estimate, kept for comparison)."""
    measured = guessed = 0
    for p in found:
        texts = [row_text(r) for r in p["rows"]]
        text = "".join(t + ("" if t.endswith("-") else " ") for t in texts).strip()
        measured += len(wrap(text, layout)) == len(texts)
        guessed += len(guess_wrap(text, chars_per_line)) == len(texts)
    return {"bullets": len(found), "measuredRight": measured, "guessedRight": guessed}


def guess_wrap(text: str, chars_per_line: int) -> list[str]:
    """The old estimate: whole words, at most chars_per_line characters a line."""
    lines, current = [], ""
    for word in text.split():
        candidate = f"{current} {word}" if current else word
        if current and len(candidate) > chars_per_line:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


# ---------------------------------------------------------------------------
# BUILDING font_widths.json
# ---------------------------------------------------------------------------
# Printable ASCII, Latin-1, and the punctuation CVs use
CHARS = ([chr(c) for c in range(32, 127)] + [chr(c) for c in range(160, 256)]
         + list("–—‘’“”•…€·›‹™→←×≈≤≥"))
SOURCES = {"Carlito": "Calibri", "Arimo": "Arial", "Tinos": "Times New Roman", "Caladea": "Cambria"}


def build_widths(font_files: list[str]) -> dict:
    from fontTools.ttLib import TTFont  # dev dependency

    table = {}
    for path in font_files:
        font = TTFont(path)
        name = font["name"].getDebugName(1)
        cmap, hmtx = font.getBestCmap(), font["hmtx"]
        chars = {c: hmtx[cmap[ord(c)]][0] for c in CHARS if ord(c) in cmap}
        letters = [chars[c] for c in "abcdefghijklmnopqrstuvwxyz"]
        table[SOURCES[name]] = {
            "source": f"{name} (SIL Open Font License), metric-compatible with {SOURCES[name]}",
            "unitsPerEm": font["head"].unitsPerEm,
            "default": round(sum(letters) / len(letters)),
            "widths": chars,
        }
    return table


if __name__ == "__main__":
    import sys
    WIDTHS_FILE.write_text(json.dumps(build_widths(sys.argv[1:]), ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {WIDTHS_FILE}")
