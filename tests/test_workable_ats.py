import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
import respx

from jobhunter.models import SourceBlocked
from jobhunter.sources import ats_apis
from jobhunter.sources.ats_apis import ATSSource
from jobhunter.sources.workable_search import WorkableSearchSource

FX = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def fx(name):
    return json.loads((FX / name).read_text(encoding="utf8"))


def co(name, ats, slug="acme", **kw):
    return {"name": name, "ats": ats, "ats_slug": slug, "careers_url": "https://x.example/careers", **kw}


# ---------------- workable search ----------------
SETTINGS = {"max_age_hours": 24, "search": {"keywords": ["flutter", "software engineer"],
                                            "linkedin": {"location": "Egypt"}}}


@respx.mock
def test_workable_search_24h_filter_and_dedup():
    data = fx("workable_search.json")
    data["jobs"][0]["created"] = "2026-12-18T09:00:00.000Z"  # fresh
    data["jobs"][1]["created"] = "2026-12-10T09:00:00.000Z"  # stale
    route = respx.get("https://jobs.workable.com/api/v1/jobs").respond(json=data)
    jobs = WorkableSearchSource(SETTINGS, now=NOW).fetch(httpx.Client())
    assert route.call_count == 2
    assert len(jobs) == 1  # same id from both queries is deduped
    j = jobs[0]
    assert j.source == "workable" and j.source_id == data["jobs"][0]["id"]
    assert j.company and "Egypt" in j.location and j.description
    assert "<" not in j.description
    assert route.calls[0].request.url.params["location"] == "Egypt"


@respx.mock
def test_workable_search_blocked():
    respx.get("https://jobs.workable.com/api/v1/jobs").respond(429)
    with pytest.raises(SourceBlocked):
        WorkableSearchSource(SETTINGS, now=NOW).fetch(httpx.Client())


# ---------------- parsers ----------------
def test_parse_lever():
    jobs = ats_apis.parse_lever(fx("ats_lever.json"), "Acme")
    assert jobs[0].source == "ats:lever" and jobs[0].title == "Flutter Developer"
    assert jobs[0].location == "Cairo, Egypt" and jobs[0].posted_at.year == 2026


def test_parse_greenhouse_unescapes_html():
    j = ats_apis.parse_greenhouse(fx("ats_greenhouse.json"), "Acme")[0]
    assert j.description == "Write Python" and j.location == "Alexandria, Egypt"


def test_parse_workable():
    j = ats_apis.parse_workable(fx("ats_workable.json"), "Acme")[0]
    assert j.source_id == "ABC123" and j.location == "Giza, Egypt" and j.description == "Flutter role"


def test_parse_recruitee():
    j = ats_apis.parse_recruitee(fx("ats_recruitee.json"), "Acme")[0]
    assert "Python" in j.description and j.posted_at.hour == 8


def test_parse_bamboohr_no_date():
    j = ats_apis.parse_bamboohr(fx("ats_bamboohr.json"), "Acme")[0]
    assert j.posted_at is None and j.location == "Cairo"


def test_parse_breezy():
    j = ats_apis.parse_breezy(fx("ats_breezy.json"), "Acme")[0]
    assert j.location == "Cairo, EG" and j.description == "Kotlin"


def test_parse_ashby():
    jobs = [j for j in ats_apis.parse_ashby(fx("ats_ashby.json"), "Acme") if j]
    assert len(jobs) == 1  # unlisted job skipped
    j = jobs[0]
    assert j.source == "ats:ashby" and j.title == "Flutter Engineer" and j.description == "Build apps"
    assert j.location == "Cairo Office; Remote" and j.remote is True and j.posted_at.day == 18
    assert j.url == "https://jobs.ashbyhq.com/acme/a1"


def test_parse_smartrecruiters():
    j = ats_apis.parse_smartrecruiters(fx("ats_smartrecruiters.json"), "Acme")[0]
    assert j.source == "ats:smartrecruiters" and j.source_id == "7439"
    assert j.location == "Maadi, Cairo, Egypt" and j.posted_at.hour == 9
    assert j.url == "https://jobs.smartrecruiters.com/Acme/7439"


@respx.mock
def test_ats_source_ashby_and_smartrecruiters():
    respx.get("https://api.ashbyhq.com/posting-api/job-board/acme").respond(json=fx("ats_ashby.json"))
    respx.get("https://api.smartrecruiters.com/v1/companies/Acme/postings").respond(
        json=fx("ats_smartrecruiters.json"))
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    jobs = ATSSource([co("A", "ashby", "acme"), co("S", "smartrecruiters", "Acme")],
                     now=now, sleep=lambda s: None).fetch(httpx.Client())
    assert sorted(j.source for j in jobs) == ["ats:ashby", "ats:smartrecruiters"]


# ---------------- ATSSource ----------------
@respx.mock
def test_ats_24h_filter_keeps_undated():
    respx.get("https://api.lever.co/v0/postings/lv").respond(json=fx("ats_lever.json"))
    respx.get("https://acme.bamboohr.com/careers/list").respond(json=fx("ats_bamboohr.json"))
    now = datetime.fromtimestamp(1797500000 + 3600, timezone.utc)
    src = ATSSource([co("L", "lever", "lv"), co("B", "bamboohr")], now=now, sleep=lambda s: None)
    titles = {j.title for j in src.fetch(httpx.Client())}
    assert titles == {"Flutter Developer", "QA Engineer"}  # old lever job dropped


@respx.mock
def test_ats_failure_isolation_and_delay():
    respx.get("https://api.lever.co/v0/postings/bad").respond(500)
    respx.get("https://api.lever.co/v0/postings/blocked").respond(429)
    respx.get("https://api.lever.co/v0/postings/garbage").respond(text="not json")
    respx.get("https://breezy-ok.breezy.hr/json").respond(json=fx("ats_breezy.json"))
    sleeps = []
    cos = [co("Bad", "lever", "bad"), co("Blk", "lever", "blocked"), co("Gar", "lever", "garbage"),
           co("Zoho", "zoho"), co("Ok", "breezy", "breezy-ok")]
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    jobs = ATSSource(cos, now=now, sleep=sleeps.append).fetch(httpx.Client())
    assert [j.company for j in jobs] == ["Ok"]
    assert jobs[0].source == "ats:breezy"
    assert sleeps == [0.5, 0.5]  # after lever's 429 the other lever company is skipped this run


@respx.mock
def test_ats_url_falls_back_to_careers_url():
    respx.get("https://acme.bamboohr.com/careers/list").respond(json=fx("ats_bamboohr.json"))
    j = ATSSource([co("B", "bamboohr")], now=NOW, sleep=lambda s: None).fetch(httpx.Client())[0]
    assert j.url == "https://x.example/careers"


def test_parse_workable_v3():
    jobs = ats_apis.parse_workable(fx("ats_workable_v3.json"), "Acme", "acme")
    assert [j.source_id for j in jobs] == ["F00D01", "F00D02"]
    assert jobs[0].url == "https://apply.workable.com/acme/j/F00D01/"
    assert jobs[0].location == "Alexandria, Egypt" and jobs[0].remote is None
    assert jobs[1].remote is True and "Remote" in jobs[1].location


@respx.mock
def test_ats_workable_widget_404_falls_back_to_v3_post():
    respx.get("https://apply.workable.com/api/v1/widget/accounts/acme").respond(404)
    route = respx.post("https://apply.workable.com/api/v3/accounts/acme/jobs").respond(
        json=fx("ats_workable_v3.json"))
    jobs = ATSSource([co("Acme", "workable", "acme")], now=NOW, sleep=lambda s: None).fetch(httpx.Client())
    assert route.call_count == 1
    assert json.loads(route.calls[0].request.content)["query"] == ""
    assert [j.title for j in jobs] == ["Flutter Developer"]  # the 17-day-old job is dropped
    assert jobs[0].source == "ats:workable"


@respx.mock
def test_ats_workable_widget_ok_and_429_marks_blocked():
    respx.get("https://apply.workable.com/api/v1/widget/accounts/acme").respond(json=fx("ats_workable.json"))
    respx.get("https://apply.workable.com/api/v1/widget/accounts/slow").respond(429)
    src = ATSSource([co("Acme", "workable", "acme"), co("Slow", "workable", "slow"),
                     co("Never", "workable", "never")], now=NOW, sleep=lambda s: None)
    jobs = src.fetch(httpx.Client())
    assert [j.source_id for j in jobs] == ["ABC123"] and src.blocked  # "never" is not requested


@respx.mock
def test_validate_companies_reports_and_stops_on_429():
    from jobhunter.validate import validate_companies
    respx.get("https://apply.workable.com/api/v1/widget/accounts/acme").respond(json=fx("ats_workable.json"))
    respx.get("https://apply.workable.com/api/v1/widget/accounts/slow").respond(429)
    never = respx.get("https://apply.workable.com/api/v1/widget/accounts/never").respond(200, json={})
    respx.get("https://x.example/careers").respond(404)
    lines, sleeps = [], []
    rows = validate_companies(
        [co("Acme", "workable", "acme"), co("Slow", "workable", "slow"), co("Never", "workable", "never"),
         co("Page", "html", None), co("Nothing", "none", None)],
        httpx.Client(), sleep=sleeps.append, out=lines.append)
    assert rows[0] == {"name": "Acme", "ats": "workable", "slug": "acme", "status": 200,
                       "api_name": "Acme", "jobs": 1}
    assert rows[1]["status"] == 429 and rows[2]["status"].startswith("skipped") and not never.called
    assert rows[3]["status"] == 404 and len(rows) == 4 and len(lines) == 4
    assert sleeps == [0.5, 0.5]


@respx.mock
def test_workable_search_uses_its_own_window():
    data = fx("workable_search.json")
    data["jobs"][0]["created"] = "2026-12-18T09:00:00.000Z"
    data["jobs"][1]["created"] = "2026-12-14T09:00:00.000Z"  # 4 days old: inside a 7-day window
    respx.get("https://jobs.workable.com/api/v1/jobs").respond(json=data)
    settings = {"max_age_hours": 24, "search": {"keywords": ["flutter"], "linkedin": {"location": "Egypt"},
                                                "workable": {"max_age_hours": 168}}}
    jobs = WorkableSearchSource(settings, now=NOW).fetch(httpx.Client())
    assert len(jobs) == 2
