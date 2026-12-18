"""Friday market report: what skills are in demand, which ones the candidate lacks."""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path

from jobhunter.report.stats import load
from jobhunter.tailoring.skills import candidate_skills


def _pct(entries: list[dict]) -> dict[str, float]:
    if not entries:
        return {}
    c = Counter(s for e in entries for s in set(e.get("skills", [])))
    return {s: 100.0 * n / len(entries) for s, n in c.items()}


def _arrow(now_pct: float, prev_pct: float) -> str:
    diff = now_pct - prev_pct
    return "↑" if diff >= 2 else "↓" if diff <= -2 else "="


def _top(counter: Counter, n: int | None = None) -> list[tuple[str, int]]:
    return sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:n]


def _skill_rows(cur: list[dict], prev: list[dict], have: set[str], n: int = 15) -> list[dict]:
    p, q = _pct(cur), _pct(prev)
    rows = sorted(p.items(), key=lambda kv: (-kv[1], kv[0]))[:n]
    return [{"skill": s, "pct": v, "have": s in have, "trend": _arrow(v, q.get(s, 0.0))} for s, v in rows]


def _bar(pct: float, color: str) -> str:
    w = max(1, min(100, round(pct)))
    return (f'<div style="background:#eee;width:140px;height:10px;border-radius:5px">'
            f'<div style="background:{color};width:{w}%;height:10px;border-radius:5px"></div></div>')


def _html_skills(title: str, rows: list[dict]) -> str:
    out = [f'<h3 style="margin:18px 0 6px">{escape(title)}</h3>'
           '<table style="border-collapse:collapse;font-size:14px" cellpadding="3">']
    for r in rows:
        mark = "✅" if r["have"] else "❌"
        color = "#2e9e5b" if r["have"] else "#d64545"
        out.append(f'<tr><td>{mark}</td><td>{escape(r["skill"])}</td><td>{_bar(r["pct"], color)}</td>'
                   f'<td align="right">{r["pct"]:.0f}%</td><td>{r["trend"]}</td></tr>')
    return "".join(out) + "</table>"


def _html_counts(title: str, items: list[tuple[str, int]], total: int) -> str:
    out = [f'<h3 style="margin:18px 0 6px">{escape(title)}</h3><table style="font-size:14px" cellpadding="3">']
    for k, n in items:
        out.append(f'<tr><td>{escape(str(k))}</td><td>{_bar(100.0 * n / max(total, 1), "#3b7ddd")}</td><td>{n}</td></tr>')
    return "".join(out) + "</table>"


def build_weekly(path: Path, now: datetime | None = None) -> tuple[str, str, str]:
    now = now or datetime.now(timezone.utc)
    end = now.date()
    start = end - timedelta(days=6)
    pstart = start - timedelta(days=7)
    entries = load(path)

    def within(a: date, b: date) -> list[dict]:
        return [e for e in entries if a.isoformat() <= e.get("d", "") <= b.isoformat()]

    cur, prev = within(start, end), within(pstart, start - timedelta(days=1))
    rng = f"{start.day}–{end.day} {end.strftime('%b')}" if start.month == end.month else \
        f"{start.day} {start.strftime('%b')}–{end.day} {end.strftime('%b')}"
    subject = f"[JobHunter] Weekly market report — {rng}"
    if not cur:
        msg = f"No jobs recorded for {rng}."
        return subject, f'<div style="font-family:Arial,sans-serif"><h2>Weekly market report</h2><p>{msg}</p></div>', msg

    have = candidate_skills()
    mobile = [e for e in cur if e.get("track") == "flutter"]
    mobile_prev = [e for e in prev if e.get("track") == "flutter"]
    rows_all = _skill_rows(cur, prev, have)
    rows_mob = _skill_rows(mobile, mobile_prev, have) if mobile else []

    p, q = _pct(cur), _pct(prev)
    study = [{"skill": s, "pct": v, "trend": _arrow(v, q.get(s, 0.0))}
             for s, v in sorted(p.items(), key=lambda kv: (-kv[1], kv[0])) if s not in have][:5]

    n = len(cur)
    groups = [("By city", _top(Counter(e.get("city") or "Unknown" for e in cur))),
              ("By level", _top(Counter(e.get("level") or "Unknown" for e in cur))),
              ("By track", _top(Counter(e.get("track") or "Unknown" for e in cur))),
              ("Top hiring companies", _top(Counter(e.get("company") or "?" for e in cur), 10))]
    delta = n - len(prev)
    summary = f"{n} jobs this week vs {len(prev)} last week ({delta:+d})"

    # plain text
    t = [subject, "", summary, ""]
    for title, items in groups:
        t.append(title + ": " + ", ".join(f"{k} {c}" for k, c in items))
    t.append("")
    for title, rows in (("Top skills — Flutter/mobile jobs", rows_mob), ("Top skills — all jobs", rows_all)):
        if rows:
            t.append(title)
            t += [f"  {'✅' if r['have'] else '❌'} {r['skill']}: {r['pct']:.0f}% {r['trend']}" for r in rows]
            t.append("")
    t.append("Study next")
    t += [f"  {i}. {s['skill']} — {s['pct']:.0f}% {s['trend']}" for i, s in enumerate(study, 1)] or ["  nothing missing"]

    # html
    h = ['<div style="font-family:Arial,sans-serif;max-width:640px;color:#222">',
         f'<h2 style="margin:0 0 4px">Weekly market report — {escape(rng)}</h2><p>{escape(summary)}</p>',
         '<div style="background:#fff7e0;border:1px solid #f0d78c;padding:10px 14px;border-radius:6px">'
         '<b>Study next</b><ol style="margin:6px 0 0">']
    h += [f'<li>{escape(s["skill"])} — {s["pct"]:.0f}% of jobs {s["trend"]}</li>' for s in study] or ["<li>nothing missing</li>"]
    h.append("</ol></div>")
    for title, items in groups:
        h.append(_html_counts(title, items, n))
    if rows_mob:
        h.append(_html_skills("Top skills — Flutter/mobile jobs", rows_mob))
    h.append(_html_skills("Top skills — all jobs", rows_all))
    h.append("</div>")
    return subject, "".join(h), "\n".join(t)
