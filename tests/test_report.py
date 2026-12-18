import json
from datetime import datetime, timedelta, timezone

from jobhunter.models import Job
from jobhunter.report.stats import record
from jobhunter.report.weekly import build_weekly

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def job(i, desc, track="flutter", company="Acme"):
    return Job(source="t", source_id=str(i), url="u", title=f"Dev {i}", company=company, location="Cairo",
               description=desc, city="Cairo", level="Mid", track=track)


def entry(i, d, skills, track="flutter"):
    return {"d": d, "uid": f"t:{i}", "title": "x", "company": "Acme", "city": "Cairo",
            "level": "Mid", "track": track, "skills": skills}


def test_record_dedup_and_prune(tmp_path):
    p = tmp_path / "s.json"
    old = (NOW - timedelta(days=60)).date().isoformat()
    p.write_text(json.dumps([entry(99, old, ["Dart"])]))
    record([job(1, "Flutter and Dart")], p, NOW)
    record([job(1, "Flutter and Dart"), job(2, "Python")], p, NOW)
    data = json.loads(p.read_text())
    assert [e["uid"] for e in data] == ["t:1", "t:2"]
    assert "Flutter" in data[0]["skills"] and "description" not in data[0]


def test_percentages_marks_trends(tmp_path):
    p = tmp_path / "s.json"
    d = NOW.date().isoformat()
    prev = (NOW - timedelta(days=8)).date().isoformat()
    cur = [entry(i, d, ["Flutter", "Java"] if i < 2 else ["Flutter"]) for i in range(4)]
    old = [entry(10 + i, prev, ["Flutter"]) for i in range(4)]
    p.write_text(json.dumps(cur + old))
    subject, html, text = build_weekly(p, NOW)
    assert "12–18 Dec" in subject
    assert "✅ Flutter: 100%" in text
    assert "❌ Java: 50% ↑" in text
    assert "1. Java — 50% ↑" in text
    assert "4 jobs this week vs 4 last week" in text
    assert "<div" in html and "<script" not in html


def test_empty_week(tmp_path):
    subject, html, text = build_weekly(tmp_path / "none.json", NOW)
    assert "No jobs recorded" in text and "Weekly" in subject
