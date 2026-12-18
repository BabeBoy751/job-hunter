"""Weekly health section: is the bot actually running, are sources/LLM/SMTP OK, which URLs are dead.

Reads state/runs.json entries; keys added later (cv_*, deferred, failed_companies) may be missing
in older entries and count as 0 / [].
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from html import escape

EXPECTED_RUNS_PER_DAY = 32
LOW_RUNS_PER_DAY = 24
MIN_SOURCE_SUCCESS = 0.5
QUEUE_GROWTH_WARN = 5
COMPANY_FAIL_RATE = 0.5
COMPANY_MIN_CHECKS = 4
TOP_COMPANIES = 10
OK, BAD = "#2e9e5b", "#d64545"


def parse_time(s) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(s))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def recent(runs: list[dict], now: datetime, delta: timedelta) -> list[dict]:
    """Runs whose time is within `delta` before now, oldest first."""
    out = []
    for r in runs:
        t = parse_time(r.get("time"))
        if t is not None and now - delta <= t <= now:
            out.append(r)
    return sorted(out, key=lambda r: str(r["time"]))


def _sum(runs: list[dict], key: str) -> int:
    return sum(int(r.get(key) or 0) for r in runs)


def _per_day(runs: list[dict], now: datetime, first_day=None) -> list[tuple[str, int, bool]]:
    counts = Counter(str(parse_time(r["time"]).date()) for r in runs)
    today = now.date()
    days = [today - timedelta(days=i) for i in range(6, -1, -1)]
    # never flag today (still in progress) or the first day / days before the bot existed
    def low(d) -> bool:
        started = first_day is not None and d > first_day
        return started and d < today and counts.get(str(d), 0) < LOW_RUNS_PER_DAY
    return [(str(d), counts.get(str(d), 0), low(d)) for d in days]


def _per_source(runs: list[dict]) -> list[dict]:
    agg: dict[str, dict] = defaultdict(lambda: {"attempted": 0, "ok": 0, "blocked": 0, "backoff": 0, "fetched": 0})
    for r in runs:
        for name, rec in (r.get("sources") or {}).items():
            a = agg[name]
            a["fetched"] += int(rec.get("fetched") or 0)
            if rec.get("skipped") == "backoff":
                a["backoff"] += 1
            if rec.get("skipped"):
                continue
            a["attempted"] += 1
            a["blocked"] += int(rec.get("blocked") or 0)
            # fetched something = worked (a later 429 on job details is a partial block, not a failure)
            if int(rec.get("fetched") or 0) > 0 or (not rec.get("blocked") and not rec.get("errors")):
                a["ok"] += 1
    return [{"name": n, **a, "rate": a["ok"] / a["attempted"] if a["attempted"] else None}
            for n, a in sorted(agg.items())]


def _bad_companies(runs: list[dict]) -> list[tuple[str, int, int]]:
    fails: Counter = Counter()
    for r in runs:
        fails.update(set(r.get("failed_companies") or []))
    checks = sum(1 for r in runs if "failed_companies" in r)
    if not checks:
        return []
    rows = [(c, n, checks) for c, n in fails.items() if n / checks >= COMPANY_FAIL_RATE and n >= COMPANY_MIN_CHECKS]
    return sorted(rows, key=lambda x: (-x[1], x[0]))[:TOP_COMPANIES]


def _reasons(days, sources, queue, cv, send_errors, bad) -> list[str]:
    out = []
    low = [d for d, _, flag in days if flag]
    if low:
        out.append(f"{len(low)} day(s) with fewer than {LOW_RUNS_PER_DAY} runs - cron-job.org or the token may be failing")
    out += [f"{s['name']} succeeded in only {s['rate']:.0%} of {s['attempted']} attempts"
            for s in sources if s["rate"] is not None and s["rate"] < MIN_SOURCE_SUCCESS]
    if queue[1] - queue[0] >= QUEUE_GROWTH_WARN:
        out.append(f"pending CV queue grew from {queue[0]} to {queue[1]}")
    if cv[1] and not cv[0]:
        out.append("the LLM failed every CV attempt this week - check Groq/Gemini keys or quota")
    if send_errors:
        out.append(f"{send_errors} run(s) had email send errors")
    if bad:
        out.append(f"{len(bad)} compan{'y' if len(bad) == 1 else 'ies'} failing most checks - fix or remove the URL")
    return out


def build_health(runs: list[dict], now: datetime) -> tuple[str, str]:
    """(html, text) health section for the last 7 days."""
    rs = recent(runs, now, timedelta(days=7))
    times = [t for t in (parse_time(r.get("time")) for r in runs) if t is not None]
    first_day = min(times).date() if times else None
    days, sources, bad = _per_day(rs, now, first_day), _per_source(rs), _bad_companies(rs)
    queue = (int(rs[0].get("pending_queue") or 0), int(rs[-1].get("pending_queue") or 0)) if rs else (0, 0)
    cv = (_sum(rs, "cv_made"), _sum(rs, "cv_llm_failed"), _sum(rs, "cv_other_failed"))
    send_errors = sum(1 for r in rs if any(str(e).startswith("send:") for e in r.get("errors") or []))
    deferred = (int(rs[0].get("deferred") or 0), int(rs[-1].get("deferred") or 0)) if rs else (0, 0)
    reasons = _reasons(days, sources, queue, cv, send_errors, bad)
    if not rs:
        reasons = ["no runs recorded in the last 7 days - the bot is not running"]
    status = "⚠️ needs attention" if reasons else "✅ healthy"

    t = ["== Health (last 7 days) ==", f"Status: {status}"] + [f"  - {x}" for x in reasons]
    t += ["", f"Runs per day (expected {EXPECTED_RUNS_PER_DAY}):"]
    t += [f"  {d}: {n}{'  <-- LOW' if flag else ''}" for d, n, flag in days]
    t += ["", "Sources (attempted / success / blocked / backoff-skipped / jobs fetched):"]
    t += [f"  {s['name']}: {s['attempted']} / " + (f"{s['rate']:.0%}" if s["rate"] is not None else "-")
          + f" / {s['blocked']} / {s['backoff']} / {s['fetched']}" for s in sources]
    t += ["", f"CVs: made {cv[0]}, LLM-failed {cv[1]}, other-failed {cv[2]}",
          f"Pending queue: {queue[0]} -> {queue[1]}" + (" (growing)" if queue[1] > queue[0] else ""),
          f"Deferred jobs: {deferred[0]} -> {deferred[1]}", f"Send errors: {send_errors}"]
    if bad:
        t += ["", "Companies failing >= 50% of checks (fix or remove the URL):"]
        t += [f"  {c}: {n}/{m}" for c, n, m in bad]

    color = BAD if reasons else OK
    td = 'style="padding:3px 10px;border-bottom:1px solid #eee"'
    h = ['<div style="font-family:Arial,sans-serif;max-width:640px;color:#222;margin-top:28px;'
         'border-top:2px solid #ddd;padding-top:12px">',
         '<h2 style="margin:0 0 6px">Health (last 7 days)</h2>',
         f'<p style="margin:0 0 6px;font-weight:bold;color:{color}">Status: {escape(status)}</p>']
    if reasons:
        h.append('<ul style="margin:0 0 10px">' + "".join(f"<li>{escape(x)}</li>" for x in reasons) + "</ul>")
    h.append(f'<h3 style="margin:14px 0 4px">Runs per day (expected {EXPECTED_RUNS_PER_DAY})</h3>'
             '<table style="border-collapse:collapse;font-size:14px">')
    for d, n, flag in days:
        bg = "background:#fde8e8;color:#a12;" if flag else ""
        st = f'style="{bg}padding:3px 10px;border-bottom:1px solid #eee"'
        h.append(f"<tr><td {st}>{d}</td><td {st}>{n}{' - LOW' if flag else ''}</td></tr>")
    h.append("</table>")
    h.append('<h3 style="margin:14px 0 4px">Sources</h3><table style="border-collapse:collapse;font-size:14px">'
             "<tr>" + "".join(f'<th {td} align="left">{x}</th>' for x in
                              ("Source", "Runs", "Success", "Blocked", "Backoff", "Jobs")) + "</tr>")
    for s in sources:
        rate = f"{s['rate']:.0%}" if s["rate"] is not None else "-"
        cells = (s["name"], s["attempted"], rate, s["blocked"], s["backoff"], s["fetched"])
        h.append("<tr>" + "".join(f"<td {td}>{escape(str(c))}</td>" for c in cells) + "</tr>")
    h.append("</table>")
    h.append(f'<p style="font-size:14px;margin:12px 0 0">CVs: made <b>{cv[0]}</b>, LLM-failed <b>{cv[1]}</b>, '
             f'other-failed <b>{cv[2]}</b><br>Pending queue: {queue[0]} &rarr; {queue[1]}'
             f'{" (growing)" if queue[1] > queue[0] else ""}<br>Deferred jobs: {deferred[0]} &rarr; {deferred[1]}'
             f'<br>Send errors: {send_errors}</p>')
    if bad:
        h.append('<h3 style="margin:14px 0 4px">Failing companies (fix or remove the URL)</h3>'
                 '<ul style="margin:0;font-size:14px">' + "".join(
                     f"<li>{escape(c)} - failed {n} of {m} checks</li>" for c, n, m in bad) + "</ul>")
    h.append("</div>")
    return "".join(h), "\n".join(t)
