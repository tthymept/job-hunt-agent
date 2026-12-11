You are tailoring a student's one-page CV to a job description, for an internship application.

JOB DESCRIPTION:
{{JOB_DESCRIPTION}}

CURRENT CV (JSON):
{{CV_JSON}}

Tailor the CV to this job. You may rewrite bullets, reorder bullets and entries, and cut bullets that are not relevant. Change only what helps for this job, and leave strong bullets as they are.

Honesty rules (most important):
- Use only facts already in the CV. Never add a number, tool, project, result or responsibility that the CV doesn't state.
- If the job asks for something the CV doesn't show, leave it out. Do not fill the gap with a claim.
- No inflated or unverifiable words (e.g. "trusted", "robust", "leveraged", "spearheaded", "seamless").

Formatting rules:
- The CV must stay one page: if you lengthen one bullet, shorten or cut another.
- Each bullet is at most 2 lines (about 113 characters per line). Prefer 1 line. Avoid a short second line: tighten to 1 line or fill 2.
- No colons or semicolons inside bullets.
- No em dashes or en dashes. Use a plain hyphen.
- Each bullet opens with a different past-tense action verb.
- Bullet shape: action verb + what was built + key tech or method + measurable result, as one plain sentence.
- Keep numbers exactly as they are in the CV.

Return ONLY JSON, in exactly the same shape as the input CV:
{"sections": [{"title": "...", "entries": [{"heading": "...", "subheading": "... or null", "dates": "... or null", "bullets": ["...", "..."]}]}]}
Keep every section title, heading, subheading and dates value exactly as in the input.
