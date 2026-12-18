import email
from email import policy
from pathlib import Path

import pytest

from jobhunter.mail import composer, sender
from jobhunter.models import Job, TailoredCV


def mkjob(**kw):
    d = dict(source="linkedin", source_id="1", url="https://ex.com/j/1", title="Flutter Developer",
             company="Acme", location="Cairo, Egypt", city="Cairo", level="Mid", track="flutter")
    d.update(kw)
    return Job(**d)


@pytest.fixture
def cv(tmp_path):
    d, p = tmp_path / "cv.docx", tmp_path / "cv.pdf"
    d.write_bytes(b"docx"); p.write_bytes(b"%PDF")
    return TailoredCV("flutter", str(d), str(p), 40, 85, ["bloc"], ["kotlin"], "Hi, I am keen.", ["Reordered skills"])


def mk(job, cv=None, pending=False, company=None):
    return composer.compose_job_email(job, cv, company, cv_pending=pending, from_addr="a@x.com", to_addr="b@x.com")


def test_subjects(cv):
    assert mk(mkjob(), cv)["Subject"] == "[JobHunter] [Flutter] Flutter Developer — Acme (Cairo, Mid)"
    assert "[SE]" in mk(mkjob(track="se"), cv)["Subject"]
    assert "[🔸 Gap]" in mk(mkjob(track="gap"))["Subject"]
    assert mk(mkjob(), None, pending=True)["Subject"].endswith("(Cairo, Mid ⏳)")
    assert mk(mkjob(level="Senior"), cv)["Subject"].endswith("(Cairo, Senior ⬆️)")


def test_html_escapes():
    m = mk(mkjob(title="<script>alert(1)</script>", missing_skills=["<b>x</b>"], track="gap"))
    html = m.get_body(("html",)).get_content()
    assert "<script>" not in html and "&lt;script&gt;" in html and "<b>x</b>" not in html


def test_attachments_and_content(cv):
    m = mk(mkjob(extra_urls=["https://o.com/1"]), cv, company={"industry": "Fintech"})
    types = {a.get_filename(): a.get_content_type() for a in m.iter_attachments()}
    assert types["cv.docx"].endswith("wordprocessingml.document") and types["cv.pdf"] == "application/pdf"
    text = m.get_body(("plain",)).get_content()
    assert "also on: https://o.com/1" in text and "Fintech" in text and "40% " in text and "Hi, I am keen." in text
    assert m["Message-ID"].endswith("@jobhunter.local>")
    assert "unknown company" in mk(mkjob(), cv)["Subject"] or "unknown company" in mk(mkjob(), cv).get_body(("plain",)).get_content()


def test_pending_and_gap_no_attachments():
    assert "arrive as a reply" in mk(mkjob(), None, pending=True).get_body(("plain",)).get_content()
    g = mk(mkjob(track="gap", missing_skills=["Kotlin"]))
    assert "Skill gap: Kotlin" in g.get_body(("plain",)).get_content() and not list(g.iter_attachments())


def test_followup_threading(cv):
    m = composer.compose_cv_followup(mkjob(), cv, original_message_id="<o@jobhunter.local>",
                                     original_subject="[JobHunter] X", from_addr="a@x.com", to_addr="b@x.com")
    assert m["Subject"] == "Re: [JobHunter] X"
    assert m["In-Reply-To"] == m["References"] == "<o@jobhunter.local>"
    assert len(list(m.iter_attachments())) == 2


def test_dry_run_and_arabic(tmp_path, monkeypatch, cv):
    monkeypatch.setenv("JH_DRY_RUN", "1")
    monkeypatch.setattr(sender, "OUT_DIR", tmp_path / "mail")
    m = mk(mkjob(title="مطور فلاتر", company="شركة"), cv)
    mid = sender.send(m)
    files = list((tmp_path / "mail").glob("*.eml"))
    assert len(files) == 1 and mid == m["Message-ID"]
    back = email.message_from_bytes(files[0].read_bytes(), policy=policy.default)
    assert "مطور فلاتر" in back["Subject"]
    assert "مطور فلاتر" in back.get_body(("html",)).get_content()


def test_addresses(monkeypatch):
    monkeypatch.setenv("GMAIL_USER", "bot@x.com"); monkeypatch.delenv("MAIL_TO", raising=False)
    assert sender.addresses() == ("bot@x.com", "bot@x.com")


def test_write_samples(cv):
    out = Path("out/mail")
    sender.write_eml(mk(mkjob(title="مطور فلاتر"), cv, company={"industry": "Fintech", "size": "50-200", "website": "acme.com", "city": "Cairo"}), out)
    sender.write_eml(mk(mkjob(track="gap", level="Lead", missing_skills=["Kotlin", "Swift"])), out)
    sender.write_eml(mk(mkjob(title="Backend Engineer", track="se"), None, pending=True), out)
