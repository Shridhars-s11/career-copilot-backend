"""Short-lived cache of fetched jobs, so repeating a search spends no API quota."""

import copy
import hashlib
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.db.crud import get_search_cache, save_search_cache

CACHE_TTL_HOURS = int(os.environ.get("CACHE_TTL_HOURS", 24))


def make_cache_key(query: str, location: str) -> str:
    """Same search in different capitalization or spacing gives the same key."""
    normalized = "|".join(" ".join(text.lower().split()) for text in (query, location))
    return hashlib.sha256(normalized.encode()).hexdigest()


def get_cached_jobs(db: Session, query: str, location: str) -> list[dict] | None:
    """Returns fresh cached jobs for this search, or None if there are none or they are too old."""
    row = get_search_cache(db, make_cache_key(query, location))
    if row is None:
        return None

    stored_at = row.created_at
    if stored_at.tzinfo is None:
        stored_at = stored_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - stored_at > timedelta(hours=CACHE_TTL_HOURS):
        return None

    return copy.deepcopy(row.jobs)  # callers add score fields to these dicts


def cache_jobs(db: Session, query: str, location: str, jobs: list[dict]) -> None:
    """Stores fetched jobs. Empty results are not cached, since they may just be a failed fetch."""
    if jobs:
        save_search_cache(db, make_cache_key(query, location), jobs)