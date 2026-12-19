"""Workable public job search (jobs.workable.com). No login; first page only."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import httpx

from jobhunter.models import Job, SourceBlocked
from jobhunter.sources.ats_apis import html_to_text, parse_dt

log = logging.getLogger(__name__)
API = "https://jobs.workable.com/api/v1/jobs"


class WorkableSearchSource:
    name = "workable"

    def __init__(self, settings: dict, now: datetime | None = None):
        s = settings.get("search", {})
        self.keywords: list[str] = s.get("keywords", [])
        self.location: str = s.get("linkedin", {}).get("location", "Egypt")
        own = (settings.get("search", {}).get("workable", {}) or {}).get("max_age_hours")
        self.max_age = timedelta(hours=own or settings.get("max_age_hours", 24))
        self._now = now

    def fetch(self, client: httpx.Client) -> list[Job]:
        now = self._now or datetime.now(timezone.utc)
        seen: dict[str, Job] = {}
        for kw in self.keywords:
            try:
                r = client.get(API, params={"query": kw, "location": self.location})
            except httpx.HTTPError as e:
                log.warning("workable search %r failed: %s", kw, e)
                continue
            if r.status_code in (403, 429):
                raise SourceBlocked(f"workable search HTTP {r.status_code}")
            if r.status_code != 200:
                log.warning("workable search %r HTTP %s", kw, r.status_code)
                continue
            for raw in r.json().get("jobs", []):
                job = self._parse(raw)
                if not job or job.source_id in seen:
                    continue
                if job.posted_at is None or now - job.posted_at > self.max_age:
                    continue
                seen[job.source_id] = job
        return list(seen.values())

    @staticmethod
    def _parse(raw: dict) -> Job | None:
        if not raw.get("id") or not raw.get("title"):
            return None
        loc = raw.get("location") or {}
        location = ", ".join(p for p in (loc.get("city"), loc.get("countryName")) if p)
        parts = [raw.get("description"), raw.get("requirementsSection"), raw.get("benefitsSection")]
        remote = raw.get("workplace") == "remote" or "TELECOMMUTE" in (raw.get("locations") or [])
        return Job(
            source="workable",
            source_id=str(raw["id"]),
            url=raw.get("url", ""),
            title=raw["title"].strip(),
            company=(raw.get("company") or {}).get("title", ""),
            location=location,
            description=html_to_text("\n".join(p for p in parts if p)),
            posted_at=parse_dt(raw.get("created")),
            remote=remote or None,
        )

    def enrich(self, client: httpx.Client, job: Job) -> Job:
        """Search results already carry the description; nothing to fetch."""
        return job
