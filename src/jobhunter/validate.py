"""`validate-companies`: one request per company to spot wrong ATS slugs / dead careers pages. Writes nothing."""
from __future__ import annotations

import time
from typing import Callable

import httpx

from jobhunter.sources.ats_apis import FALLBACKS, PARSERS


def _api_name(ats: str, data) -> str:
    """Company name as the ATS API reports it (only some APIs expose it)."""
    if not isinstance(data, dict):
        if ats == "breezy" and data and isinstance(data[0], dict):
            return str((data[0].get("company") or {}).get("name") or "")
        return ""
    if ats == "workable":
        return str(data.get("name") or "")
    if ats == "recruitee":
        offers = data.get("offers") or []
        return str(offers[0].get("company_name") or "") if offers else ""
    return ""


def _count(ats: str, data, name: str, slug: str) -> int:
    parser = PARSERS[ats][1]
    try:
        jobs = parser(data, name, slug) if ats == "workable" else parser(data, name)
    except Exception:  # noqa: BLE001
        return -1
    return len([j for j in jobs if j])


def validate_companies(companies: list[dict], client: httpx.Client, delay: float = 0.5,
                       sleep: Callable[[float], None] = time.sleep, out: Callable[[str], None] = print) -> list[dict]:
    rows: list[dict] = []
    stopped: set[str] = set()
    first = True
    for co in companies:
        name = co.get("name", "?")
        ats = (co.get("ats") or "").lower()
        slug = co.get("ats_slug")
        if ats in PARSERS and slug:
            if ats in stopped:
                row = {"name": name, "ats": ats, "slug": slug, "status": "skipped (429 earlier)"}
            else:
                if not first:
                    sleep(delay)
                first = False
                row = {"name": name, "ats": ats, "slug": slug}
                try:
                    r = client.get(PARSERS[ats][0].format(slug=slug))
                    if r.status_code == 404 and ats in FALLBACKS:
                        url, body = FALLBACKS[ats]
                        r = client.post(url.format(slug=slug), json=body)
                    row["status"] = r.status_code
                    if r.status_code == 429:
                        stopped.add(ats)
                    elif r.status_code == 200:
                        data = r.json()
                        row["api_name"] = _api_name(ats, data)
                        row["jobs"] = _count(ats, data, name, slug)
                except (httpx.HTTPError, ValueError) as e:
                    row["status"] = f"error: {e.__class__.__name__}"
            extra = ""
            if "jobs" in row:
                extra = f"  api_name={row.get('api_name') or '-'}  jobs={row['jobs']}"
            out(f"{ats:<10} {slug:<28} {row['status']}{extra}   ({name})")
        elif ats == "html" and co.get("careers_url"):
            if not first:
                sleep(delay)
            first = False
            row = {"name": name, "ats": ats, "url": co["careers_url"]}
            try:
                row["status"] = client.get(co["careers_url"]).status_code
            except httpx.HTTPError as e:
                row["status"] = f"error: {e.__class__.__name__}"
            out(f"{'html':<10} {row['status']!s:<5} {co['careers_url']}   ({name})")
        else:
            continue
        rows.append(row)
    return rows
