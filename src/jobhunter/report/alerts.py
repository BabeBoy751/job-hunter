"""Instant alert emails when something is clearly broken (not waiting for the weekly report).

check_alerts() is pure; run_alerts() glues it to state/runs.json, state/alerts.json and the mailer.
Each alert key is emailed at most once per 24h.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from typing import Callable

from jobhunter.report.health import parse_time, recent
from jobhunter.state import _atomic_write, _read

log = logging.getLogger("jobhunter")

DEDUP_HOURS = 24
LINKEDIN_HOURS, LINKEDIN_MIN_RUNS = 12, 8
LLM_HOURS, LLM_MIN_RUNS = 6, 3
NO_JOBS_HOURS, NO_JOBS_MIN_RUNS = 48, 20
SEND_ERROR_RUNS = 3


@dataclass
class Alert:
    key: str
    subject: str
    html: str
    text: str


def _alert(key: str, title: str, happened: str, cause: str, todo: str) -> Alert:
    text = f"{title}\n\nWhat happened: {happened}\nLikely cause: {cause}\nWhat to do: {todo}\n"
    rows = "".join(f'<p style="margin:8px 0"><b>{k}:</b> {escape(v)}</p>'
                   for k, v in (("What happened", happened), ("Likely cause", cause), ("What to do", todo)))
    html = (f'<div style="font-family:Arial,sans-serif;max-width:560px;color:#222">'
            f'<h2 style="margin:0 0 8px;color:#d64545">{escape(title)}</h2>{rows}</div>')
    return Alert(key, f"[JobHunter] ALERT: {title}", html, text)


def _linkedin(runs: list[dict], now: datetime) -> Alert | None:
    rs = recent(runs, now, timedelta(hours=LINKEDIN_HOURS))
    if len(rs) < LINKEDIN_MIN_RUNS:
        return None
    for r in rs:
        li = (r.get("sources") or {}).get("linkedin")
        if not li or int(li.get("fetched") or 0) or not (li.get("blocked") or li.get("skipped") == "backoff"):
            return None
    return _alert("linkedin_down", "LinkedIn returned nothing",
                  f"In the last {LINKEDIN_HOURS}h LinkedIn fetched 0 jobs in all {len(rs)} runs and was blocked or in backoff.",
                  "LinkedIn is blocking GitHub's IPs.",
                  "It usually recovers by itself. If it lasts more than 2 days, tell Claude.")


def _llm(runs: list[dict], now: datetime) -> Alert | None:
    rs = recent(runs, now, timedelta(hours=LLM_HOURS))
    tried = [r for r in rs if sum(int(r.get(k) or 0) for k in ("cv_made", "cv_llm_failed", "cv_other_failed"))]
    failing = [r for r in tried if int(r.get("cv_llm_failed") or 0) and not int(r.get("cv_made") or 0)]
    if len(failing) < LLM_MIN_RUNS or len(failing) != len(tried):
        return None
    return _alert("llm_down", "CV tailoring LLM is failing",
                  f"In the last {LLM_HOURS}h, {len(failing)} runs had LLM failures and no CV was made; "
                  "CVs are piling up as pending.",
                  "Groq/Gemini quota exhausted, or an API key expired.",
                  "Check the Groq/Gemini quota or keys in GitHub Secrets. Pending CVs are retried automatically.")


def _no_jobs(runs: list[dict], now: datetime) -> Alert | None:
    rs = recent(runs, now, timedelta(hours=NO_JOBS_HOURS))
    if len(rs) < NO_JOBS_MIN_RUNS or sum(int(r.get("new") or 0) for r in rs):
        return None
    return _alert("no_jobs", "No new jobs for 2 days",
                  f"{len(rs)} runs in the last {NO_JOBS_HOURS}h found 0 new jobs.",
                  "Sources are blocked or broken, or the filters/search settings are too strict.",
                  "Run `python -m jobhunter.main check-sources` and look at the latest Actions logs; tell Claude if unclear.")


def _send_errors(runs: list[dict], now: datetime) -> Alert | None:
    last = sorted(runs, key=lambda r: str(r.get("time")))[-SEND_ERROR_RUNS:]
    if len(last) < SEND_ERROR_RUNS or not all(
            any(str(e).startswith("send:") for e in r.get("errors") or []) for r in last):
        return None
    return _alert("send_errors", "Emails are failing to send",
                  f"The last {SEND_ERROR_RUNS} runs all ended with a send error; new jobs are not reaching you.",
                  "SMTP problem: Gmail app password revoked or expired, or Gmail is rate limiting.",
                  "Check GMAIL_USER / GMAIL_APP_PASSWORD in GitHub Secrets and create a new app password if needed. "
                  "(This alert itself may not arrive.)")


RULES = (_linkedin, _llm, _no_jobs, _send_errors)


def check_alerts(runs: list[dict], now: datetime, alerts_state: dict) -> list[Alert]:
    """Alerts that fire now and were not already sent in the last 24h. Pure."""
    out = []
    for rule in RULES:
        a = rule(runs, now)
        if a is None:
            continue
        last = parse_time((alerts_state or {}).get(a.key))
        if last is not None and now - last < timedelta(hours=DEDUP_HOURS):
            continue
        out.append(a)
    return out


def run_alerts(state_dir: Path, send: Callable, from_addr: str, to_addr: str, now: datetime) -> list[str]:
    """Check, email and record alerts. Returns the keys sent. Send failures are logged, never raised."""
    from jobhunter.mail.composer import compose_report

    runs = _read(state_dir / "runs.json", [])
    state = _read(state_dir / "alerts.json", {})
    state = state if isinstance(state, dict) else {}
    sent = []
    for a in check_alerts(runs if isinstance(runs, list) else [], now, state):
        try:
            send(compose_report(a.subject, a.html, a.text, from_addr=from_addr, to_addr=to_addr))
        except Exception:  # noqa: BLE001 - e.g. the SMTP outage we are alerting about
            log.exception("alert %s could not be sent", a.key)
            continue
        state[a.key] = now.isoformat(timespec="seconds")
        sent.append(a.key)
    if sent:
        _atomic_write(state_dir / "alerts.json", state)
    return sent
