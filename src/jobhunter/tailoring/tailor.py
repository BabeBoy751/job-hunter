"""Tailor a base CV .docx to one job: honest keyword additions + validated LLM reorder/rephrase edits."""
from __future__ import annotations

import json
import logging
import re
import tempfile
from pathlib import Path

import docx

from jobhunter.models import Job, TailoredCV

from . import ats_score as ats
from . import pdf as pdfmod
from . import prompts
from . import skills as sk
from .docx_edit import CvPara, editable_listing, move_bullets, parse_cv, pick_skills_line, set_skills, set_text
from .llm import LLM
from .validator import build_context, check_message, check_permutation, check_rephrase

log = logging.getLogger(__name__)
MAX_ADDED = 6
_base_pages: dict[tuple[str, float], int | None] = {}


def _safe(s: str, default: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", s or "").strip("_")[:40] or default


def _protected(paras: list[CvPara]) -> list[str]:
    out = []
    for p in paras:
        if p.kind == "entry" and "\t" in p.text:
            out += [x.strip() for x in re.split(r"\s{2,}|,|\(|\)", p.text.split("\t")[0])]
    skip = {"on-site", "remote", "hybrid", "personal project", "freelance"}
    return [x for x in dict.fromkeys(out) if len(x) > 2 and x.lower() not in skip]


def _add_keywords(doc, paras, base_text, keywords, track, changes) -> list[str]:
    by_name = {s.name: s for s in sk.load_skills()}
    added: list[str] = []
    for kw in ats.honest_additions(base_text, keywords):
        s = by_name.get(kw)
        if len(added) >= MAX_ADDED or s is None or not s.have:
            continue
        if s.working and track != "se":
            changes.append(f"kept original: '{kw}' is working knowledge (only added on the SE CV)")
            continue
        line = pick_skills_line(paras, kw, s.working)
        if line is None:
            continue
        line.items.append(kw)
        set_skills(doc.paragraphs[line.idx], line.label, line.items)
        added.append(kw)
        changes.append(f"Added keyword '{kw}' to skills line '{line.label.strip()}'")
    return added


def _ask_llm(llm: LLM, system: str, user: str) -> dict | None:
    """Two attempts at valid JSON. LLMUnavailable propagates to the caller."""
    for attempt in (1, 2):
        raw = llm.complete(system, user, json_mode=True) or ""
        raw = re.sub(r"^\s*```(?:json)?|```\s*$", "", raw.strip())
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
        except (json.JSONDecodeError, TypeError, ValueError):
            pass
        log.warning("LLM returned invalid JSON (attempt %d)", attempt)
    return None


def _as_list(v) -> list:
    return v if isinstance(v, list) else []


def _apply(doc, paras, data: dict, ctx, changes) -> list[tuple[object, str, str]]:
    """Validate + apply the LLM proposal. Returns [(paragraph, old, new)] for applied rephrases."""
    byid = {p.idx: p for p in paras}
    pobj = list(doc.paragraphs)
    rephrased, seen = [], set()
    for e in _as_list(data.get("rephrase")):
        try:
            idx, text = int(e["id"]), str(e["text"])
        except (KeyError, TypeError, ValueError):
            continue
        p = byid.get(idx)
        if p is None or p.kind not in ("summary", "bullet") or idx in seen:
            changes.append(f"kept original: [{idx}] is not an editable sentence")
            continue
        if reason := check_rephrase(p.text, text, ctx, p.kind):
            changes.append(f"kept original: [{idx}] {reason}")
            continue
        seen.add(idx)
        set_text(pobj[idx], text.strip())
        rephrased.append((pobj[idx], p.text, text.strip()))
        changes.append(f"Rephrased [{idx}]: '{p.text[:60]}...' -> '{text.strip()[:60]}...'")
    for e in _as_list(data.get("skills_order")):
        try:
            idx, items = int(e["id"]), [str(x) for x in e["items"]]
        except (KeyError, TypeError, ValueError):
            continue
        p = byid.get(idx)
        reason = "not a skills line" if p is None or p.kind != "skills" else check_permutation(p.items, items)
        if reason:
            changes.append(f"kept original: skills [{idx}] {reason}")
            continue
        p.items = items
        set_skills(pobj[idx], p.label, items)
        changes.append(f"Reordered skills in '{p.label.strip()}'")
    moves = []
    for e in _as_list(data.get("bullet_order")):
        try:
            group, ids = int(e["group"]), [int(x) for x in e["ids"]]
        except (KeyError, TypeError, ValueError):
            continue
        current = [p.idx for p in paras if p.kind == "bullet" and p.group == group]
        contiguous = current and current == list(range(current[0], current[-1] + 1))
        reason = check_permutation(current, ids) if contiguous else "group has no contiguous bullets"
        if reason:
            changes.append(f"kept original: bullets of group {group} {reason}")
            continue
        moves.append(ids)
        changes.append(f"Reordered bullets under '{byid[group].text.split(chr(9))[0].strip()}'")
    for ids in moves:
        move_bullets(doc, ids)
    return rephrased


def _pages_of(docx_path: Path) -> int | None:
    pdf = pdfmod.to_pdf(docx_path)
    return pdfmod.page_count(pdf) if pdf else None


def _base_page_count(base: Path) -> int | None:
    key = (str(base.resolve()), base.stat().st_mtime)
    if key not in _base_pages:
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "base.docx"
            copy.write_bytes(base.read_bytes())
            _base_pages[key] = _pages_of(copy)
    return _base_pages[key]


def _save_with_pdf(doc, out: Path, base: Path, rephrased, changes) -> Path | None:
    doc.save(out)
    pdf = pdfmod.to_pdf(out)
    if pdf is None:
        changes.append("note: PDF conversion unavailable; DOCX only")
        return None
    if _base_page_count(base) != 1 or pdfmod.page_count(pdf) <= 1:
        return pdf
    longer = [(p, old, new) for p, old, new in rephrased if len(new) > len(old)]
    for p, old, _ in longer:
        set_text(p, old)
    changes.append(f"note: CV exceeded 1 page; reverted {len(longer)} longer rephrase(s)")
    doc.save(out)
    pdf = pdfmod.to_pdf(out)
    if pdf and pdfmod.page_count(pdf) <= 1:
        return pdf
    if pdf:
        pdf.unlink(missing_ok=True)
    changes.append("note: CV still longer than 1 page; PDF not attached, DOCX only")
    return None


def tailor_cv(job: Job, base_docx: Path, out_dir: Path, llm: LLM) -> TailoredCV:
    base_docx, out_dir = Path(base_docx), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    track = job.track if job.track in ("flutter", "se") else ("flutter" if "flutter" in base_docx.stem else "se")
    base_text = ats.docx_text(base_docx)
    keywords = ats.jd_keywords(job.title, job.description)
    ats_before = ats.score(base_text, keywords)

    doc = docx.Document(str(base_docx))
    paras = parse_cv(doc)
    header = [p.text.strip() for p in paras if p.section == "header" and p.text.strip()]
    name, headline = (header + ["", ""])[0], (header + ["", ""])[1]
    ctx = build_context(base_text, track, _protected(paras))
    changes: list[str] = []
    added = _add_keywords(doc, paras, base_text, keywords, track, changes)

    covered, _ = ats.coverage(base_text, keywords)
    user = prompts.build_user(job, list(keywords), covered, sorted(ctx.have),
                              ats.truly_missing(base_text, keywords), editable_listing(paras),
                              "\n".join(p.text for p in paras if p.section != "header"))  # no contact data
    data = _ask_llm(llm, prompts.SYSTEM, user)
    message, rephrased = prompts.fallback_message(job, headline), []
    if data is None:
        changes.append("kept original: LLM returned invalid JSON twice; deterministic edits only")
    else:
        rephrased = _apply(doc, paras, data, ctx, changes)
        msg = str(data.get("apply_message") or "").strip()
        if reason := check_message(msg, base_text, ctx, ignore=(job.company, job.title)):
            changes.append(f"kept original: apply message replaced by template ({reason})")
        else:
            message = msg

    out = out_dir / f"{_safe(name, 'Candidate')}_CV_{_safe(job.company, 'Company')}_{_safe(job.title, 'Role')}.docx"
    pdf = _save_with_pdf(doc, out, base_docx, rephrased, changes)
    new_text = ats.docx_text(out)
    return TailoredCV(
        track=track, docx_path=str(out), pdf_path=str(pdf) if pdf else None,
        ats_before=ats_before, ats_after=ats.score(new_text, keywords),
        added_keywords=added, missing_keywords=ats.truly_missing(new_text, keywords),
        apply_message=message, changes=changes,
    )
