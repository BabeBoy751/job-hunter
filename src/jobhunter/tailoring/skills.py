"""Skill vocabulary (config/skills.yaml): find canonical skills in text, know what the candidate has."""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

DEFAULT_PATH = Path(__file__).resolve().parents[3] / "config" / "skills.yaml"


@dataclass(frozen=True)
class Skill:
    name: str
    have: bool
    working: bool
    pattern: re.Pattern


@lru_cache(maxsize=4)
def load_skills(path: str | None = None) -> tuple[Skill, ...]:
    data = yaml.safe_load(Path(path or DEFAULT_PATH).read_text(encoding="utf-8"))
    out = []
    for name, spec in data["skills"].items():
        names = [name.lower()] if spec.get("match_name", True) else []
        aliases = sorted({*names, *[a.lower() for a in spec.get("aliases", [])]}, key=len, reverse=True)
        alt = "|".join(re.escape(a) for a in aliases)
        # custom boundaries so "c#", ".net", "ci/cd" work; "go"/"ts"/"js" style short tokens need exact word
        pat = re.compile(rf"(?<![a-z0-9])(?:{alt})(?![a-z0-9])", re.IGNORECASE)
        out.append(Skill(name, bool(spec.get("have")), bool(spec.get("working")), pat))
    return tuple(out)


def find_skills(text: str, path: str | None = None) -> list[str]:
    """Canonical skill names mentioned in `text`, in vocabulary order."""
    return [s.name for s in load_skills(path) if s.pattern.search(text or "")]


def candidate_skills(path: str | None = None) -> set[str]:
    return {s.name for s in load_skills(path) if s.have}


def missing_skills(text: str, path: str | None = None) -> list[str]:
    """Skills the text asks for that the candidate does not have."""
    have = candidate_skills(path)
    return [s for s in find_skills(text, path) if s not in have]
