"""The hunt pipeline: pending CVs -> sources -> dedup -> enrich -> filter -> tailor -> mail -> state.

Every dependency (sources, LLM, tailor, send, clock) is injectable so tests run end to end with fakes.
State is saved after every send: a crash mid-run must never cause a resend.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import httpx

from jobhunter import config
from jobhunter.filters import classify
from jobhunter.filters.role_match import is_relevant
from jobhunter.mail import sender
from jobhunter.mail.composer import build_subject, compose_cv_followup, compose_job_email
from jobhunter.models import Job, LLMUnavailable, SourceBlocked, TailoredCV, normalize_text
from jobhunter.report import stats
from jobhunter.state import DeferredStore, PendingStore, SeenStore, SentStore, SourceRuns, _atomic_write, _read, dedupe_batch
from jobhunter.tailoring.llm import LLM

log = logging.getLogger("jobhunter")

BASE_CVS = {"flutter": "private/cv_flutter.docx", "se": "private/cv_se.docx"}
TRACK_ORDER = {"flutter": 0, "se": 1, "gap": 2}
RUNS_KEEP = 200
SEEN_DAYS = 3
SENT_DAYS = 90
# a job is tailored only when it has a real description to tailor against
MIN_DESCRIPTION_CHARS = 200
# deferred (not yet enriched) jobs are sent title-only after this many runs or this age
DEFER_MAX_RUNS = 6
DEFER_MAX_AGE_HOURS = 20
DEFAULT_ENRICH_CAP = {"linkedin": 6}


def has_description(job: Job) -> bool:
    return len((job.description or "").strip()) >= MIN_DESCRIPTION_CHARS

Tailor = Callable[[Job, Path, Path, LLM], TailoredCV]
Send = Callable[..., str]


# ---------------------------------------------------------------- sources
def build_sources(settings: dict, llm: LLM, state_dir: Path, *, include_careers_html: bool = True) -> list:
    from jobhunter.sources.ats_apis import ATSSource
    from jobhunter.sources.careers_html import CareersHtmlSource
    from jobhunter.sources.linkedin import LinkedInSource
    from jobhunter.sources.workable_search import WorkableSearchSource

    search = settings.get("search", {}) or {}
    out: list = []
    if (search.get("linkedin") or {}).get("enabled", True):
        out.append(LinkedInSource(settings))
    if (search.get("workable") or {}).get("enabled", True):
        out.append(WorkableSearchSource(settings))
    if (search.get("careers") or {}).get("enabled", True):
        companies = config.load_companies(settings)
        ats_age = ((settings.get("search", {}) or {}).get("ats", {}) or {}).get("max_age_hours")
        out.append(ATSSource(companies, max_age_hours=int(ats_age or settings.get("max_age_hours", 24))))
        if include_careers_html:
            out.append(CareersHtmlSource(companies, llm, state_dir / "careers"))
    return out


DEFAULT_INTERVALS = {"linkedin": 0, "workable": 0, "ats": 180, "careers": 180}
DEFAULT_BACKOFF = 60


def source_interval(settings: dict, name: str) -> int:
    """Minutes between fetches of a source: search.<name>.interval_minutes (0 = every run)."""
    cfg = (settings.get("search", {}) or {}).get(name) or {}
    return int(cfg.get("interval_minutes", DEFAULT_INTERVALS.get(name, 0)))


def fetch_all(sources: list, client: httpx.Client, *, runs: SourceRuns | None = None,
              settings: dict | None = None, now: datetime | None = None) -> tuple[list[Job], dict[str, dict]]:
    """Fetch every source; a blocked or broken source is logged and the others continue.

    With `runs`, sources inside their interval or 429 backoff are skipped, and a block starts a backoff.
    """
    settings = settings or {}
    backoff = int((settings.get("search", {}) or {}).get("blocked_backoff_minutes", DEFAULT_BACKOFF))
    jobs: list[Job] = []
    report: dict[str, dict] = {}
    for src in sources:
        name = getattr(src, "name", type(src).__name__)
        rec = report.setdefault(name, {"fetched": 0, "blocked": 0, "errors": 0})
        if runs is not None and (why := runs.skip_reason(name, source_interval(settings, name), now)):
            log.info("source %s skipped (%s)", name, why)
            rec["skipped"] = why
            continue
        try:
            got = src.fetch(client)
        except SourceBlocked as e:
            log.warning("source %s blocked: %s", name, e)
            rec["blocked"] += 1
            if runs is not None:
                runs.mark_blocked(name, backoff, now)
            continue
        except Exception:  # noqa: BLE001 - one source must never kill the run
            log.exception("source %s failed", name)
            rec["errors"] += 1
            continue
        rec["fetched"] += len(got)
        log.info("source %s: %d jobs", name, len(got))
        jobs.extend(got)
        if runs is not None:
            runs.mark_run(name, now)
            if getattr(src, "blocked", False):  # partial block (e.g. one ATS host said 429)
                rec["blocked"] += 1
                runs.mark_blocked(name, backoff, now)
    return jobs, report


# ---------------------------------------------------------------- helpers
def match_company(job: Job, companies: list[dict]) -> dict | None:
    """Match by normalized name; 'Objects (objects.ws)' also matches 'Objects'."""
    target = normalize_text(job.company)
    if not target:
        return None
    for c in companies:
        name = str(c.get("name") or "")
        if target in (normalize_text(name), normalize_text(name.split("(")[0])):
            return c
    return None


def _ts(job: Job) -> float:
    if job.posted_at is None:
        return float("-inf")
    dt = job.posted_at if job.posted_at.tzinfo else job.posted_at.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def order_jobs(jobs: list[Job]) -> list[Job]:
    """flutter, se, gap; newest first inside each track."""
    return sorted(jobs, key=lambda j: (TRACK_ORDER.get(j.track or "gap", 3), -_ts(j)))


def append_run(path: Path, entry: dict) -> None:
    runs = _read(path, [])
    runs = list(runs) if isinstance(runs, list) else []
    runs.append(entry)
    _atomic_write(path, runs[-RUNS_KEEP:])


# ---------------------------------------------------------------- the run
@dataclass
class Hunt:
    settings: dict
    root: Path
    llm: LLM
    tailor: Tailor
    send: Send = sender.send
    now: datetime | None = None
    companies: list[dict] = field(default_factory=list)
    client: httpx.Client | None = None
    llm_down: bool = False
    enrich_blocked: set = field(default_factory=set)
    cvs_left: int = 0
    runs: SourceRuns | None = None
    defer_attempts: dict = field(default_factory=dict)
    cv_made: int = 0
    cv_llm_failed: int = 0
    cv_other_failed: int = 0

    def __post_init__(self) -> None:
        self.state_dir = self.root / "state"
        self.cv_dir = self.root / "out" / "cv"
        t = self.settings.get("tailoring", {}) or {}
        self.cvs_left = int(t.get("max_cvs_per_run", 8))
        self.max_attempts = int(t.get("pending_max_attempts", 5))
        self.prefix = (self.settings.get("mail", {}) or {}).get("subject_prefix", "[JobHunter]")
        self.from_addr, self.to_addr = sender.addresses()
        self.sent = SentStore(self.state_dir / "sent.json")
        self.pending = PendingStore(self.state_dir / "pending.json")
        self.seen = SeenStore(self.state_dir / "seen.json")
        self.deferred = DeferredStore(self.state_dir / "deferred.json")
        for s in (self.sent, self.pending, self.seen, self.deferred):
            s.load()
        self.sent.prune(SENT_DAYS, now=self.now)
        self.seen.prune(SEEN_DAYS, now=self.now)

    def save(self) -> None:
        self.sent.save()
        self.pending.save()
        self.seen.save()
        self.deferred.save()

    def take_deferred(self) -> list[Job]:
        jobs = []
        for job, attempts in self.deferred.pop_all():
            self.defer_attempts[job.uid] = attempts
            jobs.append(job)
        return jobs

    def _enrich_cap(self, name: str) -> int | None:
        cfg = ((self.settings.get("search", {}) or {}).get(name, {}) or {})
        cap = cfg.get("enrich_max_per_run", DEFAULT_ENRICH_CAP.get(name))
        return None if cap is None else int(cap)

    def _give_up_waiting(self, job: Job) -> bool:
        if self.defer_attempts.get(job.uid, 0) >= DEFER_MAX_RUNS:
            return True
        if job.posted_at is not None:
            now = self.now or datetime.now(timezone.utc)
            posted = job.posted_at if job.posted_at.tzinfo else job.posted_at.replace(tzinfo=timezone.utc)
            return (now - posted).total_seconds() > DEFER_MAX_AGE_HOURS * 3600
        return False

    # -- tailoring ------------------------------------------------------
    def _tailor(self, job: Job) -> TailoredCV:
        """Raises LLMUnavailable (CV goes pending) or any other error (send without CV)."""
        if self.llm_down:
            raise LLMUnavailable("LLM already failed earlier in this run")
        base = self.root / BASE_CVS[job.track or "se"]
        try:
            return self.tailor(job, base, self.cv_dir, self.llm)
        except LLMUnavailable:
            self.llm_down = True
            raise

    # -- step 3: pending CVs --------------------------------------------
    def retry_pending(self) -> int:
        done = 0
        for job, mid, attempts in self.pending.items():
            if attempts >= self.max_attempts:
                log.warning("pending CV for %s gave up after %d attempts", job.uid, attempts)
                self.pending.remove(job.uid)
                self.pending.save()
                continue
            if not has_description(job):  # nothing to tailor against
                log.info("pending CV for %s dropped: no description", job.uid)
                self.pending.remove(job.uid)
                self.pending.save()
                continue
            if self.cvs_left <= 0 or self.llm_down:
                continue
            self.cvs_left -= 1
            try:
                cv = self._tailor(job)
            except LLMUnavailable as e:
                log.warning("pending CV for %s: LLM unavailable (%s)", job.uid, e)
                self.cv_llm_failed += 1
                self.pending.bump(job.uid)
                self.pending.save()
                continue
            except Exception:  # noqa: BLE001
                log.exception("pending CV for %s failed", job.uid)
                self.cv_other_failed += 1
                self.pending.bump(job.uid)
                self.pending.save()
                continue
            self.cv_made += 1
            subject = build_subject(job, cv_pending=True, prefix=self.prefix)
            msg = compose_cv_followup(job, cv, original_message_id=mid, original_subject=subject,
                                      from_addr=self.from_addr, to_addr=self.to_addr)
            self.send(msg)
            self.pending.remove(job.uid)
            self.pending.save()
            done += 1
        return done

    # -- steps 5-7 -------------------------------------------------------
    def select_new(self, jobs: list[Job]) -> list[Job]:
        new: list[Job] = []
        touched = False
        for job in dedupe_batch(jobs):
            rec = self.sent.find(job)
            if rec is not None:
                if rec.get("uid") != job.uid:
                    before = list(rec.get("urls", []))
                    self.sent.add_url(job)
                    touched |= rec.get("urls", []) != before
                continue
            if job.uid in self.seen:
                continue
            new.append(job)
        if touched:
            self.sent.save()
        return new

    def enrich(self, jobs: list[Job], sources: list) -> list[Job]:
        """Fill descriptions. Jobs we can't enrich now (cap reached / source throttled) are deferred
        to the next run instead of being sent without a description, unless they waited too long."""
        by_name = {getattr(s, "name", ""): s for s in sources}
        blocked: set[str] = set()
        if self.runs is not None:  # a source still in its 429 backoff: don't even try
            blocked |= {n for n in by_name if self.runs.skip_reason(n, 0, self.now)}
        used: dict[str, int] = {}
        out: list[Job] = []
        for job in jobs:
            if not is_relevant(job):  # title alone rules it out: don't spend a request on it
                self.seen.add(job.uid, now=self.now)
                continue
            name = job.source.split(":")[0]
            src = by_name.get(name)
            was_deferred = job.uid in self.defer_attempts
            if has_description(job) or (src is None and not was_deferred) \
                    or (src is not None and not hasattr(src, "enrich")):
                out.append(job)
                continue
            cap = self._enrich_cap(name)
            # a deferred job whose source isn't running this time waits like a blocked one
            if src is None or name in blocked or (cap is not None and used.get(name, 0) >= cap):
                if self._give_up_waiting(job):
                    log.info("enrich %s: giving up waiting for %s, sending title-only", name, job.uid)
                    out.append(job)
                else:
                    self.deferred.add(job, self.defer_attempts.get(job.uid, 0) + 1, now=self.now)
                continue
            used[name] = used.get(name, 0) + 1
            try:
                job = src.enrich(self.client, job) or job
            except SourceBlocked as e:
                log.warning("enrich %s blocked (%s); deferring the rest", name, e)
                blocked.add(name)
                self.enrich_blocked.add(name)
                self.deferred.add(job, self.defer_attempts.get(job.uid, 0) + 1, now=self.now)
                continue
            except Exception:  # noqa: BLE001
                log.exception("enrich %s failed for %s", name, job.uid)
            out.append(job)
        self.deferred.save()
        return out

    def filter(self, jobs: list[Job]) -> list[Job]:
        kept: list[Job] = []
        for job in jobs:
            if classify(job, self.settings) is None:
                self.seen.add(job.uid, now=self.now)
            else:
                kept.append(job)
        self.seen.save()
        return kept

    # -- steps 8-10 ------------------------------------------------------
    def deliver(self, job: Job) -> bool:
        """Tailor (maybe), compose, send, record. Returns True if the CV went pending."""
        cv, pending = None, False
        if job.wants_cv and not has_description(job):
            log.info("no description for %s: sending without CV", job.uid)
        elif job.wants_cv:
            if self.cvs_left <= 0:
                pending = True
            else:
                self.cvs_left -= 1
                try:
                    cv = self._tailor(job)
                    self.cv_made += 1
                except LLMUnavailable as e:
                    log.warning("CV for %s pending: %s", job.uid, e)
                    self.cv_llm_failed += 1
                    pending = True
                except Exception:  # noqa: BLE001
                    log.exception("tailoring failed for %s; sending without CV", job.uid)
                    self.cv_other_failed += 1
        company = match_company(job, self.companies)
        msg = compose_job_email(job, cv, company, cv_pending=pending, from_addr=self.from_addr,
                                to_addr=self.to_addr, prefix=self.prefix)
        mid = self.send(msg)
        self.sent.mark_sent(job, mid, now=self.now)
        if pending:
            self.pending.add(job, mid, now=self.now)
        self.save()
        return pending


def run_hunt(settings: dict, *, root: Path, llm: LLM, tailor: Tailor, sources: list | None = None,
             send: Send = sender.send, client: httpx.Client | None = None, now: datetime | None = None,
             force: bool = False, limit: int | None = None) -> dict | None:
    """One hunt run. Returns the run summary, or None when skipped (outside active hours)."""
    if not force and not config.in_active_hours(settings, now):
        log.info("outside active hours; nothing to do")
        return None
    root = Path(root)
    companies = config.load_companies(settings)
    hunt = Hunt(settings, root, llm, tailor, send=send, now=now, companies=companies)
    summary: dict = {"time": (now or config.cairo_now()).isoformat(timespec="seconds"),
                     "sources": {}, "new": 0, "kept": 0, "sent": 0, "pending": 0,
                     "followups": 0, "errors": [], "cv_made": 0, "cv_llm_failed": 0,
                     "cv_other_failed": 0, "deferred": 0, "failed_companies": []}
    own_client = client is None
    client = client or _make_client()
    hunt.client = client
    try:
        try:
            summary["followups"] = hunt.retry_pending()
        except Exception as e:  # noqa: BLE001 - SMTP down etc.; new jobs still get a chance
            log.exception("pending retry failed")
            summary["errors"].append(f"pending: {e}")
        if sources is None:
            sources = build_sources(settings, llm, hunt.state_dir)
        runs = SourceRuns(hunt.state_dir / "source_runs.json")
        runs.load()
        jobs, summary["sources"] = fetch_all(sources, client, runs=runs, settings=settings, now=now)
        runs.save()
        summary["failed_companies"] = sorted({c for s in sources for c in getattr(s, "failed", [])})
        hunt.runs = runs
        new = hunt.select_new(jobs + hunt.take_deferred())
        if limit is not None:
            new = new[:limit]
        summary["new"] = len(new)
        kept = hunt.filter(hunt.enrich(new, sources))
        if hunt.enrich_blocked:
            backoff = int((settings.get("search", {}) or {}).get("blocked_backoff_minutes", DEFAULT_BACKOFF))
            for name in hunt.enrich_blocked:
                runs.mark_blocked(name, backoff, now)
                summary["sources"].setdefault(name, {"fetched": 0, "blocked": 0, "errors": 0})["blocked"] += 1
            runs.save()
        summary["kept"] = len(kept)
        stats.record(kept, hunt.state_dir / "weekly_stats.json", now=now)
        for job in order_jobs(kept):
            try:
                summary["pending"] += hunt.deliver(job)
                summary["sent"] += 1
            except Exception as e:  # noqa: BLE001 - most likely SMTP; stop, retry next run
                log.exception("sending %s failed; stopping this run", job.uid)
                summary["errors"].append(f"send: {e}")
                break
    finally:
        hunt.save()
        summary["pending_queue"] = len(hunt.pending.records)
        summary["cv_made"], summary["cv_llm_failed"] = hunt.cv_made, hunt.cv_llm_failed
        summary["cv_other_failed"] = hunt.cv_other_failed
        summary["deferred"] = len(hunt.deferred.records)
        append_run(hunt.state_dir / "runs.json", summary)
        if own_client:
            client.close()
    _check_alerts(hunt, send, now)
    return summary


def _check_alerts(hunt: Hunt, send: Send, now: datetime | None) -> None:
    """Instant alerts (LinkedIn down, LLM down, ...). Must never crash or fail the run."""
    try:
        from jobhunter.report.alerts import run_alerts
        run_alerts(hunt.state_dir, send, hunt.from_addr, hunt.to_addr, now or datetime.now(timezone.utc))
    except Exception:  # noqa: BLE001
        log.exception("alert check failed")


def _make_client() -> httpx.Client:
    from jobhunter.sources.base import make_client
    return make_client()


def format_summary(summary: dict) -> str:
    src = ", ".join(
        f"{n}={r['fetched']}" + (" BLOCKED" if r["blocked"] else "") + (" ERROR" if r["errors"] else "")
        + (f" skipped:{r['skipped']}" if r.get("skipped") else "")
        for n, r in summary["sources"].items())
    line = (f"run {summary['time']}: sources[{src}] new={summary['new']} kept={summary['kept']} "
            f"sent={summary['sent']} cv_pending={summary['pending']} followups={summary['followups']} "
            f"queue={summary.get('pending_queue', 0)}")
    if summary["errors"]:
        line += " errors=" + json.dumps(summary["errors"], ensure_ascii=False)
    return line
