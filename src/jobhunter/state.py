"""JSON state stores: sent jobs (dedup) and pending CVs (retry queue). Atomic writes."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jobhunter.models import Job


def _now(now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    return now if now.tzinfo else now.replace(tzinfo=timezone.utc)


def _parse(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _atomic_write(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _read(path: Path, default: object) -> object:
    if not path.exists():
        return default
    text = path.read_text(encoding="utf-8").strip()
    return json.loads(text) if text else default


class SentStore:
    """state/sent.json: every job we emailed. Matched by uid or by company|title key."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.records: list[dict] = []

    def load(self) -> None:
        self.records = list(_read(self.path, []))

    def find(self, job: Job) -> dict | None:
        for rec in self.records:
            if rec.get("uid") == job.uid or rec.get("key") == job.dedup_key:
                return rec
        return None

    def is_sent(self, job: Job) -> bool:
        return self.find(job) is not None

    def mark_sent(self, job: Job, message_id: str, now: datetime | None = None) -> None:
        existing = self.find(job)
        if existing is not None:
            self.add_url(job)
            return
        self.records.append({
            "uid": job.uid,
            "key": job.dedup_key,
            "title": job.title,
            "company": job.company,
            "url": job.url,
            "sent_at": _now(now).isoformat(),
            "message_id": message_id,
        })

    def add_url(self, job: Job) -> None:
        rec = self.find(job)
        if rec is None:
            return
        urls = rec.setdefault("urls", [])
        for u in [job.url, *job.extra_urls]:
            if u and u != rec.get("url") and u not in urls:
                urls.append(u)

    def prune(self, days: int = 90, now: datetime | None = None) -> None:
        cutoff = _now(now) - timedelta(days=days)
        self.records = [r for r in self.records if _parse(r["sent_at"]) >= cutoff]

    def save(self) -> None:
        self.records.sort(key=lambda r: _parse(r["sent_at"]))
        _atomic_write(self.path, self.records)


class PendingStore:
    """state/pending.json: jobs whose CV failed (LLM down); retried in later runs."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.records: list[dict] = []

    def load(self) -> None:
        self.records = list(_read(self.path, []))

    def add(self, job: Job, message_id: str, now: datetime | None = None) -> None:
        self.remove(job.uid)
        self.records.append({
            "job": job.to_dict(),
            "message_id": message_id,
            "attempts": 0,
            "added_at": _now(now).isoformat(),
        })

    def items(self) -> list[tuple[Job, str, int]]:
        return [(Job.from_dict(r["job"]), r["message_id"], r["attempts"]) for r in self.records]

    def bump(self, uid: str) -> None:
        for r in self.records:
            if Job.from_dict(r["job"]).uid == uid:
                r["attempts"] += 1

    def remove(self, uid: str) -> None:
        self.records = [r for r in self.records if Job.from_dict(r["job"]).uid != uid]

    def save(self) -> None:
        _atomic_write(self.path, self.records)


def dedupe_batch(jobs: list[Job]) -> list[Job]:
    """Within one run, keep the first job per dedup_key and merge the others' URLs into it."""
    kept: dict[str, Job] = {}
    for job in jobs:
        first = kept.get(job.dedup_key)
        if first is None:
            kept[job.dedup_key] = job
            continue
        for u in [job.url, *job.extra_urls]:
            if u and u != first.url and u not in first.extra_urls:
                first.extra_urls.append(u)
    return list(kept.values())


class SeenStore:
    """state/seen.json: uids of jobs the filters REJECTED -> ISO date. Pruned after a few days.

    Stops excluded jobs from being re-enriched (one LinkedIn request each) on every run.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.records: dict[str, str] = {}

    def load(self) -> None:
        data = _read(self.path, {})
        self.records = dict(data) if isinstance(data, dict) else {}

    def __contains__(self, uid: str) -> bool:
        return uid in self.records

    def add(self, uid: str, now: datetime | None = None) -> None:
        self.records[uid] = _now(now).date().isoformat()

    def prune(self, days: int = 3, now: datetime | None = None) -> None:
        cutoff = (_now(now) - timedelta(days=days)).date().isoformat()
        self.records = {u: d for u, d in self.records.items() if d >= cutoff}

    def save(self) -> None:
        _atomic_write(self.path, dict(sorted(self.records.items())))


class SourceRuns:
    """state/source_runs.json: per source last successful fetch + 429 backoff.

    {"ats": {"last_run": iso, "blocked_until": iso | null}, ...}
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.records: dict[str, dict] = {}

    def load(self) -> None:
        data = _read(self.path, {})
        self.records = dict(data) if isinstance(data, dict) else {}

    def skip_reason(self, name: str, interval_minutes: int, now: datetime | None = None) -> str | None:
        """'backoff' / 'interval' when the source must not run now, else None."""
        now = _now(now)
        rec = self.records.get(name) or {}
        if rec.get("blocked_until") and _parse(rec["blocked_until"]) > now:
            return "backoff"
        if interval_minutes > 0 and rec.get("last_run") and \
                now - _parse(rec["last_run"]) < timedelta(minutes=interval_minutes):
            return "interval"
        return None

    def mark_run(self, name: str, now: datetime | None = None) -> None:
        rec = self.records.setdefault(name, {})
        rec["last_run"] = _now(now).isoformat()
        rec["blocked_until"] = None

    def mark_blocked(self, name: str, minutes: int = 60, now: datetime | None = None) -> None:
        rec = self.records.setdefault(name, {})
        rec["blocked_until"] = (_now(now) + timedelta(minutes=minutes)).isoformat()

    def save(self) -> None:
        _atomic_write(self.path, dict(sorted(self.records.items())))


class DeferredStore:
    """state/deferred.json: jobs found but not enriched yet (detail request capped or blocked).

    They are merged back into the next run's fetched jobs, so nothing is sent without a description
    just because LinkedIn throttled us.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.records: dict[str, dict] = {}

    def load(self) -> None:
        self.records = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}

    def add(self, job: Job, attempts: int, now: datetime | None = None) -> None:
        prev = self.records.get(job.uid, {})
        self.records[job.uid] = {"job": job.to_dict(), "attempts": attempts,
                                 "first": prev.get("first") or _now(now).isoformat()}

    def pop_all(self) -> list[tuple[Job, int]]:
        out = [(Job.from_dict(r["job"]), int(r.get("attempts", 0))) for r in self.records.values()]
        self.records = {}
        return out

    def save(self) -> None:
        _atomic_write(self.path, dict(sorted(self.records.items())))
