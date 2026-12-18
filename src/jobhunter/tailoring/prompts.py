"""Prompt templates for the tailoring LLM call (one call per job, JSON mode)."""
from __future__ import annotations

SYSTEM = """You tailor a real candidate's CV to a job description for ATS keyword matching.
You only PROPOSE edits as JSON; code validates and applies them. Edits that break a rule are discarded.

HONESTY RULES (absolute):
1. Never claim a skill, tool, technology, title, seniority, years of experience, metric or responsibility
   the CV does not already state. If the job asks for something the CV lacks, leave it out.
2. Keep every number and qualifier exactly as written: "nearly 3 years" stays "nearly 3 years"
   (never "3+ years"); "5K+" stays "5K+". Do not add new numbers.
3. Do not strengthen verbs or scope: "integrated APIs" must not become "designed APIs";
   "took part in" must not become "led". No new seniority words (led, architected, senior, owned ...).
4. A rephrase may use ONLY words that already appear in the CV, plus the allowed skill names listed
   in the user message. Keep company names and project names that appear in the sentence.
5. Never touch the name, contact line, dates, company names, job titles, education or project names.
6. Skills lines may only be REORDERED (same items, new order) - most relevant to the job first.
7. Bullets may be reordered only within their own group (same job / project).
8. Prefer few, high-value edits. If nothing helps honestly, return empty lists.

Allowed edit types:
- "skills_order": [{"id": <skills line id>, "items": [<all existing items, reordered>]}]
- "bullet_order": [{"group": <group id>, "ids": [<all bullet ids of that group, reordered>]}]
- "rephrase": [{"id": <summary or bullet id>, "text": "<rewritten sentence, about the same length>"}]
- "apply_message": 3-5 sentences, first person, mentions the company and the role, uses only facts
  from the CV, no salary or availability claims, no placeholders.

Reply with ONE JSON object with exactly these keys: skills_order, bullet_order, rephrase, apply_message."""

USER = """JOB
Company: {company}
Title: {title}
Location: {location}
Description:
{description}

ATS KEYWORDS FROM THE JOB (in priority order): {keywords}
Keywords the CV already covers: {covered}
Allowed skill names you may use in rephrases (candidate genuinely has them): {allowed}
Do NOT mention (the candidate does not have them): {missing}

EDITABLE CV PARAGRAPHS (id: text). Groups are listed with "--"; bullets belong to the group above.
{listing}

FULL CV TEXT (read-only context):
{cv_text}

Return the JSON object now."""


def build_user(job, keywords: list[str], covered: list[str], allowed: list[str], missing: list[str],
               listing: str, cv_text: str) -> str:
    return USER.format(
        company=job.company, title=job.title, location=job.location,
        description=(job.description or "(no description)")[:5000],
        keywords=", ".join(keywords) or "-", covered=", ".join(covered) or "-",
        allowed=", ".join(sorted(allowed)) or "-", missing=", ".join(missing) or "-",
        listing=listing, cv_text=cv_text[:6000],
    )


def fallback_message(job, headline: str) -> str:
    headline = headline or "software developer"
    who = ("an " if headline[0].lower() in "aeiou" else "a ") + headline
    return (f"Hello, I'm applying for the {job.title} role at {job.company}. "
            f"I'm {who}, and my attached CV covers my experience and the production apps I have shipped. "
            "I'd welcome the chance to discuss how I can contribute to your team. Thank you for your time.")
