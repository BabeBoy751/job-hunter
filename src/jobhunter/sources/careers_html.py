"""Careers pages without an ATS API: hash the page, ask the LLM for postings when it changes."""
from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin

import httpx
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from jobhunter.models import Job, LLMUnavailable, normalize_text
from jobhunter.tailoring.llm import LLM

log = logging.getLogger(__name__)

MAX_TEXT = 12_000
MAX_LINKS = 150
MIN_TEXT = 200
JS_SKIP_DAYS = 7
_DROP = "script, style, noscript, nav, footer, header, svg, iframe"

SYSTEM = (
    "You extract job postings from the text of a company careers page. Return ONLY JSON: "
    '{"jobs":[{"title":"...","location":"...","url":"..."}]}. '
    "Include only real, currently open positions. Use the exact titles as written on the page. "
    "url must be taken from the provided links list, otherwise null. location is null if not stated. "
    "Do not invent anything. If there are no open positions return {\"jobs\":[]}."
)


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "company"


def extract_page(html: str, base_url: str) -> tuple[str, list[tuple[str, str]]]:
    tree = HTMLParser(html)
    for n in tree.css(_DROP):
        n.decompose()
    root = tree.css_first("main") or tree.body
    if root is None:
        return "", []
    text = re.sub(r"\s+", " ", root.text(separator=" ")).strip()
    links, seen = [], set()
    for a in root.css("a[href]"):
        href = (a.attributes.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "javascript:", "tel:")):
            continue
        url = urljoin(base_url, href)
        label = re.sub(r"\s+", " ", a.text(separator=" ")).strip()
        if (label, url) not in seen:
            seen.add((label, url))
            links.append((label, url))
    return text, links


class CareersHtmlSource:
    name = "careers"

    def __init__(self, companies: list[dict], llm: LLM, snapshot_dir: Path):
        self.companies = [c for c in companies if c.get("ats") == "html" and c.get("careers_url")]
        self.llm = llm
        self.snapshot_dir = Path(snapshot_dir)
        self.failed: list[str] = []

    # -- snapshots --------------------------------------------------------
    def _load(self, slug: str) -> dict | None:
        p = self.snapshot_dir / f"{slug}.json"
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _save(self, slug: str, data: dict) -> None:
        self.snapshot_dir.mkdir(parents=True, exist_ok=True)
        (self.snapshot_dir / f"{slug}.json").write_text(
            json.dumps(data, sort_keys=True, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
        )

    # -- main -------------------------------------------------------------
    def fetch(self, client: httpx.Client) -> list[Job]:
        out: list[Job] = []
        self.failed = []
        for c in self.companies:
            try:
                out.extend(self._one(c, client))
            except Exception as e:  # noqa: BLE001 - one company must never kill the run
                log.warning("careers %s: %s", c.get("name"), e)
                self.failed.append(str(c.get("name")))
        return out

    def _one(self, c: dict, client: httpx.Client) -> list[Job]:
        name, url = c["name"], c["careers_url"]
        slug = slugify(name)
        now = datetime.now(timezone.utc)
        snap = self._load(slug)
        if snap and snap.get("js_only"):
            try:
                if now - datetime.fromisoformat(snap["checked"]) < timedelta(days=JS_SKIP_DAYS):
                    return []
            except (KeyError, ValueError):
                pass
        try:
            r = client.get(url)
        except httpx.HTTPError as e:
            log.warning("careers %s: network error %s", name, e)
            self.failed.append(name)
            return []
        if r.status_code in (403, 429, 503):
            log.warning("careers %s: blocked/unavailable (%s), skipped", name, r.status_code)
            self.failed.append(name)
            return []
        if r.status_code >= 400:
            log.warning("careers %s: HTTP %s, skipped", name, r.status_code)
            self.failed.append(name)
            return []
        text, links = extract_page(r.text, str(r.url))
        if len(text) < MIN_TEXT:
            log.info("careers %s: needs JS, skipped", name)
            self._save(slug, {"js_only": True, "checked": now.isoformat(timespec="seconds")})
            return []
        h = hashlib.sha256(text.encode("utf-8")).hexdigest()
        first = not snap or snap.get("js_only") or "hash" not in snap
        if not first and snap["hash"] == h:
            return []
        try:
            extracted = self._ask_llm(text, links)
        except LLMUnavailable as e:
            log.warning("careers %s: LLM unavailable, will retry (%s)", name, e)
            return []
        old = set() if first else set(snap.get("jobs", []))
        jobs, keys = [], set()
        for item in extracted:
            title = str(item.get("title") or "").strip()
            key = normalize_text(title)
            if not key or key in keys:
                continue
            keys.add(key)
            if first or key in old:
                continue
            jobs.append(Job(
                source="careers", source_id=f"{slug}:{key}",
                url=item.get("url") or url, title=title, company=name,
                location=(item.get("location") or c.get("city") or "").strip(),
            ))
        self._save(slug, {"hash": h, "jobs": sorted(keys | old if not first else keys),
                          "checked": now.isoformat(timespec="seconds")})
        return jobs

    def _ask_llm(self, text: str, links: list[tuple[str, str]]) -> list[dict]:
        link_txt = "\n".join(f"- {t or '(no text)'} -> {u}" for t, u in links[:MAX_LINKS])
        user = f"PAGE TEXT:\n{text[:MAX_TEXT]}\n\nLINKS:\n{link_txt}"
        raw = self.llm.complete(SYSTEM, user, json_mode=True)
        try:
            data = json.loads(raw)
        except ValueError:
            m = re.search(r"\{.*\}", raw, re.S)
            try:
                data = json.loads(m.group(0)) if m else {}
            except ValueError:
                data = {}
        jobs = data.get("jobs") if isinstance(data, dict) else None
        return [j for j in (jobs or []) if isinstance(j, dict)]
