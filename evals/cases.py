"""
cases.py
--------
Loads the eval cases: your real applications, one folder each.

evals/cases/<name>/          (gitignored: it holds your real CVs)
    job_description.txt      the JD. If there was none, leave it out and put
                             {"role": ..., "company_type": ...} in meta.json
    master_cv.pdf / .json    the CV you started this one from
    final_cv.pdf / .json     the CV you actually sent
    meta.json                optional: {"company_type": "...", "role": "...", "notes": "..."}

`uv run python -m evals.prepare` turns the PDFs into the .json files once.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

CASES_DIR = Path(__file__).parent / "cases"


@dataclass
class Case:
    name: str
    jd: str
    master_cv: dict
    final_cv: dict
    meta: dict = field(default_factory=dict)
    # Your confirmed facts (the same for every case), for pipelines that use them
    facts: list[dict] = field(default_factory=list)


def read_jd(folder: Path, meta: dict) -> str | None:
    jd_path = folder / "job_description.txt"
    if jd_path.exists():
        return jd_path.read_text(encoding="utf-8").strip()
    if meta.get("role"):
        # Behaviour spec §1: with no JD, the company type and chosen role stand in for it
        return f"Role: {meta['role']}\nCompany type: {meta.get('company_type', 'unknown')}"
    return None


def load_cases(names: list[str] | None = None, cases_dir: Path = CASES_DIR) -> list[Case]:
    """Every complete case, sorted by name. Incomplete ones are skipped with a note."""
    cases = []
    folders = sorted(p for p in cases_dir.iterdir() if p.is_dir()) if cases_dir.exists() else []
    for folder in folders:
        if names and folder.name not in names:
            continue
        meta_path = folder / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        missing = [f for f in ("master_cv.json", "final_cv.json") if not (folder / f).exists()]
        jd = read_jd(folder, meta)
        if jd is None:
            missing.append("job_description.txt (or a role in meta.json)")
        if missing:
            print(f"Skipping {folder.name}: missing {', '.join(missing)}")
            continue
        cases.append(Case(
            name=folder.name,
            jd=jd,
            master_cv=json.loads((folder / "master_cv.json").read_text(encoding="utf-8")),
            final_cv=json.loads((folder / "final_cv.json").read_text(encoding="utf-8")),
            meta=meta,
        ))
    return cases
