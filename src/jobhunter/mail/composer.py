"""Build EmailMessage objects (subject, HTML + text, attachments, threading)."""
from __future__ import annotations

import mimetypes
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path

from jobhunter.models import Job, TailoredCV
from . import templates as t

DOCX_MIME = ("application", "vnd.openxmlformats-officedocument.wordprocessingml.document")
PDF_MIME = ("application", "pdf")


def build_subject(job: Job, *, cv_pending: bool, prefix: str = "[JobHunter]") -> str:
    tag = t.TRACK_TAG.get(job.track or "gap", "SE")
    level = job.level or "Unknown"
    extras = [level + (" ⬆️" if job.is_stretch else "")]
    if cv_pending:
        extras.append("⏳")
    city = job.city or job.location or "?"
    return f"{prefix} [{tag}] {job.title} — {job.company} ({city}, {' '.join(extras)})"


def _attach(msg: EmailMessage, path: str | None, mime: tuple[str, str]) -> None:
    if not path or not Path(path).is_file():
        return
    msg.add_attachment(Path(path).read_bytes(), maintype=mime[0], subtype=mime[1],
                       filename=Path(path).name)


def attach_cv(msg: EmailMessage, cv: TailoredCV | None) -> None:
    if cv:
        _attach(msg, cv.docx_path, DOCX_MIME)
        _attach(msg, cv.pdf_path, PDF_MIME)


def _base(subject: str, from_addr: str, to_addr: str) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to_addr
    msg["Message-ID"] = make_msgid(domain="jobhunter.local")
    return msg


def _cv_html(cv: TailoredCV) -> str:
    return (t.section("ATS score", t.score_html(cv.ats_before, cv.ats_after))
            + t.section("Added keywords", t.chips(cv.added_keywords, "#e6f4ea", "#137333"))
            + t.section("Missing — what to learn", t.chips(cv.missing_keywords, "#fce8e6", "#c5221f"))
            + t.section("Apply message (copy)", t.apply_box(cv.apply_message)))


def _cv_text(cv: TailoredCV) -> list[str]:
    return [f"ATS: {cv.ats_before}% {t.bar(cv.ats_before)} -> {cv.ats_after}% {t.bar(cv.ats_after)}",
            "Added keywords: " + (", ".join(cv.added_keywords) or "none"),
            "Missing (learn): " + (", ".join(cv.missing_keywords) or "none"),
            "", "--- Apply message ---", cv.apply_message, "---"]


def compose_job_email(job: Job, cv: TailoredCV | None, company: dict | None, *, cv_pending: bool,
                      from_addr: str, to_addr: str, prefix: str = "[JobHunter]") -> EmailMessage:
    msg = _base(build_subject(job, cv_pending=cv_pending, prefix=prefix), from_addr, to_addr)
    years = f", {job.years_required}+ years" if job.years_required else ""
    level = f"{job.level or 'Unknown'}{' ⬆️ stretch' if job.is_stretch else ''}{years}"
    rows = [("Source", job.source), ("Posted", t.cairo_time(job.posted_at)), ("Level", level)]
    rows += t.company_lines(company, job.company)

    h = [f'<h2 dir="auto" style="margin:0 0 4px">{t.e(job.title)}</h2>',
         f'<div dir="auto" style="color:#555;margin-bottom:12px">{t.e(job.company)} · {t.e(job.location)}</div>',
         t.button(job.url)]
    if job.extra_urls:
        h.append('<div style="margin-top:8px;font-size:13px">also on: ' + " · ".join(
            f'<a href="{t.e(u, quote=True)}">{t.e(u)}</a>' for u in job.extra_urls) + "</div>")
    h.append(t.section("Details", t.rows_html(rows)))
    txt = [job.title, f"{job.company} - {job.location}", "", f"Apply: {job.url}"]
    if job.extra_urls:
        txt.append("also on: " + ", ".join(job.extra_urls))
    txt += [""] + [f"{k}: {v}" for k, v in rows] + [""]

    if cv_pending:
        note = "⏳ CV is being prepared — it will arrive as a reply to this email"
        h.append(f'<div style="background:#fff8e1;padding:10px;border-radius:6px">{note}</div>')
        txt.append(note)
    elif cv is None:
        skills = job.missing_skills
        h.append(t.section("🔸 Skill gap", t.chips(skills, "#fff3e0", "#b45309")))
        txt.append("🔸 Skill gap: " + (", ".join(skills) or "none listed"))
    else:
        h.append(_cv_html(cv))
        txt += _cv_text(cv)
        if cv.changes:
            h.append(t.changes_html(cv.changes))
            txt += ["", "Changes:"] + [f"- {c}" for c in cv.changes]
    msg.set_content("\n".join(txt))
    msg.add_alternative(t.wrap("".join(h)), subtype="html")
    attach_cv(msg, cv)
    return msg


def compose_cv_followup(job: Job, cv: TailoredCV, *, original_message_id: str, original_subject: str,
                        from_addr: str, to_addr: str) -> EmailMessage:
    subj = original_subject if original_subject.lower().startswith("re:") else f"Re: {original_subject}"
    msg = _base(subj, from_addr, to_addr)
    msg["In-Reply-To"] = original_message_id
    msg["References"] = original_message_id
    msg.set_content("\n".join([f"CV ready for: {job.title} - {job.company}", f"Apply: {job.url}", ""] + _cv_text(cv)))
    html = (f'<h3 dir="auto" style="margin:0 0 8px">CV ready: {t.e(job.title)}</h3>' + t.button(job.url) + _cv_html(cv))
    msg.add_alternative(t.wrap(html), subtype="html")
    attach_cv(msg, cv)
    return msg


def compose_report(subject: str, html: str, text: str, *, from_addr: str, to_addr: str) -> EmailMessage:
    msg = _base(subject, from_addr, to_addr)
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    return msg
