"""Shared data contracts. Every module imports from here; do not redefine these."""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Literal

City = Literal["Cairo", "Giza", "Alexandria", "Remote-Egypt"]
Level = Literal["Intern", "Junior", "Mid", "Senior", "Lead", "Manager", "Unknown"]
# flutter -> tailor the Flutter CV, se -> tailor the SE CV, gap -> far-off role, no CV
Track = Literal["flutter", "se", "gap"]

LEVELS_WITH_CV: frozenset[str] = frozenset({"Junior", "Mid", "Senior", "Unknown"})
STRETCH_LEVELS: frozenset[str] = frozenset({"Senior", "Lead", "Manager"})


def normalize_text(s: str) -> str:
    """Lowercase, strip punctuation and company suffixes; used for cross-source dedup."""
    s = s.lower()
    s = re.sub(r"\b(llc|ltd|inc|co|company|s\.a\.e|sae|egypt|group)\b", " ", s)
    s = re.sub(r"[^a-z0-9\u0600-\u06ff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


@dataclass
class Job:
    source: str                 # "linkedin" | "workable" | "ats:lever" | "ats:greenhouse" | "careers" ...
    source_id: str              # stable id inside that source (fallback: url)
    url: str
    title: str
    company: str
    location: str               # raw location text from the source
    description: str = ""       # plain text, may be empty until enriched
    posted_at: datetime | None = None
    remote: bool | None = None
    # --- filled by filters ---
    city: City | None = None
    level: Level | None = None
    track: Track | None = None
    years_required: int | None = None
    missing_skills: list[str] = field(default_factory=list)  # for gap jobs
    extra_urls: list[str] = field(default_factory=list)      # same job seen on other sources

    @property
    def uid(self) -> str:
        return f"{self.source}:{self.source_id}"

    @property
    def dedup_key(self) -> str:
        return f"{normalize_text(self.company)}|{normalize_text(self.title)}"

    @property
    def wants_cv(self) -> bool:
        return self.track in ("flutter", "se") and (self.level or "Unknown") in LEVELS_WITH_CV

    @property
    def is_stretch(self) -> bool:
        return (self.level in STRETCH_LEVELS) or (self.years_required or 0) >= 5

    def to_dict(self) -> dict:
        d = asdict(self)
        d["posted_at"] = self.posted_at.isoformat() if self.posted_at else None
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Job":
        d = dict(d)
        if d.get("posted_at"):
            d["posted_at"] = datetime.fromisoformat(d["posted_at"])
        return cls(**d)


@dataclass
class TailoredCV:
    track: Track
    docx_path: str
    pdf_path: str | None        # None if PDF conversion failed (DOCX still attached)
    ats_before: int             # 0-100
    ats_after: int              # 0-100
    added_keywords: list[str]
    missing_keywords: list[str] # in the JD but genuinely not in the candidate's skills
    apply_message: str          # short message to paste into a form/email
    changes: list[str]          # human-readable list of edits


class SourceBlocked(Exception):
    """Raised by a source on 429 / captcha / Cloudflare. The run continues with other sources."""


class LLMUnavailable(Exception):
    """Raised when every LLM provider in the chain failed."""
