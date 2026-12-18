"""Map raw location text (English + Arabic) to a supported city or Remote-Egypt."""
from __future__ import annotations

import re

from jobhunter.models import City, Job

_CITY_TERMS: dict[str, list[str]] = {
    "Alexandria": ["alexandria", "alex", "smouha", "sidi gaber", "borg el arab", "borg al arab",
                   "new borg el arab", "الإسكندرية", "الاسكندرية", "اسكندرية", "سموحة", "برج العرب"],
    "Giza": ["giza", "6th of october", "6 october", "sixth of october", "6th october", "october city",
             "sheikh zayed", "sheikh zayd", "smart village", "dokki", "mohandessin", "mohandeseen",
             "haram", "الجيزة", "السادس من أكتوبر", "6 أكتوبر", "اكتوبر", "الشيخ زايد", "الدقي", "المهندسين",
             "الهرم", "القرية الذكية"],
    "Cairo": ["cairo", "new cairo", "nasr city", "maadi", "heliopolis", "5th settlement", "fifth settlement",
              "5th district", "new capital", "administrative capital", "downtown", "zamalek", "mokattam",
              "obour", "shorouk", "el sherouk", "القاهرة", "مدينة نصر", "المعادي", "مصر الجديدة",
              "التجمع", "العاصمة الإدارية", "العاصمة الادارية", "الزمالك", "المقطم", "العبور", "الشروق"],
}
_OTHER_EGYPT = ["mansoura", "tanta", "assiut", "asyut", "aswan", "luxor", "zagazig", "ismailia", "suez",
                "port said", "hurghada", "sharm", "damietta", "fayoum", "minya", "sohag", "beni suef",
                "المنصورة", "طنطا", "أسيوط", "اسيوط", "أسوان", "الأقصر", "الزقازيق", "الإسماعيلية", "السويس",
                "بورسعيد", "الغردقة"]


def _pat(terms: list[str]) -> re.Pattern:
    alt = "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
    return re.compile(rf"(?<![\w])(?:{alt})(?![a-z])", re.IGNORECASE)


_CITY_PATS = {c: _pat(t) for c, t in _CITY_TERMS.items()}
_OTHER_PAT = _pat(_OTHER_EGYPT)
_EGYPT = re.compile(r"\begypt\b|مصر|\bmena\b|\bemea\b", re.IGNORECASE)
_REMOTE = re.compile(r"\bremote(ly)?\b|work from home|\bwfh\b|work-from-home|عن بعد|ريموت", re.IGNORECASE)
_ACCEPTS = re.compile(r"\begypt\b|\bmena\b|\bemea\b|middle east|\banywhere\b|\bworldwide\b|"
                      r"\bglobal(ly)?\b|any location|from anywhere|مصر", re.IGNORECASE)
_RESTRICT = re.compile(
    r"\b(?:us|u\.s\.|usa|uk|eu|europe|canada|latam)[- ]?(?:only|based|residents?)\b|"
    r"\bmust (?:be )?(?:located|based|reside) in (?!egypt)|\bonly open to (?!egypt)|"
    r"\bunited states only\b|\bright to work in the (?:us|uk|eu)\b", re.IGNORECASE)
_BARE_EGYPT = re.compile(r"^\W*(?:egypt|arab republic of egypt|مصر|جمهورية مصر العربية)\W*$", re.IGNORECASE)


def _first_city(text: str) -> City | None:
    best: tuple[int, City] | None = None
    for city, pat in _CITY_PATS.items():
        m = pat.search(text)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), city)  # type: ignore[assignment]
    return best[1] if best else None


def resolve_city(job: Job, settings: dict | None = None) -> City | None:
    """Return Cairo/Giza/Alexandria/Remote-Egypt, or None (excluded).

    Heuristics: a named city in the location wins (earliest mention). Bare "Egypt" and
    non-remote => Cairo (most such postings are Cairo). Other Egyptian cities => None.
    Remote needs a remote signal + an Egypt/MENA/EMEA/anywhere signal and no US-only style restriction.
    """
    loc = job.location or ""
    desc = job.description or ""
    if _RESTRICT.search(f"{loc} {job.title} {desc}"):
        return None
    city = _first_city(loc)
    if city:
        return city
    if _OTHER_PAT.search(loc):
        return None
    remote = bool(job.remote) or bool(_REMOTE.search(f"{loc} {job.title}")) or bool(_REMOTE.search(desc))
    allow_remote = (settings or {}).get("filters", {}).get("remote_egypt", True)
    if remote and allow_remote and (_EGYPT.search(loc) or _ACCEPTS.search(desc)):
        return "Remote-Egypt"
    if _BARE_EGYPT.match(loc):
        return "Cairo"
    if not loc.strip() and _first_city(desc[:300]):
        return _first_city(desc[:300])
    return None
