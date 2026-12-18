"""Honesty validator for LLM-proposed CV edits. Every check returns None (ok) or a reason string."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

import yaml

from . import skills as sk

STOPWORDS = frozenset("""
a an the and or but nor of to in on at by for with from into onto via as per than then that which who
whose while when where across over under through using use used within without also both each all any
this these those its it their our my i we me including include includes such like plus so via alongside
is are was were be been being has have had can could will would able
""".split())
# Words that change the size of a claim; their count must not change.
QUALIFIERS = ("nearly", "almost", "over", "about", "around", "approximately", "more", "less", "under",
              "fewer", "least", "most", "only", "+")
# Seniority/ownership inflation: allowed only if already in the *original* sentence.
INFLATION = frozenset("""led lead leading architected architect designed spearheaded headed managed manager
mentored mentoring senior principal expert owned founded pioneered directed supervised""".split())
YEARS_RE = re.compile(r"(?:(?:nearly|almost|over|about|around|more than)\s+)?\d+\+?\s*(?:years?|yrs?)", re.I)
WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9#+]*(?:[.\-/'][A-Za-z0-9#+]+)*")
NUM_RE = re.compile(r"\d+(?:[.,/:]\d+)*[A-Za-z]{0,2}\+?")
MAX_GROWTH = 1.25


def words(text: str) -> list[str]:
    return [w.lower() for w in WORD_RE.findall(text or "")]


def numbers(text: str) -> Counter:
    return Counter(NUM_RE.findall(text or ""))


def qualifiers(text: str) -> Counter:
    low = (text or "").lower()
    c = Counter(w for w in words(low) if w in QUALIFIERS)
    c["+"] = low.count("+")
    return c


@dataclass
class Context:
    cv_words: frozenset[str]
    cv_skills: frozenset[str]       # skills already found anywhere in the CV
    have: frozenset[str]            # canonical have:true skills usable in rephrases (track aware)
    working: frozenset[str]         # working-knowledge skills
    skill_words: frozenset[str]     # tokens of names/aliases of `have`
    protected: tuple[str, ...]      # company / project names that must survive a rephrase
    track: str


def build_context(cv_text: str, track: str, protected: list[str] = ()) -> Context:
    data = yaml.safe_load(sk.DEFAULT_PATH.read_text(encoding="utf-8"))["skills"]
    have, working, toks = set(), set(), set()
    for name, spec in data.items():
        if spec.get("working"):
            working.add(name)
        if spec.get("have") and (not spec.get("working") or track == "se"):
            have.add(name)
            for alt in [name, *spec.get("aliases", [])]:
                toks.update(words(str(alt)))
    return Context(frozenset(words(cv_text)), frozenset(sk.find_skills(cv_text)), frozenset(have),
                   frozenset(working), frozenset(toks), tuple(p for p in protected if p), track)


def check_rephrase(original: str, new: str, ctx: Context, kind: str = "bullet") -> str | None:
    new = (new or "").strip()
    if not new:
        return "empty text"
    if new == original.strip():
        return "no change"
    if numbers(original) != numbers(new):
        return f"numbers changed ({sorted(numbers(original))} -> {sorted(numbers(new))})"
    if qualifiers(original) != qualifiers(new):
        return "quantity qualifier changed (nearly/over/+ ...)"
    if len(new) > len(original) * MAX_GROWTH + 10:
        return "rephrase too long"
    orig_words = set(words(original))
    for w in words(new):
        if w in INFLATION and w not in orig_words:
            return f"inflating word '{w}'"
        if w not in orig_words and w not in ctx.cv_words and w not in ctx.skill_words and w not in STOPWORDS:
            return f"new word '{w}' not in the CV"
    orig_skills = set(sk.find_skills(original))
    for s in sk.find_skills(new):
        if s in orig_skills:
            continue
        if s not in ctx.have:
            return f"skill '{s}' not allowed"
        if s in ctx.working and (kind == "summary" or ctx.track != "se"):
            return f"working-knowledge skill '{s}' not allowed here"
    low_new = new.lower()
    for name in ctx.protected:
        if name.lower() in original.lower() and name.lower() not in low_new:
            return f"name '{name}' removed"
    if kind == "summary":
        for phrase in YEARS_RE.findall(original):
            if phrase.lower() not in low_new:
                return f"years phrase '{phrase}' changed"
    return None


def check_permutation(old: list, new: list) -> str | None:
    norm = lambda xs: sorted(re.sub(r"\s+", " ", str(x)).strip().lower() for x in xs)  # noqa: E731
    if not new or norm(old) != norm(new):
        return "not a permutation of the existing items"
    if [str(x).strip().lower() for x in old] == [str(x).strip().lower() for x in new]:
        return "same order"
    return None


def check_message(msg: str, cv_text: str, ctx: Context, ignore: tuple[str, ...] = ()) -> str | None:
    """Apply message: no salary talk, no numbers or skills that are not in the CV.
    `ignore` = literal strings (company, job title) removed before the number/skill checks."""
    if not msg or not msg.strip():
        return "empty"
    if len(msg) > 1200:
        return "too long"
    if re.search(r"salary|egp|usd|\$|compensation|expected pay|per month", msg, re.I):
        return "mentions salary"
    body = msg
    for s in ignore:
        if s:
            body = re.sub(re.escape(s), " ", body, flags=re.I)
    if any(n not in numbers(cv_text) for n in numbers(body)):
        return "number not in the CV"
    for s in sk.find_skills(body):
        if s not in ctx.cv_skills and s not in ctx.have:
            return f"skill '{s}' not in the CV"
        if s in ctx.working and ctx.track != "se":
            return f"working-knowledge skill '{s}'"
    return None
