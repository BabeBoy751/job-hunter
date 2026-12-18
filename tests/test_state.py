import json
from datetime import datetime, timedelta, timezone

from jobhunter.models import Job
from jobhunter.state import PendingStore, SeenStore, SentStore, dedupe_batch

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def make_job(source="linkedin", sid="1", url=None, title="Flutter Developer", company="Acme Ltd"):
    return Job(source=source, source_id=sid, url=url or f"https://x.test/{source}/{sid}",
               title=title, company=company, location="Cairo")


def test_sent_roundtrip(tmp_path):
    path = tmp_path / "sent.json"
    store = SentStore(path)
    store.load()
    assert store.records == []  # missing file -> empty
    job = make_job()
    store.mark_sent(job, "<m1@x>", now=NOW)
    store.save()

    again = SentStore(path)
    again.load()
    assert again.is_sent(job)
    rec = again.find(job)
    assert rec["uid"] == job.uid and rec["key"] == job.dedup_key
    assert rec["message_id"] == "<m1@x>" and rec["sent_at"] == NOW.isoformat()
    assert json.loads(path.read_text(encoding="utf-8"))[0]["company"] == "Acme Ltd"


def test_find_by_uid_and_by_key_across_sources(tmp_path):
    store = SentStore(tmp_path / "sent.json")
    store.mark_sent(make_job("linkedin", "1"), "<a>", now=NOW)
    assert store.find(make_job("linkedin", "1")) is not None  # by uid
    same_job_other_source = make_job("workable", "99", title="flutter developer!", company="ACME")
    assert store.find(same_job_other_source) is not None  # by dedup_key
    assert store.find(make_job("workable", "99", title="Backend Dev")) is None


def test_add_url_stores_extra_source_url(tmp_path):
    store = SentStore(tmp_path / "sent.json")
    store.mark_sent(make_job("linkedin", "1", url="https://li/1"), "<a>", now=NOW)
    other = make_job("workable", "9", url="https://wk/9")
    store.add_url(other)
    store.add_url(other)  # no duplicates
    assert store.find(other)["urls"] == ["https://wk/9"]


def test_prune_and_sorted_save(tmp_path):
    path = tmp_path / "sent.json"
    store = SentStore(path)
    store.mark_sent(make_job(sid="new"), "<n>", now=NOW)
    store.mark_sent(make_job(sid="old", title="Old Role"), "<o>", now=NOW - timedelta(days=120))
    store.mark_sent(make_job(sid="mid", title="Mid Role"), "<m>", now=NOW - timedelta(days=10))
    store.prune(days=90, now=NOW)
    assert {r["uid"] for r in store.records} == {"linkedin:new", "linkedin:mid"}
    store.save()
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert [r["uid"] for r in saved] == ["linkedin:mid", "linkedin:new"]


def test_pending_add_bump_remove(tmp_path):
    path = tmp_path / "pending.json"
    pending = PendingStore(path)
    pending.load()
    assert pending.items() == []
    job = make_job(sid="p1")
    pending.add(job, "<p1@x>")
    pending.save()

    again = PendingStore(path)
    again.load()
    (item_job, mid, attempts), = again.items()
    assert item_job.uid == job.uid and item_job.company == "Acme Ltd"
    assert mid == "<p1@x>" and attempts == 0
    again.bump(job.uid)
    again.bump(job.uid)
    assert again.items()[0][2] == 2
    again.remove(job.uid)
    assert again.items() == []


def test_dedupe_batch_merges_urls_keeps_first():
    a = make_job("linkedin", "1", url="https://li/1")
    b = make_job("workable", "2", url="https://wk/2")
    c = make_job("careers", "3", url="https://co/3", title="Backend Dev")
    d = make_job("ats:lever", "4", url="https://lv/4")
    out = dedupe_batch([a, b, c, d])
    assert [j.uid for j in out] == ["linkedin:1", "careers:3"]
    assert out[0].extra_urls == ["https://wk/2", "https://lv/4"]
    assert out[1].extra_urls == []


def test_atomic_write_leaves_valid_json_and_no_tmp(tmp_path):
    path = tmp_path / "state" / "sent.json"
    store = SentStore(path)
    store.mark_sent(make_job(title="Arabic Dev ٣"), "<u>", now=NOW)  # non-ASCII
    store.save()
    store.save()  # overwrite must still be valid
    assert json.loads(path.read_text(encoding="utf-8"))[0]["title"] == "Arabic Dev ٣"
    assert "Arabic" in path.read_text(encoding="utf-8")  # ensure_ascii=False
    assert not (path.parent / "sent.json.tmp").exists()


def test_seen_store_roundtrip_and_prune(tmp_path):
    path = tmp_path / "seen.json"
    store = SeenStore(path)
    store.load()
    store.add("linkedin:old", now=NOW - timedelta(days=5))
    store.add("linkedin:new", now=NOW)
    store.save()
    again = SeenStore(path)
    again.load()
    assert "linkedin:old" in again and "linkedin:new" in again
    again.prune(days=3, now=NOW)
    assert "linkedin:old" not in again and "linkedin:new" in again


def test_source_runs_interval_and_backoff(tmp_path):
    from jobhunter.state import SourceRuns
    runs = SourceRuns(tmp_path / "source_runs.json")
    runs.load()
    assert runs.skip_reason("ats", 180, now=NOW) is None
    runs.mark_run("ats", now=NOW)
    assert runs.skip_reason("ats", 180, now=NOW + timedelta(minutes=179)) == "interval"
    assert runs.skip_reason("ats", 180, now=NOW + timedelta(minutes=180)) is None
    assert runs.skip_reason("ats", 0, now=NOW) is None
    runs.mark_blocked("linkedin", 60, now=NOW)
    runs.save()
    again = SourceRuns(tmp_path / "source_runs.json")
    again.load()
    assert again.skip_reason("linkedin", 0, now=NOW + timedelta(minutes=59)) == "backoff"
    assert again.skip_reason("linkedin", 0, now=NOW + timedelta(minutes=61)) is None
