"""Job filters: relevance, city/remote, level, track."""
from __future__ import annotations

from jobhunter.models import Job

from .level import detect_level
from .location import resolve_city
from .role_match import detect_track, gap_skills, is_relevant


def classify(job: Job, settings: dict | None = None) -> Job | None:
    """Fill city/level/years/track/missing_skills; None if irrelevant or outside supported cities."""
    if not is_relevant(job):
        return None
    city = resolve_city(job, settings)
    if city is None:
        return None
    allowed = (settings or {}).get("filters", {}).get("cities")
    if allowed and city != "Remote-Egypt" and city not in allowed:
        return None
    job.city = city
    job.level, job.years_required = detect_level(job.title, job.description)
    job.track = detect_track(job)
    job.missing_skills = gap_skills(job)
    return job
