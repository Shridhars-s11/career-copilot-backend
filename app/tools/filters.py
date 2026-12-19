"""Rule-based filters that keep jobs suitable for freshers."""

import logging
import re

logger = logging.getLogger(__name__)

# Titles that signal a senior role. Matches whole words only, so "leadership" or "staffing" don't count.
SENIOR_TITLE_PATTERN = re.compile(
    r"\b(senior|sr|lead|principal|staff|head|director|manager|architect|vp)\b",
    re.IGNORECASE,
)

# Matches "3 years", "3+ years", "3-5 years", "0 to 2 yrs"; group 1 is the minimum.
YEARS_PATTERN = re.compile(
    r"(?<!\d)(\d{1,2})\s*\+?\s*(?:(?:-|–|to)\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs?)\b",
    re.IGNORECASE,
)

# Only count a "N years" mention when "experience" appears this close to it,
# so "founded 15 years ago" is not read as an experience requirement.
CONTEXT_WINDOW_CHARS = 60

# A job asking for more than this many years at minimum is not treated as fresher-friendly.
MAX_FRESHER_MIN_YEARS = 1


def is_senior_title(title: str) -> bool:
    return bool(SENIOR_TITLE_PATTERN.search(title))


def min_years_required(text: str) -> int | None:
    """Returns the smallest 'N years of experience' figure in `text`, or None if none is stated.

    The smallest figure is used on purpose: "0-2 years" or "2+ years Python, 5+ years ML"
    is read generously, and only clearly senior postings are rejected.
    """
    minimums = []
    for match in YEARS_PATTERN.finditer(text):
        start = max(0, match.start() - CONTEXT_WINDOW_CHARS)
        window = text[start : match.end() + CONTEXT_WINDOW_CHARS].lower()
        if "experience" in window:
            minimums.append(int(match.group(1)))
    return min(minimums) if minimums else None


def fits_fresher(job: dict) -> bool:
    """True if the job's title and description don't ask for senior or multi-year experience."""
    if is_senior_title(job["title"]):
        return False
    required = min_years_required(job["description"])
    return required is None or required <= MAX_FRESHER_MIN_YEARS


def filter_jobs(jobs: list[dict], experience_level: str = "any") -> list[dict]:
    """Keeps only jobs that match the experience level. Only 'fresher' filters anything for now."""
    if experience_level != "fresher":
        return jobs
    kept = [job for job in jobs if fits_fresher(job)]
    logger.info("Experience filter kept %d of %d jobs", len(kept), len(jobs))
    return kept