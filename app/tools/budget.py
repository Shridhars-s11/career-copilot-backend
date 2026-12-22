"""Monthly call budgets for the job APIs, so free-tier quotas are never overspent."""

import logging
import os
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.db.crud import get_api_usage, record_api_call

logger = logging.getLogger(__name__)

# Listed in the order sources are queried. The limits sit below each plan's real cap, leaving a
# buffer: JSearch Basic allows 200 calls a month (a hard limit), Adzuna's trial allows 1,500.
# Override either with an environment variable (for example after upgrading a plan).
MONTHLY_LIMITS = {
    "adzuna": int(os.environ.get("ADZUNA_MONTHLY_LIMIT", 1300)),
    "jsearch": int(os.environ.get("JSEARCH_MONTHLY_LIMIT", 180)),
}


# Sources with no monthly quota: always available, and not counted.
FREE_SOURCES = ("greenhouse", "lever", "himalayas")


class SearchBudgetExhausted(Exception):
    """Every job source has used up its monthly budget."""


def current_month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def available_sources(db: Session) -> list[str]:
    """Returns the sources that can be used now: paid ones with calls left, plus all free ones."""
    month = current_month()
    available = []
    for source, limit in MONTHLY_LIMITS.items():
        used = get_api_usage(db, source, month)
        if used < limit:
            available.append(source)
        else:
            logger.warning("%s budget used up for %s (%d of %d)", source, month, used, limit)
    return available + list(FREE_SOURCES)


def record_calls(db: Session, sources: list[str]) -> None:
    """Counts one call against each of these sources for this month."""
    month = current_month()
    for source in sources:
        if source in MONTHLY_LIMITS:  # free sources have no quota to count
            record_api_call(db, source, month)