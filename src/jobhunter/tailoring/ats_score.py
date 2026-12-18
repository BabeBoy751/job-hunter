"""Deterministic ATS keyword coverage: JD keywords vs CV text. No LLM, no network."""
from __future__ import annotations

import re
from pathlib import Path

import docx

from . import skills as sk

_NICE_RE = re.compile(r"nice[\s-]*to[\s-]*have|bonus|preferred|plus\b|good to have|desirable|advantage", re.I)
_REQ_RE = re.compile(r"requirement|must[\s-]*have|required|qualification|what you['’]?ll need|you have|skills", re.I)
_LEVEL = {"senior", "junior", "lead", "staff", "principal", "sr", "jr", "intern", "mid", "level", "entry"}
_SPLIT = re.compile(r"\s*(?:[-–—|/,@:]|\bat\b|\bfor\b)\s*", re.I)
_W = {"title": 20, "required": 65, "nice": 15}


class Keywords(list):
    """list[str] of keywords; `.nice` is the subset that appears only in nice-to-have sections."""

    nice: frozenset = frozenset()


def docx_text(path) -> str:
    """All text of a .docx: paragraphs and table cells (nested tables included)."""
    d = docx.Document(str(path))
    out = [p.text for p in d.paragraphs]

    def walk(tables):
        for t in tables:
            for row in t.rows:
                for cell in row.cells:
                    out.extend(p.text for p in cell.paragraphs)
                    walk(cell.tables)

    walk(d.tables)
    return "\n".join(x for x in out if x.strip())


def _title_phrases(title: str) -> list[str]:
    title = re.sub(r"\(.*?\)|\[.*?\]", " ", title or "")
    out: list[str] = []
    for seg in _SPLIT.split(title):
        words = [w for w in re.findall(r"[A-Za-z0-9#+.]+", seg) if w.lower() not in _LEVEL]
        phrase = " ".join(words).lower()
        bare = " ".join(w for w in words if not sk.find_skills(w)).lower()  # "mobile developer" w/o "flutter"
        for ph, n in ((phrase, len(words)), (bare, len(bare.split()))):
            if n >= 2 and ph not in out:
                out.append(ph)
    return out[:5]


def _nice_flags(description: str) -> list[tuple[str, bool]]:
    """Split description into (line, in_nice_section) using header-like lines."""
    nice, res = False, []
    for line in (description or "").splitlines():
        s = line.strip()
        if s and len(s) < 60 and not s.startswith(("-", "*", "•")) or (s.endswith(":") and len(s) < 60):
            if _NICE_RE.search(s):
                nice = True
            elif _REQ_RE.search(s) or s.endswith(":"):
                nice = False
        res.append((line, nice))
    return res


def jd_keywords(title: str, description: str) -> list[str]:
    """Ordered keywords: skills in the title, other required skills (by mentions), nice-to-have skills,
    then up to 5 non-skill title phrases. Returns a `Keywords` list (`.nice` = nice-to-have-only skills)."""
    title, description = title or "", description or ""
    in_title = set(sk.find_skills(title))
    flags = _nice_flags(description)
    pats = {s.name: s.pattern for s in sk.load_skills()}
    stats = {}
    for name in sk.find_skills(f"{title}\n{description}"):
        req = nice = 0
        for line, is_nice in flags:
            n = len(pats[name].findall(line))
            if is_nice:
                nice += n
            else:
                req += n
        stats[name] = (req, nice)
    nice_only = {n for n, (r, k) in stats.items() if r == 0 and k > 0 and n not in in_title}
    order = {n: i for i, n in enumerate(stats)}
    ranked = sorted(stats, key=lambda n: (n not in in_title, n in nice_only,
                                          -(sum(stats[n]) + len(pats[n].findall(title))), order[n]))
    kw = Keywords(ranked)
    kw.extend(p for p in _title_phrases(title) if p not in stats)
    kw.nice = frozenset(nice_only)
    return kw


def _present(cv_text: str, kw: str) -> bool:
    pats = {s.name: s.pattern for s in sk.load_skills()}
    if kw in pats:
        return bool(pats[kw].search(cv_text))
    low, k = cv_text.lower(), kw.lower()
    alts = {k, k.replace("developer", "engineer"), k.replace("engineer", "developer")}
    return any(a in low for a in alts)


def coverage(cv_text: str, keywords: list[str]) -> tuple[list[str], list[str]]:
    """(covered, uncovered) keywords, preserving order."""
    cov, unc = [], []
    for k in keywords:
        (cov if _present(cv_text, k) else unc).append(k)
    return cov, unc


def score(cv_text: str, keywords: list[str]) -> int:
    """0-100 weighted coverage: title phrases 20%, required skills 65% (earlier = heavier), nice-to-have 15%.
    Empty groups are dropped and the rest re-normalised. Empty `keywords` -> 0."""
    names = {s.name for s in sk.load_skills()}
    nice = getattr(keywords, "nice", frozenset())
    groups = {"title": [], "required": [], "nice": []}
    for k in keywords:
        groups["title" if k not in names else "nice" if k in nice else "required"].append(k)
    got = tot = 0.0
    for g, items in groups.items():
        if not items:
            continue
        ws = [1 / (1 + 0.1 * i) if g == "required" else 1.0 for i in range(len(items))]
        frac = sum(w for w, k in zip(ws, items) if _present(cv_text, k)) / sum(ws)
        got += _W[g] * frac
        tot += _W[g]
    return round(100 * got / tot) if tot else 0


def honest_additions(cv_text: str, keywords: list[str]) -> list[str]:
    """Uncovered skill keywords the candidate genuinely has (safe to add to the CV)."""
    have = sk.candidate_skills()
    return [k for k in coverage(cv_text, keywords)[1] if k in have]


def truly_missing(cv_text: str, keywords: list[str]) -> list[str]:
    """Uncovered skill keywords the candidate does not have (non-skill title phrases excluded)."""
    names, have = {s.name for s in sk.load_skills()}, sk.candidate_skills()
    return [k for k in coverage(cv_text, keywords)[1] if k in names and k not in have]
