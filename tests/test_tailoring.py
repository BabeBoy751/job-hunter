import json

import docx
import pytest

from jobhunter.models import Job, LLMUnavailable
from jobhunter.tailoring import pdf as pdfmod
from jobhunter.tailoring import tailor as tailormod
from jobhunter.tailoring.docx_edit import parse_cv, set_skills
from jobhunter.tailoring.validator import build_context, check_permutation, check_rephrase

SUMMARY = "Flutter Developer with nearly 3 years shipping mobile apps for Android and iOS (4 apps, 2K+ downloads)."
BULLETS = [
    "Built Zapp from scratch with BLoC and REST APIs integration for 2K+ users.",
    "Take part in code reviews with senior engineers to raise code quality.",
    "Deliver releases on schedule in Agile sprints.",
]


def make_cv(path, working_line=False):
    d = docx.Document()

    def para(*runs, style=None):
        p = d.add_paragraph(style=style)
        for text, bold in runs:
            p.add_run(text).bold = bold
        return p

    para(("Test Person", True))
    para(("Flutter Developer", True))
    para(("Sometown  |  000  |  someone@example.invalid", False))
    para(("SUMMARY", True))
    para((SUMMARY, False))
    para(("WORK EXPERIENCE", True))
    para(("Acme Labs, On-site", True), ("\t", False), ("01/2023 - Present", True))
    para(("Software Engineer (Flutter)", False))
    for b in BULLETS:
        para((b, False), style="List Bullet")
    para(("SKILLS", True))
    para(("Languages: ", True), ("Dart, Kotlin", False))
    para(("Mobile: ", True), ("Flutter, BLoC, Responsive UI", False))
    para(("Backend & Data: ", True), ("RESTful APIs, Hive", False))
    if working_line:
        para(("Backend & AI (Working Knowledge): ", True), ("RAG", False))
    para(("Tools & Fundamentals: ", True), ("Git, Agile / Scrum", False))
    para(("PROJECTS", True))
    para(("Zapp  (Personal Project)", True), ("\t", False), ("Google Play", False))
    para(("Delivery app built and shipped solo, ported from Java.", False), style="List Bullet")
    para(("EDUCATION", True))
    para(("Bachelor of Computer Science\t2016 - 2020", True))
    d.save(path)
    return path


class FakeLLM:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), 0

    def complete(self, system, user, json_mode=False):
        self.calls += 1
        r = self.responses[min(self.calls - 1, len(self.responses) - 1)]
        if isinstance(r, Exception):
            raise r
        return r if isinstance(r, str) else json.dumps(r)


EMPTY = {"skills_order": [], "bullet_order": [], "rephrase": [], "apply_message": ""}
JD = "We need a Flutter developer.\nRequirements:\n- Flutter, Dart, BLoC\n- Firebase\n- C# / .NET\n- GraphQL"


@pytest.fixture(autouse=True)
def no_pdf(monkeypatch):
    monkeypatch.setattr(pdfmod, "to_pdf", lambda p: None)


def job(track="flutter"):
    return Job("test", "1", "https://x.invalid/1", "Flutter Developer", "Nile Apps", "Cairo",
               description=JD, track=track)


def cv_text(path):
    return "\n".join(p.text for p in docx.Document(str(path)).paragraphs)


@pytest.fixture
def ctx(tmp_path):
    return build_context(cv_text(make_cv(tmp_path / "b.docx")), "flutter", ["Zapp", "Acme Labs"])


# ---------------- validator ----------------
def test_rejects_number_and_qualifier_changes(ctx):
    assert check_rephrase(SUMMARY, SUMMARY.replace("nearly 3 years", "3+ years"), ctx, "summary")
    assert check_rephrase(BULLETS[0], BULLETS[0].replace("2K+", "3K+"), ctx)


def test_rejects_unknown_words_inflation_and_skills(ctx):
    assert "new word" in check_rephrase(BULLETS[2], "Revolutionized releases in Agile sprints.", ctx)
    assert "inflating" in check_rephrase(BULLETS[1], "Led code reviews with senior engineers.", ctx)
    # 'java' is a CV word (from the project bullet) but the candidate does not have the Java skill
    assert "Java" in check_rephrase(BULLETS[2], "Deliver Java releases on schedule in Agile sprints.", ctx)
    # working-knowledge skill never on the flutter track
    assert check_rephrase(BULLETS[2], "Deliver C# releases on schedule in Agile sprints.", ctx)
    # protected project name must survive
    assert "Zapp" in check_rephrase(BULLETS[0], "Built from scratch with BLoC and REST APIs integration for 2K+ users.", ctx)


def test_accepts_allowed_rephrase_and_reorder(ctx):
    new = "Built Zapp from scratch for 2K+ users with BLoC, Firebase and REST APIs integration."
    assert check_rephrase(BULLETS[0], new, ctx) is None
    assert check_permutation(["Dart", "Kotlin"], ["Kotlin", "Dart"]) is None
    assert check_permutation(["Dart", "Kotlin"], ["Kotlin", "Swift"])


# ---------------- docx editing ----------------
def test_skills_label_formatting_preserved(tmp_path):
    d = docx.Document(str(make_cv(tmp_path / "b.docx")))
    line = next(p for p in parse_cv(d) if p.kind == "skills" and p.label.startswith("Languages"))
    para = d.paragraphs[line.idx]
    set_skills(para, line.label, ["Kotlin", "Dart", "Swift"])
    assert para.text == "Languages: Kotlin, Dart, Swift"
    assert para.runs[0].bold and para.runs[0].text == "Languages: "
    assert not para.runs[1].bold


def test_parse_groups_bullets(tmp_path):
    paras = parse_cv(docx.Document(str(make_cv(tmp_path / "b.docx"))))
    bullets = [p for p in paras if p.kind == "bullet"]
    assert len({p.group for p in bullets}) == 2 and len(bullets) == 4
    assert [p.kind for p in paras if p.section == "summary"] == ["heading", "summary"]


# ---------------- tailor_cv ----------------
def test_honest_keyword_added_working_skipped_on_flutter(tmp_path):
    res = tailormod.tailor_cv(job(), make_cv(tmp_path / "b.docx"), tmp_path / "out", FakeLLM(EMPTY))
    assert "Firebase" in res.added_keywords
    assert "C#" not in res.added_keywords and ".NET" not in res.added_keywords
    assert "GraphQL" in res.missing_keywords
    d = docx.Document(res.docx_path)
    line = next(p for p in d.paragraphs if p.text.startswith("Backend & Data"))
    assert "Firebase" in line.text and line.runs[0].bold
    assert res.ats_after >= res.ats_before
    assert "Nile_Apps" in res.docx_path and res.pdf_path is None


def test_working_skill_added_on_se_track(tmp_path):
    base = make_cv(tmp_path / "b.docx", working_line=True)
    res = tailormod.tailor_cv(job("se"), base, tmp_path / "out", FakeLLM(EMPTY))
    assert "C#" in res.added_keywords
    line = next(p for p in docx.Document(res.docx_path).paragraphs if "Working Knowledge" in p.text)
    assert "C#" in line.text


def test_llm_edits_validated_and_applied(tmp_path):
    base = make_cv(tmp_path / "b.docx")
    ids = {p.text: p.idx for p in parse_cv(docx.Document(str(base)))}
    b0, b1, b2 = (ids[b] for b in BULLETS)
    good = "Built Zapp from scratch for 2K+ users with BLoC and REST APIs integration."
    proposal = {
        "rephrase": [{"id": b0, "text": good}, {"id": b1, "text": "Led code reviews."},
                     {"id": ids[SUMMARY], "text": SUMMARY.replace("nearly 3", "3+")}],
        "bullet_order": [{"group": b0 - 2, "ids": [b2, b0, b1]}],
        "skills_order": [{"id": ids["Languages: Dart, Kotlin"], "items": ["Kotlin", "Dart"]}],
        "apply_message": "I'm applying for the Flutter Developer role at Nile Apps. I build apps with Flutter and BLoC.",
    }
    res = tailormod.tailor_cv(job(), base, tmp_path / "out", FakeLLM(proposal))
    texts = [p.text for p in docx.Document(res.docx_path).paragraphs]
    assert good in texts and BULLETS[1] in texts and SUMMARY in texts
    assert texts.index(BULLETS[2]) < texts.index(good) < texts.index(BULLETS[1])
    assert "Languages: Kotlin, Dart" in texts
    assert sum(c.startswith("kept original") for c in res.changes) >= 2
    assert res.apply_message.startswith("I'm applying")


def test_invalid_json_falls_back_to_deterministic(tmp_path):
    llm = FakeLLM("not json", "{still not")
    res = tailormod.tailor_cv(job(), make_cv(tmp_path / "b.docx"), tmp_path / "out", llm)
    assert llm.calls == 2
    assert "Nile Apps" in res.apply_message and "Firebase" in res.added_keywords
    assert any("invalid JSON" in c for c in res.changes)


def test_bad_apply_message_replaced(tmp_path):
    msg = dict(EMPTY, apply_message="I have 10 years of GraphQL; expected salary 50k EGP.")
    res = tailormod.tailor_cv(job(), make_cv(tmp_path / "b.docx"), tmp_path / "out", FakeLLM(msg))
    assert "salary" not in res.apply_message and "Nile Apps" in res.apply_message


def test_llm_unavailable_propagates(tmp_path):
    with pytest.raises(LLMUnavailable):
        tailormod.tailor_cv(job(), make_cv(tmp_path / "b.docx"), tmp_path / "out",
                            FakeLLM(LLMUnavailable("all down")))
