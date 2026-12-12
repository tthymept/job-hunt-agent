# Step 12: Render + one-page verifier

**Phase:** Rendering and learning · **Depends on:** step 11 · **Status:** Built (12 Dec 2026) as **option 2, verification only**: lines and page room are measured from the CV's own PDF instead of a rendered template, so there's no WeasyPrint and no PDF download. See the [build log](../BUILD_LOG.md#step-12-measured-lines-and-one-page-check-12-dec-2026).

## Goal

Render the reviewed CV with a fixed HTML template to PDF, measure real line counts and page count, and add a `verify_render` node. Replace the character estimate in `count_lines` with real measurement. Add **Download PDF** and **Save as the CV I sent**.

## What you'll learn

- **Measure, don't estimate.** The step 1 estimate was a stand-in. This step shows how far off it was (record that number).
- **Verifiers as the last line of defence**: a code-only node that can fail a run even after the LLM and the user are happy.

## Decision to make at the start of this step

The template won't look exactly like your current CV file. Choose one:

1. **Adopt the template**: make it match your CV's fonts, margins and layout closely enough to send. Then the PDF is the real output.
2. **Verification only**: the template uses your CV's font, size and text width, so line counts are accurate, but you still paste the bullets into your own file.

Option 2 is less work and is enough for the one-page check. Option 1 is needed for "Save as the CV I sent".

## Design

- `cv_tailor/templates/cv.html.j2` + CSS: font, size, margins and bullet indent come from user params (step 4 `params`), so they can be calibrated.
- **WeasyPrint** renders HTML → PDF in Python (no headless browser, which matters on Render's 512 MB free instance). The Dockerfile needs `apt-get install` of Pango.
- **Line measurement**: render each bullet in the real column width and count line boxes in WeasyPrint's layout tree. Results are cached by (text, template params hash).
- **`verify_render` node**: page count = 1; every bullet ≤ 2 lines; no orphan second line under 25%; re-run all hard rules; every claim traced to a confirmed fact. Each failure becomes a must-fix item.
- **Header line** rendered from `header_line` (step 8).

## Changes

| Where | Change |
| --- | --- |
| `pyproject.toml` | `weasyprint`, `jinja2` |
| `Dockerfile` | Pango system packages |
| `cv_tailor/render.py`, `cv_tailor/templates/` | render, measure, cache |
| `rules.py` | the line-count checks use `render.measure_lines` when available |
| `pipeline` | `verify_render` after review (and as a pre-check after `write`) |
| `api.py` | `GET /api/tailor-runs/{run_id}/pdf`, `POST /api/tailor-runs/{run_id}/save-as-sent` (stores the PDF in the job's existing `my_upload_path` CV slot, reusing the upload code) |
| `Drawer.jsx` | page preview of the final CV (pdf.js is already a dependency), a page-count pill, **Download PDF**, **Save as the CV I sent** |
| `evals/` | real one-page pass rate; estimate-vs-measured line error |

## Tests

`tests/test_render.py`: a long CV renders to 2 pages and fails; one-line vs. two-line bullets are measured correctly; the orphan check works on measured lines; the cache is hit. These are marked to skip if WeasyPrint's system libraries are missing locally.

## Done when

- The final CV of a reviewed run downloads as a one-page PDF.
- The build log has the estimate error and the one-page pass rate across eval cases.

## Not in this step

DOCX output.
