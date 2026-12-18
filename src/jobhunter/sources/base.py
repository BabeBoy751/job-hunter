"""Source contract. Each source is one file in this package implementing `Source`."""
from __future__ import annotations

from typing import Protocol

import httpx

from jobhunter.models import Job

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0 Safari/537.36"
)


def make_client(timeout: float = 20.0) -> httpx.Client:
    return httpx.Client(
        timeout=timeout,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"},
    )


class Source(Protocol):
    name: str

    def fetch(self, client: httpx.Client) -> list[Job]:
        """Return jobs posted in the last 24h (first page only).

        Must raise `SourceBlocked` on 429/403-challenge, never retry aggressively,
        never log in, never bypass bot protection.
        Filtering by city/level/track is NOT the source's job.
        """
        ...
