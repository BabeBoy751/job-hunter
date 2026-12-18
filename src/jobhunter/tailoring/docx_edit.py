"""Run-aware, structure-aware editing of a CV .docx (python-docx).

Paragraph ids are indexes into `doc.paragraphs` of the *base* document. Only summary sentences,
experience/project bullets and skills lines are editable; everything else is never touched.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from . import skills as sk

SECTIONS = {
    "SUMMARY": "summary", "PROFILE": "summary", "PROFESSIONAL SUMMARY": "summary",
    "WORK EXPERIENCE": "experience", "EXPERIENCE": "experience", "PROFESSIONAL EXPERIENCE": "experience",
    "SKILLS": "skills", "TECHNICAL SKILLS": "skills", "PROJECTS": "projects", "EDUCATION": "education",
    "LANGUAGES": "other", "CERTIFICATIONS": "other", "COURSES": "other", "AWARDS": "other",
}


@dataclass
class CvPara:
    idx: int
    section: str          # header | summary | experience | skills | projects | education | other
    kind: str             # heading | summary | bullet | skills | entry | text
    text: str
    group: int | None = None    # bullets: idx of the entry line they belong to
    label: str = ""             # skills: "Languages: " (kept verbatim, with its formatting)
    items: list[str] = field(default_factory=list)  # skills: top-level comma-separated items


def is_bullet(p) -> bool:
    if "list" in (p.style.name or "").lower():
        return True
    ppr = p._p.pPr
    return ppr is not None and ppr.numPr is not None


def split_items(value: str) -> list[str]:
    """Split on commas that are not inside parentheses: 'Firebase (Auth, FCM), Hive' -> 2 items."""
    out, depth, cur = [], 0, ""
    for ch in value:
        depth += (ch == "(") - (ch == ")")
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def parse_cv(doc) -> list[CvPara]:
    section, group, out = "header", None, []
    for i, p in enumerate(doc.paragraphs):
        text = p.text
        key = re.sub(r"\s+", " ", text.strip().rstrip(":")).upper()
        if key in SECTIONS:
            section, group = SECTIONS[key], None
            out.append(CvPara(i, section, "heading", text))
            continue
        if not text.strip():
            out.append(CvPara(i, section, "text", text))
            continue
        if section == "summary":
            out.append(CvPara(i, section, "summary", text))
        elif section in ("experience", "projects") and is_bullet(p) and group is not None:
            out.append(CvPara(i, section, "bullet", text, group=group))
        elif section in ("experience", "projects"):
            if not is_bullet(p) and (group is None or "\t" in text or not out or out[-1].kind != "entry"):
                group = i
            out.append(CvPara(i, section, "entry", text))
        elif section == "skills" and ":" in text:
            label, _, value = text.partition(":")
            spaces = len(value) - len(value.lstrip())
            out.append(CvPara(i, section, "skills", text, label=label + ":" + value[:spaces],
                              items=split_items(value)))
        else:
            out.append(CvPara(i, section, "text", text))
    return out


def editable_listing(paras: list[CvPara]) -> str:
    """Compact numbered list of editable paragraphs for the LLM."""
    lines = []
    for p in paras:
        if p.kind == "summary":
            lines.append(f"[{p.idx}] SUMMARY: {p.text}")
        elif p.kind == "entry" and any(q.group == p.idx for q in paras):
            lines.append(f"-- group {p.idx} ({p.section}): {p.text.split(chr(9))[0].strip()}")
        elif p.kind == "bullet":
            lines.append(f"[{p.idx}] BULLET group={p.group}: {p.text}")
        elif p.kind == "skills":
            lines.append(f"[{p.idx}] SKILLS {p.label.strip()} {' | '.join(p.items)}")
    return "\n".join(lines)


def _drop_run(r) -> None:
    r._r.getparent().remove(r._r)


def set_text(p, text: str) -> None:
    """Replace the paragraph text; the first run's formatting is kept for the whole new text."""
    runs = p.runs
    if not runs:
        p.add_run(text)
        return
    runs[0].text = text
    for r in runs[1:]:
        _drop_run(r)


def set_skills(p, label: str, items: list[str]) -> None:
    """Rewrite a skills line, keeping the label runs (e.g. bold 'Languages:') untouched."""
    value, pos, placed = ", ".join(items), 0, False
    for r in list(p.runs):
        start, pos = pos, pos + len(r.text)
        if pos <= len(label):
            continue                       # run is entirely inside the label
        if placed:
            _drop_run(r)
        elif start >= len(label):
            r.text, placed = value, True   # first value run keeps its own formatting
        else:
            r.text, placed = r.text[: len(label) - start] + value, True
    if not placed:
        p.add_run(value)


def move_bullets(doc, order: list[int]) -> None:
    """Reorder contiguous bullet paragraphs (base indexes) into `order`; formatting moves with them."""
    paras = doc.paragraphs
    els = [paras[i]._p for i in order]
    anchor = paras[min(order)]._p.getprevious()
    for el in els:
        anchor.addnext(el)
        anchor = el


@lru_cache(maxsize=1)
def skill_categories() -> dict[str, str]:
    """canonical skill -> category, from the '# --- name ---' comments in config/skills.yaml."""
    cat, out = "", {}
    for line in sk.DEFAULT_PATH.read_text(encoding="utf-8").splitlines():
        if m := re.match(r"\s*#\s*---\s*(.+?)\s*---", line):
            cat = m.group(1).lower()
        elif m := re.match(r"\s{2}([^\s#][^:]*):\s*\{", line):
            out[m.group(1).strip().strip('"')] = cat
    return out


LABEL_HINTS = {
    "languages": ["language"], "mobile": ["mobile"], "architecture": ["architecture", "engineering"],
    "backend & data": ["backend", "data", "api", "cloud"], "web": ["web", "frontend"],
    "devops & tools": ["tools", "devops"], "testing & process": ["practices", "tools", "fundamentals"],
}


def pick_skills_line(paras: list[CvPara], skill: str, working: bool) -> CvPara | None:
    lines = [p for p in paras if p.kind == "skills"]
    if working:
        return next((p for p in lines if "working" in p.label.lower()), None)
    lines = [p for p in lines if "working" not in p.label.lower()]
    for hint in LABEL_HINTS.get(skill_categories().get(skill, ""), []):
        for p in lines:
            if hint in p.label.lower():
                return p
    return next((p for p in reversed(lines) if "tool" in p.label.lower()), lines[-1] if lines else None)
