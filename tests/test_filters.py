import pytest

from jobhunter.filters import classify
from jobhunter.filters.level import detect_level
from jobhunter.filters.location import resolve_city
from jobhunter.filters.role_match import detect_track, gap_skills, is_relevant
from jobhunter.models import Job


def J(title="Software Engineer", loc="Cairo, Egypt", desc="", remote=None):
    return Job("t", "1", "http://x", title, "Co", loc, desc, remote=remote)


@pytest.mark.parametrize("loc,desc,remote,exp", [
    ("New Cairo, Cairo, Egypt", "", None, "Cairo"),
    ("Nasr City", "", None, "Cairo"),
    ("القاهرة، مصر", "", None, "Cairo"),
    ("التجمع الخامس", "", None, "Cairo"),
    ("Fifth Settlement", "", None, "Cairo"),
    ("6th of October City, Giza", "", None, "Giza"),
    ("Sheikh Zayed", "", None, "Giza"),
    ("Smart Village", "", None, "Giza"),
    ("الجيزة", "", None, "Giza"),
    ("Smouha, Alexandria", "", None, "Alexandria"),
    ("Alex, Egypt", "", None, "Alexandria"),
    ("الإسكندرية", "", None, "Alexandria"),
    ("Borg El Arab", "", None, "Alexandria"),
    ("Egypt", "", False, "Cairo"),
    ("Mansoura, Egypt", "", None, None),
    ("Dubai, UAE", "", None, None),
    ("Riyadh, Saudi Arabia", "", None, None),
    ("Egypt", "Fully remote role", True, "Remote-Egypt"),
    ("Remote", "Open to candidates in Egypt and MENA", None, "Remote-Egypt"),
    ("Remote", "Work from anywhere", None, "Remote-Egypt"),
    ("Remote - US only", "", None, None),
    ("Remote", "Must be located in Germany. Remote.", None, None),
    ("Remote", "Remote, no specifics", None, None),
    ("Remote (Egypt)", "US only", None, None),
])
def test_city(loc, desc, remote, exp):
    assert resolve_city(J(loc=loc, desc=desc, remote=remote), {}) == exp


@pytest.mark.parametrize("title,desc,exp", [
    ("Software Engineering Intern", "", ("Intern", None)),
    ("Junior Flutter Developer", "", ("Junior", None)),
    ("Senior Software Engineer", "", ("Senior", None)),
    ("Tech Lead - Mobile", "", ("Lead", None)),
    ("Engineering Manager", "", ("Manager", None)),
    ("Mid-level Flutter Developer", "", ("Mid", None)),
    ("Flutter Developer", "3+ years of experience in Flutter", ("Mid", 3)),
    ("Flutter Developer", "Minimum 6 years of experience", ("Senior", 6)),
    ("Flutter Developer", "2-4 years experience", ("Mid", 2)),
    ("Flutter Developer", "0-1 years of experience", ("Junior", 0)),
    ("Mobile Developer", "at least 10 years of experience", ("Lead", 10)),
    ("Mobile Developer", "Seniority level: Entry level", ("Junior", None)),
    ("Mobile Developer", "", ("Unknown", None)),
    ("Senior Dev", "1 year of experience", ("Senior", 1)),
])
def test_level(title, desc, exp):
    assert detect_level(title, desc) == exp


@pytest.mark.parametrize("title,desc,exp", [
    ("Flutter Developer", "", "flutter"),
    ("Mobile Application Developer", "Flutter or React Native", "flutter"),
    ("Mobile Developer", "Build cross-platform apps", "flutter"),
    ("Android Developer (Kotlin, Jetpack Compose)", "", "gap"),
    ("Software Engineer", "Dart, Firebase, REST APIs", "se"),
    ("Software Engineer", "", "se"),
    ("Senior Java Backend Engineer", "Spring Boot, Microservices", "gap"),
    ("React Frontend Developer", "React, TypeScript", "gap"),
    ("DevOps Engineer", "Kubernetes, Docker", "gap"),
    ("Software Engineer", "Java, Spring, Kafka, AWS, Kubernetes" + " x" * 200, "gap"),
])
def test_track(title, desc, exp):
    assert detect_track(J(title=title, desc=desc)) == exp


@pytest.mark.parametrize("title,exp", [
    ("Sales Engineer", False), ("HR Specialist", False), ("Customer Service Agent", False),
    ("Digital Marketing Manager", False), ("Accountant", False), ("Flutter Developer", True),
])
def test_relevance(title, exp):
    assert is_relevant(J(title=title)) is exp


def test_gap_skills_top8():
    j = J(title="Backend", desc="Java Spring Kafka Redis MongoDB GraphQL Docker AWS Kubernetes Terraform")
    gs = gap_skills(j)
    assert "Java" in gs and len(gs) <= 8


def test_classify():
    j = classify(J(title="Junior Flutter Developer", desc="2 years of experience. Flutter, Riverpod"), {"filters": {"cities": ["Cairo"]}})
    assert (j.city, j.level, j.years_required, j.track) == ("Cairo", "Junior", 2, "flutter")
    assert "Riverpod" in j.missing_skills
    assert classify(J(loc="Alexandria"), {"filters": {"cities": ["Cairo"]}}) is None
    assert classify(J(title="Sales Engineer"), {}) is None
    assert classify(J(loc="Dubai"), {}) is None


import pytest as _pytest
from jobhunter.models import Job as _Job
from jobhunter.filters.role_match import detect_track as _detect_track


@_pytest.mark.parametrize("title,expected", [
    ("Senior Odoo Developer", "gap"),
    ("MS DYNAMICS 365 CRM - Senior Technical Consultant", "gap"),
    ("Support Operations Engineer, EGYPT", "gap"),
    ("SAP ABAP Developer", "gap"),
    ("Full Stack Developer", "se"),
    ("Software Engineer", "se"),
    ("2027 Software Dev Engineer Intern - Cairo, Egypt", "se"),
    ("Flutter Developer", "flutter"),
    ("Mobile Developer", "flutter"),
])
def test_title_only_track(title, expected):
    job = _Job(source="linkedin", source_id="1", url="", title=title, company="X", location="Cairo")
    assert _detect_track(job) == expected
