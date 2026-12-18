"""Seniority detection from title, LinkedIn seniority line and years of experience."""
from __future__ import annotations

import re

from jobhunter.models import Level

_TITLE_RULES: list[tuple[Level, re.Pattern]] = [(lvl, re.compile(p, re.IGNORECASE)) for lvl, p in [
    ("Intern", r"\b(intern|internship|trainee|تدريب)\b|\bintern\b"),
    ("Junior", r"\b(junior|jr|entry[- ]level|entry|graduate|fresh(er)?|fresh graduate)\b"),
    ("Manager", r"\b(manager|director|vp|vice president|cto)\b"),
    ("Lead", r"\b(lead|principal|staff|architect|head)\b"),
    ("Senior", r"\b(senior|sr)\b"),
    ("Mid", r"\b(mid|mid[- ]?level|intermediate)\b"),
]]
_SENIORITY_LINE = re.compile(r"seniority level\s*[:\-]?\s*([A-Za-z\- ]+)", re.IGNORECASE)
_YEARS_UNIT = r"(?:years?|yrs?|سنوات|سنة|سنين)"
_YEARS = re.compile(rf"(\d{{1,2}})\s*\+?\s*(?:(?:-|–|to|الى|إلى)\s*(\d{{1,2}})\s*\+?\s*)?{_YEARS_UNIT}", re.IGNORECASE)
_EXP_CTX = re.compile(r"experience|exp\b|خبرة|minimum|at least|min\b|required", re.IGNORECASE)


def parse_years(text: str) -> int | None:
    """Minimum years of experience mentioned near an experience/minimum cue."""
    vals = []
    for m in _YEARS.finditer(text or ""):
        ctx = text[max(0, m.start() - 50): m.end() + 50]
        if _EXP_CTX.search(ctx) and int(m.group(1)) <= 20:
            vals.append(int(m.group(1)))
    return min(vals) if vals else None


def _from_years(y: int) -> Level:
    return "Junior" if y <= 1 else "Mid" if y <= 4 else "Senior" if y <= 7 else "Lead"


def detect_level(title: str, description: str) -> tuple[Level, int | None]:
    years = parse_years(f"{title}. {description}")
    for lvl, pat in _TITLE_RULES:
        if pat.search(title or ""):
            return lvl, years
    fallback: Level | None = None
    m = _SENIORITY_LINE.search(description or "")
    if m:
        s = m.group(1).strip().lower()
        if "intern" in s:
            return "Intern", years
        if "entry" in s:
            return "Junior", years
        if "director" in s or "executive" in s:
            return "Manager", years
        if "mid" in s or "associate" in s:
            fallback = "Mid"
    if years is not None:
        return _from_years(years), years
    return (fallback or "Unknown"), years
