"""Company careers via public ATS JSON APIs (Strategy pattern: one parser per ATS)."""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta, timezone
from html import unescape
from typing import Callable

import httpx

from jobhunter.models import Job

log = logging.getLogger(__name__)

_BLOCK = re.compile(r"</?(p|div|br|li|ul|ol|h[1-6]|tr)\b[^>]*>", re.I)


def html_to_text(s: str) -> str:
    if not s:
        return ""
    s = unescape(s)  # some APIs return escaped html
    s = _BLOCK.sub("\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = unescape(s).replace("\xa0", " ")
    return re.sub(r"\n\s*\n+", "\n", re.sub(r"[ \t]+", " ", s)).strip()


def parse_dt(v) -> datetime | None:
    if v in (None, ""):
        return None
    try:
        if isinstance(v, (int, float)):
            return datetime.fromtimestamp(v / 1000, tz=timezone.utc)
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00").replace(" UTC", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _job(ats: str, company: str, sid, url, title, location, desc, posted) -> Job | None:
    if not sid or not title:
        return None
    return Job(source=f"ats:{ats}", source_id=str(sid), url=url or "", title=title.strip(),
               company=company, location=location or "", description=html_to_text(desc or ""),
               posted_at=parse_dt(posted))


# ---- parsers: (data, company_name) -> list[Job] ---------------------------------------
def parse_workable(d, c, slug: str = ""):
    """Workable public careers API v3 (`results`); the legacy widget shape (`jobs`) is still parsed."""
    out = []
    for j in d.get("results", []):
        loc = j.get("location") or {}
        where = ", ".join(p for p in (loc.get("city"), loc.get("country")) if p)
        if j.get("remote") or j.get("workplace") == "remote":
            where = f"{where} (Remote)" if where else "Remote"
        sc = j.get("shortcode")
        url = f"https://apply.workable.com/{slug}/j/{sc}/" if slug and sc else ""
        job = _job("workable", c, sc, url, j.get("title"), where, "", j.get("published"))
        if job is not None and (j.get("remote") or j.get("workplace") == "remote"):
            job.remote = True
        out.append(job)
    for j in d.get("jobs", []):
        loc = ", ".join(p for p in (j.get("city"), j.get("country")) if p)
        out.append(_job("workable", c, j.get("shortcode"), j.get("url"), j.get("title"), loc,
                        j.get("description"), j.get("published_on") or j.get("created_at")))
    return out


def parse_lever(d, c):
    return [_job("lever", c, j.get("id"), j.get("hostedUrl"), j.get("text"),
                 (j.get("categories") or {}).get("location"),
                 j.get("descriptionPlain") or j.get("description"), j.get("createdAt")) for j in d]


def parse_greenhouse(d, c):
    return [_job("greenhouse", c, j.get("id"), j.get("absolute_url"), j.get("title"),
                 (j.get("location") or {}).get("name"), j.get("content"),
                 j.get("first_published") or j.get("updated_at")) for j in d.get("jobs", [])]


def parse_recruitee(d, c):
    return [_job("recruitee", c, j.get("id"), j.get("careers_url"), j.get("title"),
                 j.get("location") or ", ".join(p for p in (j.get("city"), j.get("country")) if p),
                 (j.get("description") or "") + "\n" + (j.get("requirements") or ""),
                 j.get("published_at") or j.get("created_at")) for j in d.get("offers", [])]


def parse_bamboohr(d, c):
    out = []
    for j in d.get("result", []):
        loc = j.get("location") or {}
        out.append(_job("bamboohr", c, j.get("id"), None, j.get("jobOpeningName"),
                        ", ".join(p for p in (loc.get("city"), loc.get("state")) if p), "", None))
    return out


def parse_breezy(d, c):
    out = []
    for j in d:
        loc = j.get("location") or {}
        name = loc.get("name") if isinstance(loc, dict) else loc
        out.append(_job("breezy", c, j.get("id"), j.get("url"), j.get("name"), name,
                        j.get("description"), j.get("published_date")))
    return out


def parse_ashby(d, c):
    out = []
    for j in d.get("jobs", []):
        if j.get("isListed") is False:
            continue
        where = j.get("location") or ""
        sec = [x.get("location") if isinstance(x, dict) else x for x in j.get("secondaryLocations") or []]
        where = "; ".join(p for p in [where, *sec] if p)
        job = _job("ashby", c, j.get("id"), j.get("jobUrl") or j.get("applyUrl"), j.get("title"), where,
                   j.get("descriptionPlain") or j.get("descriptionHtml"), j.get("publishedAt"))
        if job is not None and j.get("isRemote"):
            job.remote = True
        out.append(job)
    return out


def parse_smartrecruiters(d, c):
    """List endpoint only (no description): title, location, release date and the public job URL."""
    out = []
    for j in d.get("content", []):
        loc = j.get("location") or {}
        where = loc.get("fullLocation") or ", ".join(p for p in (loc.get("city"), (loc.get("country") or "").upper()) if p)
        if loc.get("remote"):
            where = f"{where} (Remote)" if where else "Remote"
        cid = (j.get("company") or {}).get("identifier")
        url = f"https://jobs.smartrecruiters.com/{cid}/{j.get('id')}" if cid and j.get("id") else ""
        job = _job("smartrecruiters", c, j.get("id"), url, j.get("name"), where, "", j.get("releasedDate"))
        if job is not None and loc.get("remote"):
            job.remote = True
        out.append(job)
    return out


# ats -> (url template, parser). Add a new ATS by adding one line here.
PARSERS: dict[str, tuple[str, Callable]] = {
    # widget API (has descriptions); 404 -> fall back to the v3 API apply.workable.com itself uses (POST)
    "workable": ("https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true", parse_workable),
    "lever": ("https://api.lever.co/v0/postings/{slug}?mode=json", parse_lever),
    "greenhouse": ("https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true", parse_greenhouse),
    "recruitee": ("https://{slug}.recruitee.com/api/offers/", parse_recruitee),
    "bamboohr": ("https://{slug}.bamboohr.com/careers/list", parse_bamboohr),
    "breezy": ("https://{slug}.breezy.hr/json", parse_breezy),
    "ashby": ("https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=false", parse_ashby),
    # SmartRecruiters company ids are case-sensitive (e.g. "Yassir", "Sanacommerce")
    "smartrecruiters": ("https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100",
                        parse_smartrecruiters),
}
# ats -> (url, JSON body) POSTed when the main endpoint returns 404.
FALLBACKS: dict[str, tuple[str, dict]] = {
    "workable": ("https://apply.workable.com/api/v3/accounts/{slug}/jobs",
                 {"query": "", "location": [], "department": [], "worktype": [], "remote": []}),
}
# zoho / teamtailor: no documented public JSON feed -> skipped with a log line.


class ATSSource:
    name = "ats"

    def __init__(self, companies: list[dict], max_age_hours: int = 24, delay: float = 0.5,
                 sleep: Callable[[float], None] = time.sleep, now: datetime | None = None):
        self.companies = companies
        self.max_age = timedelta(hours=max_age_hours)
        self.delay = delay
        self._sleep = sleep
        self._now = now
        self.blocked_ats: set[str] = set()
        self.failed: list[str] = []

    @property
    def blocked(self) -> bool:
        """True after a fetch in which some ATS answered 403/429 (pipeline backs off)."""
        return bool(self.blocked_ats)

    def fetch(self, client: httpx.Client) -> list[Job]:
        now = self._now or datetime.now(timezone.utc)
        jobs: list[Job] = []
        first = True
        self.blocked_ats = set()
        self.failed = []
        for co in self.companies:
            ats = (co.get("ats") or "").lower()
            slug = co.get("ats_slug")
            if ats in self.blocked_ats:
                continue
            if not slug or ats not in PARSERS:
                if ats in ("zoho", "teamtailor"):
                    log.info("ats: %s has no public JSON feed, skipping %s", ats, co.get("name"))
                continue
            if not first:
                self._sleep(self.delay)
            first = False
            try:
                jobs += self._fetch_company(client, co, ats, slug, now)
            except Exception as e:  # one company must never break the others
                log.warning("ats: %s (%s) failed: %s", co.get("name"), ats, e)
                self.failed.append(str(co.get("name")))
        return jobs

    def _fetch_company(self, client, co, ats, slug, now) -> list[Job]:
        url, parser = PARSERS[ats]
        r = client.get(url.format(slug=slug))
        if r.status_code == 404 and ats in FALLBACKS:
            fb_url, body = FALLBACKS[ats]
            r = client.post(fb_url.format(slug=slug), json=body)
        if r.status_code in (403, 429):
            log.warning("ats: %s HTTP %s, skipping the rest of %s this run", co.get("name"), r.status_code, ats)
            self.blocked_ats.add(ats)
            return []
        r.raise_for_status()
        data = r.json()
        raw = parser(data, co["name"], slug) if ats == "workable" else parser(data, co["name"])
        parsed = [j for j in raw if j]
        for j in parsed:
            if not j.url:
                j.url = co.get("careers_url", "")
        # keep recent jobs; jobs without any date are kept (dedup prevents resends)
        return [j for j in parsed if j.posted_at is None or now - j.posted_at <= self.max_age]
