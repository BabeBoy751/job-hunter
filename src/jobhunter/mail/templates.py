"""HTML/text rendering helpers for emails. All job-provided text is escaped here."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from html import escape as e

try:
    from zoneinfo import ZoneInfo
    CAIRO = ZoneInfo("Africa/Cairo")
except Exception:  # tzdata missing (Windows): fall back to fixed UTC+2
    CAIRO = timezone(timedelta(hours=2))

TRACK_TAG = {"flutter": "Flutter", "se": "SE", "gap": "🔸 Gap"}
FONT = "font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;"


def cairo_time(dt: datetime | None) -> str:
    if dt is None:
        return "unknown"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(CAIRO).strftime("%a %d %b %Y, %H:%M (Cairo)")


def bar(score: int, width: int = 10) -> str:
    n = max(0, min(width, round(score / 100 * width)))
    return "█" * n + "░" * (width - n)


def chips(items: list[str], bg: str, fg: str) -> str:
    if not items:
        return '<span style="color:#888">none</span>'
    return " ".join(
        f'<span style="display:inline-block;margin:2px 3px 2px 0;padding:2px 8px;border-radius:10px;'
        f'background:{bg};color:{fg};font-size:13px">{e(str(i))}</span>' for i in items)


def section(title: str, body: str) -> str:
    return (f'<div style="margin:16px 0"><div style="font-weight:600;font-size:14px;color:#444;'
            f'margin-bottom:6px">{e(title)}</div>{body}</div>')


def score_html(before: int, after: int) -> str:
    return (f'<div style="font-family:monospace;font-size:15px">{before}% {bar(before)} → '
            f'<b>{after}%</b> {bar(after)}</div>')


def apply_box(msg: str) -> str:
    return ('<div dir="auto" style="white-space:pre-wrap;background:#f4f6f8;border:1px solid #d0d7de;'
            f'border-radius:6px;padding:10px;font-size:14px;user-select:all">{e(msg)}</div>')


def wrap(inner: str) -> str:
    return ('<!doctype html><html><body style="margin:0;background:#fff">'
            f'<div style="{FONT}max-width:640px;margin:0 auto;padding:14px;color:#222;line-height:1.45">'
            f'{inner}</div></body></html>')


def button(url: str, label: str = "Apply now") -> str:
    return (f'<a href="{e(url, quote=True)}" style="display:inline-block;background:#0a66c2;color:#fff;'
            f'text-decoration:none;padding:10px 22px;border-radius:6px;font-weight:600">{e(label)}</a>')


def changes_html(changes: list[str]) -> str:
    li = "".join(f"<li>{e(c)}</li>" for c in changes)
    return (f'<details style="margin:16px 0"><summary style="cursor:pointer;color:#555">'
            f'Changes made to the CV ({len(changes)})</summary><ul>{li}</ul></details>')


def company_lines(company: dict | None, name: str) -> list[tuple[str, str]]:
    if not company:
        return [("Company", f"{name} (unknown company)")]
    rows = [("Company", name)]
    for key, label in (("industry", "Industry"), ("size", "Size"), ("city", "City"), ("website", "Website")):
        if company.get(key):
            rows.append((label, str(company[key])))
    return rows


def rows_html(rows: list[tuple[str, str]]) -> str:
    return "".join(
        f'<div style="font-size:14px"><span style="color:#777">{e(k)}:</span> '
        f'<span dir="auto">{e(v)}</span></div>' for k, v in rows)
