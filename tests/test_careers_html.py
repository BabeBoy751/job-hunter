import json

import httpx
import respx

from jobhunter.models import LLMUnavailable
from jobhunter.sources.base import make_client
from jobhunter.sources.careers_html import CareersHtmlSource

URL = "https://acme.test/careers"
CO = [{"name": "Acme Egypt", "careers_url": URL, "ats": "html", "city": "Cairo"},
      {"name": "Other", "careers_url": "https://o.test/c", "ats": "lever"}]


def page(*titles):
    body = "".join(f'<li><a href="/jobs/{i}">{t}</a> Cairo</li>' for i, t in enumerate(titles))
    return ("<html><body><nav>menu</nav><main><h1>Join our amazing team</h1>"
            + "<p>We build great software products for clients across the region.</p>" * 6
            + f"<ul>{body}</ul></main><footer>f</footer></body></html>")


class FakeLLM:
    def __init__(self, titles=None, exc=None):
        self.titles, self.exc, self.calls = titles or [], exc, 0

    def complete(self, system, user, json_mode=False):
        self.calls += 1
        if self.exc:
            raise self.exc
        return json.dumps({"jobs": [{"title": t, "location": None, "url": None} for t in self.titles]})


def run(tmp_path, llm):
    return CareersHtmlSource(CO, llm, tmp_path).fetch(make_client())


@respx.mock
def test_first_run_silent_then_unchanged_then_changed(tmp_path):
    respx.get(URL).mock(return_value=httpx.Response(200, text=page("Flutter Dev")))
    llm = FakeLLM(["Flutter Dev"])
    assert run(tmp_path, llm) == []
    snap = json.loads((tmp_path / "acme-egypt.json").read_text())
    assert snap["jobs"] == ["flutter dev"] and "hash" in snap
    assert llm.calls == 1
    assert run(tmp_path, llm) == [] and llm.calls == 1  # unchanged -> no LLM call

    respx.get(URL).mock(return_value=httpx.Response(200, text=page("Flutter Dev", "QA Engineer")))
    llm2 = FakeLLM(["Flutter Dev", "QA Engineer"])
    jobs = run(tmp_path, llm2)
    assert [j.title for j in jobs] == ["QA Engineer"]
    j = jobs[0]
    assert (j.source, j.source_id, j.company, j.location, j.url) == (
        "careers", "acme-egypt:qa engineer", "Acme Egypt", "Cairo", URL)


@respx.mock
def test_llm_unavailable_keeps_snapshot(tmp_path):
    respx.get(URL).mock(return_value=httpx.Response(200, text=page("A")))
    assert run(tmp_path, FakeLLM(exc=LLMUnavailable("x"))) == []
    assert not (tmp_path / "acme-egypt.json").exists()


@respx.mock
def test_js_only_skipped_for_days(tmp_path):
    route = respx.get(URL).mock(return_value=httpx.Response(200, text="<html><body><div id=app></div></body></html>"))
    llm = FakeLLM(["X"])
    assert run(tmp_path, llm) == []
    assert json.loads((tmp_path / "acme-egypt.json").read_text())["js_only"] is True
    run(tmp_path, llm)
    assert route.call_count == 1 and llm.calls == 0


@respx.mock
def test_blocked_and_network_error_skipped(tmp_path):
    respx.get(URL).mock(return_value=httpx.Response(403))
    assert run(tmp_path, FakeLLM()) == []
    respx.get(URL).mock(side_effect=httpx.ConnectError("boom"))
    assert run(tmp_path, FakeLLM()) == []
