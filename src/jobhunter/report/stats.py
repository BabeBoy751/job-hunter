"""Compact weekly-stats store (state/weekly_stats.json) feeding the market report."""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jobhunter.models import Job
from jobhunter.tailoring.skills import find_skills

KEEP_DAYS = 56


def load(path: Path) -> list[dict]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _write(path: Path, entries: list[dict]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(entries, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def record(jobs: list[Job], path: Path, now: datetime | None = None) -> None:
    """Append one compact entry per classified job (dedup by uid), prune > 56 days, atomic write."""
    now = now or datetime.now(timezone.utc)
    today = now.date()
    entries = load(path)
    seen = {e.get("uid") for e in entries}
    for j in jobs:
        if j.track is None or j.uid in seen:
            continue
        seen.add(j.uid)
        entries.append({
            "d": today.isoformat(), "uid": j.uid, "title": j.title, "company": j.company,
            "city": j.city, "level": j.level, "track": j.track,
            "skills": find_skills(f"{j.title}\n{j.description}"),
        })
    cutoff = (today - timedelta(days=KEEP_DAYS)).isoformat()
    _write(path, [e for e in entries if e.get("d", "") >= cutoff])
