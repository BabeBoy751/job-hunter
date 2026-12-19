"""LinkedIn public guest-jobs source. No login, no cookies; one search request per query group."""
from __future__ import annotations

import random
import re
import time
from datetime import datetime
from typing import Callable
from urllib.parse import urlsplit, urlunsplit

import httpx
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from jobhunter.models import Job, SourceBlocked

BASE = "https://www.linkedin.com/jobs-guest/jobs/api"
SEARCH_URL = f"{BASE}/seeMoreJobPostings/search"
JOB_URL = f"{BASE}/jobPosting/"
BLOCK_STATUSES = {403, 429, 999}
_ID_RE = re.compile(r"(\d{6,})")


def _text(node) -> str:
    return re.sub(r"\s+", " ", node.text(strip=True)) if node is not None else ""


def _check(resp: httpx.Response) -> None:
    final = str(resp.url)
    if resp.status_code in BLOCK_STATUSES:
        raise SourceBlocked(f"linkedin HTTP {resp.status_code}")
    if any(p in final for p in ("/authwall", "/login", "/checkpoint")):
        raise SourceBlocked("linkedin auth wall")
    if resp.status_code >= 400:
        raise SourceBlocked(f"linkedin HTTP {resp.status_code}")
    if "authwall" in resp.text[:2000] or "http-equiv=\"refresh\"" in resp.text[:500]:
        raise SourceBlocked("linkedin challenge page")


def _clean_url(url: str) -> str:
    p = urlsplit(url)
    return urlunsplit((p.scheme, p.netloc, p.path, "", ""))


def _parse_dt(s: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(s) if s else None
    except ValueError:
        return None


class LinkedInSource:
    name = "linkedin"

    def __init__(self, settings: dict, sleep: Callable[[float], None] = time.sleep):
        search = settings["search"]
        li = search.get("linkedin", {})
        self.keywords: list[str] = search["keywords"]
        # each group is one search, so specific roles (Flutter) aren't crowded out of page 1
        self.groups: list[list[str]] = li.get("query_groups") or [self.keywords]
        self.blocked = False  # set when a later group is blocked after earlier groups succeeded
        self.location: str = li.get("location", "Egypt")
        self.geo_id: str = str(li.get("geo_id", ""))
        self._sleep = sleep
        self._enriched = 0
        lo, hi = li.get("enrich_delay_seconds", [4, 6])
        self.delay = (float(lo), float(hi))

    def _query(self, group: list[str] | None = None) -> str:
        return " OR ".join(f'"{k}"' for k in (group or self.keywords))

    def fetch(self, client: httpx.Client) -> list[Job]:
        self.blocked = False
        jobs: dict[str, Job] = {}
        for i, group in enumerate(self.groups):
            if i:
                self._sleep(random.uniform(*self.delay))
            params = {
                "keywords": self._query(group), "location": self.location, "geoId": self.geo_id,
                "f_TPR": "r86400", "sortBy": "DD", "start": 0,
            }
            try:
                resp = client.get(SEARCH_URL, params=params)
                _check(resp)
            except SourceBlocked:
                if not jobs:
                    raise
                self.blocked = True  # keep what the earlier groups found; pipeline starts the backoff
                break
            for job in self._parse_search(resp.text):
                jobs.setdefault(job.source_id, job)
        return list(jobs.values())

    def _parse_search(self, html: str) -> list[Job]:
        jobs: list[Job] = []
        for card in HTMLParser(html).css("div.base-card"):
            urn = card.attributes.get("data-entity-urn") or ""
            link = card.css_first("a.base-card__full-link")
            href = (link.attributes.get("href") if link else "") or ""
            m = re.search(r"jobPosting:(\d+)", urn) or _ID_RE.search(urlsplit(href).path)
            if not m:
                continue
            jid = m.group(1)
            time_el = card.css_first("time")
            jobs.append(Job(
                source=self.name, source_id=jid,
                url=_clean_url(href) if href else f"https://www.linkedin.com/jobs/view/{jid}",
                title=_text(card.css_first("h3.base-search-card__title")),
                company=_text(card.css_first("h4.base-search-card__subtitle")),
                location=_text(card.css_first("span.job-search-card__location")),
                posted_at=_parse_dt(time_el.attributes.get("datetime") if time_el else None),
            ))
        return jobs

    def enrich(self, client: httpx.Client, job: Job) -> Job:
        if self._enriched:
            self._sleep(random.uniform(*self.delay))
        self._enriched += 1
        resp = client.get(f"{JOB_URL}{job.source_id}")
        _check(resp)
        tree = HTMLParser(resp.text)
        body = tree.css_first("div.show-more-less-html__markup")
        desc = ""
        if body is not None:
            for br in body.css("br"):
                br.replace_with("\n")
            for li in body.css("li"):
                li.insert_before("\n- ")
            for blk in body.css("p, ul, strong"):
                blk.insert_after("\n")
            desc = re.sub(r"[ \t]+", " ", body.text(strip=False))
            desc = re.sub(r"\n\s*\n+", "\n\n", desc).strip()
        for item in tree.css("li.description__job-criteria-item"):
            head = _text(item.css_first("h3.description__job-criteria-subheader"))
            if head.lower() == "seniority level":
                val = _text(item.css_first("span.description__job-criteria-text"))
                if val:
                    desc += f"\nSeniority level: {val}"
        job.description = desc.strip()
        loc_el = tree.css_first("span.topcard__flavor--bullet")
        probe = f"{job.title} {job.location} {_text(loc_el)} {desc}".lower()
        if re.search(r"\bremote\b", f"{job.title} {job.location} {_text(loc_el)}".lower()):
            job.remote = True
        elif job.remote is None and re.search(r"\bremote\b", probe):
            job.remote = True
        return job
