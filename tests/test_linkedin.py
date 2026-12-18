from pathlib import Path

import httpx
import pytest
import respx

from jobhunter.models import SourceBlocked
from jobhunter.sources.linkedin import JOB_URL, SEARCH_URL, LinkedInSource

FX = Path(__file__).parent / "fixtures"
SETTINGS = {"search": {"keywords": ["flutter", "mobile developer"],
                       "linkedin": {"location": "Egypt", "geo_id": "106155005"}}}


def src():
    return LinkedInSource(SETTINGS, sleep=lambda s: None)


@respx.mock
def test_fetch_parses_cards_and_query():
    route = respx.get(SEARCH_URL).mock(
        return_value=httpx.Response(200, text=(FX / "linkedin_search.html").read_text("utf8")))
    with httpx.Client() as c:
        jobs = src().fetch(c)
    q = route.calls[0].request.url.params
    assert q["keywords"] == '"flutter" OR "mobile developer"'
    assert q["f_TPR"] == "r86400" and q["sortBy"] == "DD" and q["geoId"] == "106155005"
    assert len(jobs) == 2
    j = jobs[0]
    assert (j.source, j.source_id, j.uid) == ("linkedin", "4012345678", "linkedin:4012345678")
    assert j.title == "Flutter Developer" and j.company == "Acme Software"
    assert j.location == "Cairo, Cairo, Egypt" and j.posted_at.year == 2026
    assert "?" not in j.url


@respx.mock
def test_fetch_empty():
    respx.get(SEARCH_URL).mock(return_value=httpx.Response(200, text=""))
    with httpx.Client() as c:
        assert src().fetch(c) == []


@respx.mock
def test_enrich():
    respx.get(JOB_URL + "4012345678").mock(
        return_value=httpx.Response(200, text=(FX / "linkedin_job.html").read_text("utf8")))
    with httpx.Client() as c:
        s = src()
        job = s._parse_search((FX / "linkedin_search.html").read_text("utf8"))[0]
        job = s.enrich(c, job)
    assert "Dart, BLoC" in job.description
    assert "Seniority level: Mid-Senior level" in job.description
    assert job.remote is True


@pytest.mark.parametrize("status", [429, 403, 999])
@respx.mock
def test_blocked(status):
    respx.get(SEARCH_URL).mock(return_value=httpx.Response(status))
    with httpx.Client() as c, pytest.raises(SourceBlocked):
        src().fetch(c)


@respx.mock
def test_enrich_blocked():
    respx.get(JOB_URL + "1234567").mock(return_value=httpx.Response(429))
    s = src()
    from jobhunter.models import Job
    with httpx.Client() as c, pytest.raises(SourceBlocked):
        s.enrich(c, Job("linkedin", "1234567", "u", "t", "c", "l"))
