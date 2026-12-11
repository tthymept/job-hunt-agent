"""
prepare.py
----------
Turns each case's master_cv.pdf and final_cv.pdf into the JSON the evals read,
using the same extraction as the app (extract_agent.py). Each PDF is read
once; delete a .json to read its PDF again.

    uv run python -m evals.prepare

Open every new .json and check it by hand once. An extraction mistake (a
bullet split in two, a line under the wrong entry) would skew every score.
"""

import json
import os

from dotenv import load_dotenv

from evals.cases import CASES_DIR, read_jd
from evals.llm_cache import CachedClient


def main() -> None:
    load_dotenv()
    from google import genai
    from job_hunt_agent import extract_agent

    client = CachedClient(genai.Client(api_key=os.environ["GEMINI_API_KEY"]), min_interval=4.0)
    extract_agent.gemini_client = client

    folders = sorted(p for p in CASES_DIR.iterdir() if p.is_dir()) if CASES_DIR.exists() else []
    if not folders:
        raise SystemExit(f"No case folders in {CASES_DIR}. See evals/cases.py for the layout.")

    for folder in folders:
        print(f"\n{folder.name}")
        meta_path = folder / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        if read_jd(folder, meta) is None:
            print("  ! no job_description.txt and no role in meta.json")
        for stem in ("master_cv", "final_cv"):
            pdf, out = folder / f"{stem}.pdf", folder / f"{stem}.json"
            if out.exists():
                print(f"  {stem}.json already there")
                continue
            if not pdf.exists():
                print(f"  ! no {stem}.pdf or {stem}.json")
                continue
            structured = extract_agent.extract_cv_structure(pdf.read_bytes())
            out.write_text(json.dumps(structured, indent=2, ensure_ascii=False), encoding="utf-8")
            sections = structured.get("sections", [])
            bullets = sum(len(e.get("bullets") or []) for s in sections for e in s.get("entries", []))
            print(f"  {stem}.json: {len(sections)} sections, {bullets} lines. Check it by hand.")


if __name__ == "__main__":
    main()
