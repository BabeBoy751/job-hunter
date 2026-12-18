"""End-to-end pipeline tests with fake sources, a fake LLM and a fake tailor (no network, no LibreOffice)."""
from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta
from email import message_from_bytes, policy
from pathlib import Path

import httpx
import pytest

from jobhunter import main as jh_main
from jobhunter.config import cairo_tz, load_settings
from jobhunter.models import Job, LLMUnavailable, SourceBlocked, TailoredCV
from jobhunter.pipeline import match_company, order_jobs, run_hunt

NOON = datetime(2026, 12, 18, 12, 0, tzinfo=cairo_tz())
NIGHT = datetime(2026, 12, 18, 3, 0, tzinfo=cairo_tz())


class FakeLLM:
    def __init__(self, down: bool = False):
        self.down = down
        self.calls = 0

    def complete(self, system: str, user: str, json_mode: bool = False) -> str:
        self.calls += 1
        if self.down:
            raise LLMUnavailable("all providers down (fake)")
        return "{}"


def fake_tailor(job: Job, base: Path, out_dir: Path, llm) -> TailoredCV:
    llm.complete("sys", "user", json_mode=True)  # LLMUnavailable propagates like the real one
    out_dir.mkdir(parents=True, exist_ok=True)
    docx = out_dir / f"CV_{job.source_id}.docx"
    docx.write_bytes(b"fake docx")
    return TailoredCV(track=job.track, docx_path=str(docx), pdf_path=None, ats_before=40, ats_after=70,
                      added_keywords=["Dart"], missing_keywords=[], apply_message="Hello", changes=[])


class FakeSource:
    def __init__(self, name: str, jobs: list[Job], blocked: bool = False):
        self.name, self.jobs, self.blocked = name, jobs, blocked
        self.enriched: list[str] = []

    def fetch(self, client):
        if self.blocked:
            raise SourceBlocked("HTTP 429 (fake)")
        return [copy.deepcopy(j) for j in self.jobs]

    def enrich(self, client, job: Job) -> Job:
        self.enriched.append(job.uid)
        return job


def job(sid: str, title: str, location: str = "Cairo, Egypt", desc: str = "", source: str = "fake",
        company: str = "Acme", hours_ago: int = 1) -> Job:
    return Job(source=source, source_id=sid, url=f"https://jobs.example/{source}/{sid}", title=title,
               company=company, location=location, description=desc,
               posted_at=NOON - timedelta(hours=hours_ago))


# realistic descriptions: a CV is only tailored when the job has >= 200 chars of description
PAD = (" You will join a small product team, ship features every sprint, review pull requests, write"
       " clean and tested code, and help release our apps to Google Play and the App Store. Hybrid work"
       " from our office, flexible hours, and a yearly learning budget.")
FLUTTER = job("f1", "Flutter Developer", desc="Build apps with Flutter and Dart." + PAD)
SE = job("s1", "Software Engineer", "Giza, Egypt", "Join our team." + PAD, hours_ago=2)
GAP = job("g1", "Backend Engineer", desc="Java Spring Kafka", hours_ago=3)
REJECTED = job("r1", "Flutter Developer", "Mansoura, Egypt", "Flutter", company="Far Co")


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # sender writes .eml files to ./out/mail
    monkeypatch.setenv("JH_DRY_RUN", "1")
    for k in ("GMAIL_USER", "GMAIL_APP_PASSWORD", "MAIL_TO"):
        monkeypatch.delenv(k, raising=False)
    (tmp_path / "companies.yaml").write_text(
        "companies:\n- name: Acme (acme.example)\n  city: Cairo\n  industry: Fintech\n  website: https://acme.example\n",
        encoding="utf-8")
    settings = load_settings()
    settings["search"]["careers"]["companies_files"] = [str(tmp_path / "companies.yaml")]
    settings["tailoring"]["max_cvs_per_run"] = 8
    return tmp_path, settings


def run(env, sources, llm=None, now=NOON, **kw):
    root, settings = env
    with httpx.Client() as client:
        return run_hunt(settings, root=root, llm=llm or FakeLLM(), tailor=fake_tailor, sources=sources,
                        client=client, now=now, **kw)


def emls(root: Path) -> list:
    d = root / "out" / "mail"
    files = sorted(d.glob("*.eml")) if d.is_dir() else []
    return [message_from_bytes(f.read_bytes(), policy=policy.default) for f in files]


def attachments(msg) -> list[str]:
    return [p.get_filename() for p in msg.iter_attachments()]


def state(root: Path, name: str):
    return json.loads((root / "state" / name).read_text(encoding="utf-8"))


def test_first_run_sends_then_second_run_sends_nothing(env):
    root, _ = env
    src = FakeSource("fake", [FLUTTER, SE, GAP])
    s1 = run(env, [src])
    assert s1["sent"] == 3 and s1["pending"] == 0
    mails = emls(root)
    assert len(mails) == 3
    # order: flutter, se, gap
    assert "[Flutter]" in mails[0]["Subject"] and "[SE]" in mails[1]["Subject"] and "Gap" in mails[2]["Subject"]
    assert len(state(root, "sent.json")) == 3
    assert len(state(root, "runs.json")) == 1
    assert state(root, "weekly_stats.json")

    s2 = run(env, [FakeSource("fake", [FLUTTER, SE, GAP])])
    assert s2["sent"] == 0 and s2["new"] == 0
    assert len(emls(root)) == 3
    assert len(state(root, "runs.json")) == 2


def test_gap_job_has_no_cv_and_cv_jobs_do(env):
    root, _ = env
    run(env, [FakeSource("fake", [FLUTTER, GAP])])
    flutter, gap = emls(root)
    assert attachments(flutter) == ["CV_f1.docx"]
    assert attachments(gap) == []
    assert "Skill gap" in gap.get_body(("plain",)).get_content()


def test_company_profile_is_matched(env):
    root, _ = env
    run(env, [FakeSource("fake", [FLUTTER])])
    body = emls(root)[0].get_body(("plain",)).get_content()
    assert "Fintech" in body and "unknown company" not in body


def test_llm_down_goes_pending_then_followup_is_threaded(env):
    root, _ = env
    s1 = run(env, [FakeSource("fake", [FLUTTER])], llm=FakeLLM(down=True))
    assert s1["sent"] == 1 and s1["pending"] == 1
    first = emls(root)[0]
    assert "⏳" in first["Subject"] and attachments(first) == []
    pend = state(root, "pending.json")
    assert len(pend) == 1 and pend[0]["message_id"] == first["Message-ID"]

    s2 = run(env, [FakeSource("fake", [FLUTTER])], llm=FakeLLM())
    assert s2["followups"] == 1 and s2["sent"] == 0
    follow = emls(root)[1]
    assert follow["In-Reply-To"] == first["Message-ID"]
    assert follow["Subject"].startswith("Re: ") and first["Subject"] in follow["Subject"]
    assert attachments(follow) == ["CV_f1.docx"]
    assert state(root, "pending.json") == []


def test_pending_attempts_are_bumped_then_dropped(env):
    root, settings = env
    settings["tailoring"]["pending_max_attempts"] = 2
    run(env, [FakeSource("fake", [FLUTTER])], llm=FakeLLM(down=True))
    run(env, [], llm=FakeLLM(down=True))
    run(env, [], llm=FakeLLM(down=True))
    assert state(root, "pending.json")[0]["attempts"] == 2
    run(env, [], llm=FakeLLM())
    assert state(root, "pending.json") == []
    assert len([m for m in emls(root) if "ALERT" not in str(m["Subject"])]) == 1  # gave up: no followup


def test_blocked_source_does_not_stop_others(env):
    root, _ = env
    s = run(env, [FakeSource("linkedin", [], blocked=True), FakeSource("fake", [FLUTTER])])
    assert s["sources"]["linkedin"]["blocked"] == 1
    assert s["sources"]["fake"]["fetched"] == 1
    assert s["sent"] == 1 and len(emls(root)) == 1


def test_broken_enrich_and_blocked_enrich_keep_jobs(env):
    root, _ = env

    class BlockingEnrich(FakeSource):
        def enrich(self, client, job):
            self.enriched.append(job.uid)
            raise SourceBlocked("429")

    bare = [job("f1", "Flutter Developer"), job("s1", "Software Engineer", hours_ago=2)]
    src = BlockingEnrich("fake", bare)
    s = run(env, [src])
    assert src.enriched == ["fake:f1"]  # stopped enriching after the block
    assert s["sent"] == 0  # not sent without a description: deferred to the next run
    assert sorted(state(root, "deferred.json")) == ["fake:f1", "fake:s1"]
    ok = FakeSource("fake", [])  # next run: source no longer returns them, enrich works
    s = run(env, [ok], now=NOON + timedelta(minutes=61))
    assert s["sent"] == 2 and sorted(ok.enriched) == ["fake:f1", "fake:s1"]
    assert state(root, "deferred.json") == {}


def test_outside_active_hours_exits_without_sending(env):
    root, _ = env
    assert run(env, [FakeSource("fake", [FLUTTER])], now=NIGHT) is None
    assert emls(root) == []
    assert not (root / "state").exists()
    assert run(env, [FakeSource("fake", [FLUTTER])], now=NIGHT, force=True)["sent"] == 1


def test_rejected_job_goes_to_seen_and_is_not_enriched_again(env):
    root, _ = env
    src = FakeSource("fake", [REJECTED, FLUTTER])
    s = run(env, [src])
    # FLUTTER already has a full description -> no detail request spent on it
    assert s["sent"] == 1 and src.enriched == ["fake:r1"]
    assert "fake:r1" in state(root, "seen.json")

    src2 = FakeSource("fake", [REJECTED, FLUTTER])
    s2 = run(env, [src2])
    assert src2.enriched == [] and s2["new"] == 0 and s2["sent"] == 0


def test_irrelevant_title_is_not_enriched_at_all(env):
    root, _ = env
    src = FakeSource("fake", [job("x1", "Sales Manager")])
    run(env, [src])
    assert src.enriched == [] and "fake:x1" in state(root, "seen.json")


def test_over_the_cap_goes_pending(env):
    root, settings = env
    settings["tailoring"]["max_cvs_per_run"] = 1
    s = run(env, [FakeSource("fake", [FLUTTER, SE, GAP])])
    assert s["sent"] == 3 and s["pending"] == 1
    pend = state(root, "pending.json")
    assert [p["job"]["source_id"] for p in pend] == ["s1"]
    mails = emls(root)
    assert attachments(mails[0]) == ["CV_f1.docx"] and "⏳" in mails[1]["Subject"]


def test_same_job_on_other_source_adds_url_not_email(env):
    root, _ = env
    run(env, [FakeSource("fake", [FLUTTER])])
    dup = job("777", "Flutter Developer", source="other", desc="Flutter")
    s = run(env, [FakeSource("other", [dup])])
    assert s["sent"] == 0
    assert state(root, "sent.json")[0]["urls"] == [dup.url]


def test_mid_run_crash_keeps_already_sent_jobs(env):
    root, settings = env
    calls = []

    def flaky_send(msg):
        calls.append(msg["Subject"])
        if len(calls) == 2:
            raise ConnectionError("smtp down")
        from jobhunter.mail.sender import send
        return send(msg)

    with httpx.Client() as client:
        s = run_hunt(settings, root=root, llm=FakeLLM(), tailor=fake_tailor, send=flaky_send,
                     sources=[FakeSource("fake", [FLUTTER, SE, GAP])], client=client, now=NOON)
    assert s["sent"] == 1 and s["errors"]
    assert len(state(root, "sent.json")) == 1
    s2 = run(env, [FakeSource("fake", [FLUTTER, SE, GAP])])
    assert s2["sent"] == 2  # only the two unsent ones


def test_limit(env):
    s = run(env, [FakeSource("fake", [FLUTTER, SE, GAP])], limit=1)
    assert s["new"] == 1 and s["sent"] == 1


def test_order_and_company_match_helpers():
    old_flutter = job("f0", "Flutter Developer", hours_ago=10)
    for j, t in ((old_flutter, "flutter"), (FLUTTER, "flutter"), (SE, "se"), (GAP, "gap")):
        j.track = t
    assert [j.source_id for j in order_jobs([GAP, SE, old_flutter, FLUTTER])] == ["f1", "f0", "s1", "g1"]
    cos = [{"name": "Objects (objects.ws)"}, {"name": "Rubikal"}]
    assert match_company(job("a", "x", company="Objects"), cos)["name"].startswith("Objects")
    assert match_company(job("b", "x", company="Rubikal LLC"), cos)["name"] == "Rubikal"
    assert match_company(job("c", "x", company="Nobody"), cos) is None


def test_cli_outside_hours_exits_zero(monkeypatch, capsys):
    monkeypatch.setattr(jh_main.config, "in_active_hours", lambda s, now=None: False)
    monkeypatch.setattr("jobhunter.pipeline.config.in_active_hours", lambda s, now=None: False)
    assert jh_main.main(["run"]) == 0
    assert "outside active hours" in capsys.readouterr().out


def test_slow_sources_respect_interval(env):
    ats = FakeSource("ats", [])
    run(env, [ats])
    run(env, [ats], now=NOON + timedelta(minutes=30))
    s = run(env, [ats], now=NOON + timedelta(minutes=181))
    assert s["sources"]["ats"].get("skipped") is None
    root, _ = env
    runs = state(root, "runs.json")
    assert runs[1]["sources"]["ats"]["skipped"] == "interval"
    assert "last_run" in state(root, "source_runs.json")["ats"]


def test_blocked_source_backs_off_for_an_hour(env):
    li = FakeSource("linkedin", [FLUTTER], blocked=True)
    run(env, [li])
    li.blocked = False
    s = run(env, [li], now=NOON + timedelta(minutes=30))
    assert s["sources"]["linkedin"]["skipped"] == "backoff" and s["sent"] == 0
    s = run(env, [li], now=NOON + timedelta(minutes=61))
    assert s["sent"] == 1


def test_block_during_enrich_starts_backoff(env):
    class BlockingEnrich(FakeSource):
        def enrich(self, client, job):
            raise SourceBlocked("429")

    li_job = job("l1", "Flutter Developer", desc="Flutter", source="linkedin")
    s = run(env, [BlockingEnrich("linkedin", [li_job])])
    assert s["sent"] == 0 and s["sources"]["linkedin"]["blocked"] == 1
    s = run(env, [BlockingEnrich("linkedin", [SE])], now=NOON + timedelta(minutes=30))
    assert s["sources"]["linkedin"]["skipped"] == "backoff"


def test_enrich_cap_defers_the_rest(env):
    root, _ = env
    bare = [job(f"l{i}", f"Flutter Developer {i}", source="linkedin") for i in range(8)]
    src = FakeSource("linkedin", bare)
    s = run(env, [src])
    assert len(src.enriched) == 6 and s["sent"] == 6
    assert len(state(root, "deferred.json")) == 2


def test_deferred_job_is_sent_title_only_when_too_old(env):
    root, _ = env

    class BlockingEnrich(FakeSource):
        def enrich(self, client, job):
            raise SourceBlocked("429")

    old = job("o1", "Flutter Developer", source="linkedin", hours_ago=21)
    s = run(env, [BlockingEnrich("linkedin", [old, job("n1", "Software Engineer", source="linkedin")])])
    # o1's detail request is blocked -> deferred; n1 is deferred behind it. Nothing sent yet.
    assert s["sent"] == 0
    s = run(env, [FakeSource("fake", [])], now=NOON + timedelta(minutes=30))  # linkedin still in backoff
    # o1 is now 21.5h old -> sent title-only without CV; n1 waits
    assert s["sent"] == 1
    assert list(state(root, "deferred.json")) == ["linkedin:n1"]


def test_job_without_description_gets_no_cv(env):
    root, _ = env
    src = FakeSource("fake", [job("x1", "Software Engineer")])
    src.enrich = lambda client, j: j  # enrich returns nothing new
    s = run(env, [src])
    assert s["sent"] == 1 and s["pending"] == 0
    assert state(root, "pending.json") == []
