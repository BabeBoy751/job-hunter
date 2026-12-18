import json
from datetime import datetime, timedelta, timezone

import pytest

from jobhunter import main as jh_main
from jobhunter.report import alerts as al
from jobhunter.report.alerts import check_alerts
from jobhunter.report.health import build_health
from tests.test_pipeline import FakeSource, emls, env, run, state, NOON, FLUTTER  # noqa: F401

NOW = datetime(2026, 12, 18, 23, 0, tzinfo=timezone.utc)


def mk(minutes_ago: float, **kw) -> dict:
    t = NOW - timedelta(minutes=minutes_ago)
    r = {"time": t.isoformat(timespec="seconds"), "sources": {}, "new": 1, "kept": 1, "sent": 1,
         "pending": 0, "followups": 0, "errors": [], "pending_queue": 0}
    r.update(kw)
    return r


def day_runs(day_offset: int, n: int, **kw) -> list[dict]:
    base = (NOW - timedelta(days=day_offset)).replace(hour=8, minute=0)
    return [mk((NOW - base).total_seconds() / 60 - i * 20, **kw) for i in range(n)]


def healthy_week() -> list[dict]:
    return [r for d in range(6, -1, -1) for r in day_runs(d, 32 if d else 3)]


# ---------------------------------------------------------------- health
def test_health_old_entries_missing_keys_do_not_crash():
    html, text = build_health(healthy_week(), NOW)
    assert "Health" in html and "Runs per day" in text and "CVs: made 0" in text
    assert "<script" not in html and "<img" not in html


def test_health_healthy_vs_needs_attention():
    html, text = build_health(healthy_week(), NOW)
    assert "Status: ✅ healthy" in text
    runs = healthy_week()
    runs[-1]["errors"] = ["send: boom"]
    runs[-2]["sources"] = {"ats": {"fetched": 0, "blocked": 0, "errors": 1}}
    html, text = build_health(runs, NOW)
    assert "needs attention" in text and "send errors" in text and "ats succeeded in only" in text
    assert "needs attention" in html


def test_health_low_run_days_flagged_but_not_today():
    runs = [r for d in range(6, -1, -1) for r in day_runs(d, 10 if d == 3 else (5 if d == 0 else 32))]
    html, text = build_health(runs, NOW)
    low = [ln for ln in text.splitlines() if "LOW" in ln]
    assert len(low) == 1 and ": 10" in low[0]
    assert "cron-job.org" in text and "#fde8e8" in html


def test_health_no_runs_at_all():
    _, text = build_health([], NOW)
    assert "needs attention" in text and "not running" in text


def test_health_queue_growth_and_cv_counts():
    runs = healthy_week()
    runs[0]["pending_queue"], runs[-1]["pending_queue"] = 0, 9
    runs[5].update(cv_made=2, cv_llm_failed=1, cv_other_failed=3)
    _, text = build_health(runs, NOW)
    assert "made 2, LLM-failed 1, other-failed 3" in text and "grew from 0 to 9" in text


def test_health_company_failure_ranking():
    runs = healthy_week()
    for i, r in enumerate(runs):
        r["failed_companies"] = ["Dead Co"] + (["Half Co"] if i % 2 == 0 else []) + (["Rare Co"] if i % 10 == 0 else [])
    _, text = build_health(runs, NOW)
    block = text.split("fix or remove the URL):")[1]
    names = [ln.split(":")[0].strip() for ln in block.splitlines() if ln.strip()]
    assert names[0] == "Dead Co" and "Half Co" in names and "Rare Co" not in names


# ---------------------------------------------------------------- alerts
LI_DOWN = {"linkedin": {"fetched": 0, "blocked": 1, "errors": 0}}
LI_SKIP = {"linkedin": {"fetched": 0, "blocked": 0, "errors": 0, "skipped": "backoff"}}


def keys(runs, state=None):
    return [a.key for a in check_alerts(runs, NOW, state or {})]


def test_linkedin_boundary():
    runs = [mk(10 + i * 30, sources=LI_DOWN if i % 2 else LI_SKIP) for i in range(8)]
    assert keys(runs) == ["linkedin_down"]
    assert keys(runs[:7]) == []  # 7 runs: not enough
    runs[3]["sources"] = {"linkedin": {"fetched": 1, "blocked": 1, "errors": 0}}
    assert keys(runs) == []
    old = [mk(12 * 60 + 5 + i, sources=LI_DOWN) for i in range(8)]  # outside the 12h window
    assert keys(old) == []


def test_llm_boundary():
    bad = lambda m: mk(m, cv_llm_failed=1, cv_made=0)  # noqa: E731
    runs = [bad(10), bad(60), bad(120)]
    assert keys(runs) == ["llm_down"]
    assert keys(runs[:2]) == []
    assert keys(runs + [mk(30, cv_made=1)]) == []  # a CV got made in the window
    assert keys(runs + [mk(30)]) == ["llm_down"]  # runs without any CV attempt do not count
    assert keys([bad(10), bad(60), bad(6 * 60 + 1)]) == []


def test_no_jobs_boundary():
    runs = [mk(i * 60, new=0) for i in range(20)]
    assert keys(runs) == ["no_jobs"]
    assert keys(runs[:19]) == []
    runs[7]["new"] = 1
    assert keys(runs) == []


def test_send_errors_boundary():
    e = {"errors": ["send: SMTP down"]}
    runs = [mk(90, new=1), mk(60, **e), mk(30, **e), mk(5, **e)]
    assert keys(runs) == ["send_errors"]
    assert keys(runs[:3]) == []
    assert keys(runs[:1] + runs[2:] + [mk(1)]) == []


def test_dedup_24h():
    runs = [mk(i * 60, new=0) for i in range(20)]
    recent = {"no_jobs": (NOW - timedelta(hours=23, minutes=59)).isoformat()}
    old = {"no_jobs": (NOW - timedelta(hours=24, minutes=1)).isoformat()}
    assert keys(runs, recent) == [] and keys(runs, old) == ["no_jobs"]
    a = check_alerts(runs, NOW, {})[0]
    assert a.subject.startswith("[JobHunter]") and "What to do" in a.text and "What to do" in a.html


def test_run_alerts_send_failure_is_swallowed(tmp_path):
    (tmp_path / "runs.json").write_text(json.dumps([mk(i * 60, new=0) for i in range(20)]))

    def boom(msg):
        raise OSError("smtp down")

    assert al.run_alerts(tmp_path, boom, "a@x", "a@x", NOW) == []
    assert not (tmp_path / "alerts.json").exists()


# ---------------------------------------------------------------- integration
def test_run_hunt_sends_alert_once(env):  # noqa: F811
    root, _ = env
    (root / "state").mkdir()
    seeded = [{"time": (NOON - timedelta(minutes=30 * i + 10)).isoformat(), "sources": LI_DOWN, "new": 0,
               "kept": 0, "sent": 0, "pending": 0, "followups": 0, "errors": [], "pending_queue": 0}
              for i in range(8)]
    (root / "state" / "runs.json").write_text(json.dumps(seeded))
    run(env, [FakeSource("linkedin", [], blocked=True)])
    alerts = [m for m in emls(root) if "ALERT" in str(m["Subject"])]
    assert len(alerts) == 1 and "LinkedIn" in str(alerts[0]["Subject"])
    assert "linkedin_down" in state(root, "alerts.json")
    run(env, [FakeSource("linkedin", [], blocked=True)], now=NOON + timedelta(minutes=30))
    assert len([m for m in emls(root) if "ALERT" in str(m["Subject"])]) == 1


def test_run_summary_has_new_keys(env):  # noqa: F811
    s = run(env, [FakeSource("ats", [])])
    for k, v in (("cv_made", 0), ("cv_llm_failed", 0), ("cv_other_failed", 0), ("deferred", 0),
                 ("failed_companies", [])):
        assert s[k] == v


def test_weekly_command_contains_health_section(env, capsys):  # noqa: F811
    root, settings = env
    (root / "state").mkdir(exist_ok=True)
    runs = [mk(i * 60) for i in range(5)]
    (root / "state" / "runs.json").write_text(json.dumps(runs))
    assert jh_main.cmd_weekly(None, settings, root) == 0
    msg = emls(root)[-1]
    body = msg.get_body(("plain",)).get_content()
    assert "== Health (last 7 days) ==" in body
    assert "Health (last 7 days)" in msg.get_body(("html",)).get_content()


def test_days_before_first_run_are_not_flagged_and_partial_block_counts_as_success():
    from datetime import datetime, timezone
    from jobhunter.report.health import build_health
    now = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
    runs = [{"time": f"2026-12-19T{h:02d}:00:00+00:00", "new": 1, "sent": 1, "errors": [],
             "sources": {"linkedin": {"fetched": 9, "blocked": 1, "errors": 0}}} for h in range(8, 24)]
    _, text = build_health(runs, now)
    assert "LOW" not in text  # 12-14..12-18: bot didn't exist; 12-19: first day; 12-20: today
    assert "linkedin: 16 / 100%" in text
