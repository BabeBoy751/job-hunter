"""Settings and company-list loading, plus Cairo time helpers."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

CAIRO_TZ_NAME = "Africa/Cairo"


def cairo_tz() -> ZoneInfo:
    # Lazy: on Windows without the tzdata package the lookup fails at import time otherwise.
    return ZoneInfo(CAIRO_TZ_NAME)


def repo_root() -> Path:
    """Repo root: this file is src/jobhunter/config.py, so go up two levels from src/."""
    return Path(__file__).resolve().parents[2]


def load_settings(path: str | Path = "config/settings.yaml") -> dict:
    p = Path(path)
    if not p.is_absolute() and not p.exists():
        p = repo_root() / p
    with p.open(encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_companies(settings: dict) -> list[dict]:
    """Read every companies file listed in settings; missing files are skipped."""
    files = (settings.get("search", {}).get("careers", {}) or {}).get("companies_files", []) or []
    companies: list[dict] = []
    for name in files:
        p = Path(name)
        if not p.is_absolute() and not p.exists():
            p = repo_root() / p
        if not p.is_file():
            continue
        with p.open(encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        companies.extend(data.get("companies") or [])
    return companies


def cairo_now() -> datetime:
    return datetime.now(cairo_tz())


def in_active_hours(settings: dict, now: datetime | None = None) -> bool:
    """True when start <= Cairo hour < end. end == 24 means midnight (end of day)."""
    ah = settings.get("active_hours", {}) or {}
    start = int(ah.get("start", 8))
    end = int(ah.get("end", 24))
    if now is None:
        now = cairo_now()
    elif now.tzinfo is not None:
        now = now.astimezone(cairo_tz())
    hour = now.hour
    return start <= hour < end
