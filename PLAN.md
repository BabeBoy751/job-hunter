# JobHunter v2 — plan & status

Status icons: ⬜ todo · 🔄 in progress · ✅ done · ⛔ blocked

## Design (agreed 2026-12-18)
- No server. GitHub Actions only, public repo on a separate (machine) GitHub account.
- Trigger: cron-job.org (Africa/Cairo, 08:00–23:30 every 30 min) → `workflow_dispatch` with a fine-grained PAT (this repo, Actions r/w). Fallback `schedule` every 3h. `concurrency` prevents overlaps.
- No emails 00:00–08:00. Every search = last 24h, first page only, newest first.
- Sources: LinkedIn guest jobs (one combined OR query, location Egypt), Workable search, company careers pages (ATS JSON APIs first; HTML diff + LLM extraction otherwise). LinkedIn posts = optional experiment. No Wuzzuf/Forasna/Bayt. Never log in, never bypass bot protection, no proxies.
- Filter: Cairo/Giza/Alexandria + remote only if Egyptian company or job accepts Egypt.
- All levels sent with tags. CV tailored only for Junior/Mid/Senior/Unknown on flutter/se tracks. Far-off roles = 🔸 gap with missing skills, no CV.
- Dedup: `state/sent.json` (uid + company|title key). Never resend.
- Email: bot Gmail (SMTP + app password) → user's inbox `+jobhunter`. Each email: link(s), company profile, ATS before/after (deterministic), added + missing keywords, apply message, CV as PDF + DOCX.
- LLM: Groq gpt-oss-120b → Gemini. If all fail: send the job now marked "CV coming", queue it in `state/pending.json`, then send a reply-threaded email with the CV later.
- The LLM never invents skills/experience (validator).
- Weekly Friday market report: top skills demanded, have vs missing.
- Secrets: CVs + profile encrypted with Fernet (`secrets/*.enc`), key in Secrets `JH_KEY`.

## Contracts (do not change without updating all users)
- `src/jobhunter/models.py`: Job, TailoredCV, SourceBlocked, LLMUnavailable
- `src/jobhunter/sources/base.py`: Source protocol, make_client()
- `src/jobhunter/tailoring/llm.py`: LLM protocol, default_llm()
- `config/settings.yaml`

## Tasks
| # | Task | Model | Status |
|---|---|---|---|
| T1 | Skeleton: config loader, crypto script, workflows | haiku | ✅ |
| T2 | Alexandria xlsx → companies.yaml | haiku | ✅ |
| T3 | Cairo/Giza companies research + careers URLs + ATS type | sonnet | ✅ |
| T4 | LinkedIn guest source | sonnet | ✅ |
| T5 | Workable search + ATS JSON APIs | sonnet | ✅ |
| T6 | Careers HTML diff + LLM extraction | sonnet | ✅ |
| T7 | Filters: city/remote, level, track, gap skills | sonnet | ✅ |
| T8 | Dedup state | haiku | ✅ |
| T9 | ATS score + keyword extraction | sonnet | ✅ |
| T10 | CV tailoring + validator + PDF | opus | ✅ |
| T11 | Email composer + SMTP + threading | sonnet | ✅ |
| T12 | Weekly market report | sonnet | ✅ |
| T13 | Pipeline integration + e2e tests | opus | ✅ |
| T14 | docs/SETUP.md | haiku | ✅ |

## Status notes (T13, 2026-12-18)
- Full suite green (`python -m pytest -q`: 146 passed). Pipeline e2e tests in tests/test_pipeline.py.
- CLI: `python -m jobhunter.main run [--force] [--limit N] | weekly | check-sources | validate-companies`.
- Per-source intervals (`search.<source>.interval_minutes`; ats/careers default 180) and 429 backoff
  (`search.blocked_backoff_minutes`, 60) tracked in `state/source_runs.json`. Rejected jobs in `state/seen.json` (3 days).
- Workable company API: widget endpoint first, falls back to the v3 POST API (`/api/v3/accounts/<slug>/jobs`) on 404.
- UNVERIFIED until the first Actions run: LinkedIn guest API (429 from the dev PC), PDF conversion via
  LibreOffice on ubuntu, real SMTP sending, careers HTML + LLM extraction against live pages.
