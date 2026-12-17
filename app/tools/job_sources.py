"""Job source clients: fetch jobs from Adzuna and JSearch and normalize them to one shape."""

import logging
import os
from typing import Any, Callable

import httpx
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

ADZUNA_URL = "https://api.adzuna.com/v1/api/jobs/in/search/1"
JSEARCH_URL = "https://jsearch.p.rapidapi.com/search-v2"
REQUEST_TIMEOUT_SECONDS = 30

Job = dict[str, str]
REQUIRED_FIELDS = ("external_id", "title", "url")


class ConfigError(Exception):
    """A required environment variable is missing."""


def _require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise ConfigError(f"missing environment variable {name}")
    return value


def _clean(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _is_valid(job: Job) -> bool:
    return all(job[field] for field in REQUIRED_FIELDS)


def normalize_adzuna_job(raw_job: dict) -> Job | None:
    """Flattens one raw Adzuna result into our standard job shape, or None if unusable."""
    job = {
        "source": "adzuna",
        "external_id": _clean(raw_job.get("id")),
        "title": _clean(raw_job.get("title")),
        "company": _clean((raw_job.get("company") or {}).get("display_name")) or "Not specified",
        "location": _clean((raw_job.get("location") or {}).get("display_name")) or "Not specified",
        "description": _clean(raw_job.get("description")),
        "url": _clean(raw_job.get("redirect_url")),
    }
    return job if _is_valid(job) else None


def normalize_jsearch_job(raw_job: dict) -> Job | None:
    """Flattens one raw JSearch result into our standard job shape, or None if unusable."""
    job = {
        "source": "jsearch",
        "external_id": _clean(raw_job.get("job_id")),
        "title": _clean(raw_job.get("job_title")),
        "company": _clean(raw_job.get("employer_name")) or "Not specified",
        "location": _clean(raw_job.get("job_location")) or "Not specified",
        "description": _clean(raw_job.get("job_description")),
        "url": _clean(raw_job.get("job_apply_link") or raw_job.get("job_google_link")),
    }
    return job if _is_valid(job) else None


def _normalize_all(
    raw_jobs: list, normalizer: Callable[[dict], Job | None], source: str
) -> list[Job]:
    """Normalizes every raw job, skipping malformed ones instead of failing the whole search."""
    jobs = []
    for raw_job in raw_jobs:
        job = normalizer(raw_job) if isinstance(raw_job, dict) else None
        if job:
            jobs.append(job)
    skipped = len(raw_jobs) - len(jobs)
    if skipped:
        logger.warning("%s: skipped %d malformed job(s)", source, skipped)
    return jobs


def fetch_adzuna_jobs(query: str, results_per_page: int = 10) -> list[Job]:
    """Searches Adzuna (India) for jobs matching `query`."""
    response = httpx.get(
        ADZUNA_URL,
        params={
            "app_id": _require_env("ADZUNA_APP_ID"),
            "app_key": _require_env("ADZUNA_APP_KEY"),
            "results_per_page": results_per_page,
            "what": query,
        },
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    if response.status_code != 200:
        logger.warning("Adzuna returned HTTP %s", response.status_code)
        return []

    raw_jobs = response.json().get("results", [])
    if not raw_jobs:
        logger.warning("Adzuna returned no jobs for query %r", query)
    return _normalize_all(raw_jobs, normalize_adzuna_job, "Adzuna")


def _extract_jsearch_jobs(data: dict) -> list:
    """Finds the job list in a JSearch response, which may be a list or nested in an object."""
    payload = data.get("data")
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("jobs", "results", "data"):
            if isinstance(payload.get(key), list):
                return payload[key]
        for value in payload.values():
            if isinstance(value, list):
                return value

    keys = list(payload) if isinstance(payload, dict) else list(data)
    logger.warning(
        "JSearch: no job list found (data is %s, keys: %s)", type(payload).__name__, keys
    )
    return []


def fetch_jsearch_jobs(query: str) -> list[Job]:
    """Searches JSearch (India) for jobs matching `query`."""
    response = httpx.get(
        JSEARCH_URL,
        params={"query": query, "num_pages": "1", "country": "in"},
        headers={
            "X-RapidAPI-Key": _require_env("RAPIDAPI_KEY"),
            "X-RapidAPI-Host": _require_env("JSEARCH_HOST"),
        },
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    if response.status_code != 200:
        logger.warning("JSearch returned HTTP %s: %s", response.status_code, response.text[:200])
        return []

    raw_jobs = _extract_jsearch_jobs(response.json())
    if not raw_jobs:
        logger.warning("JSearch returned no jobs for query %r", query)
    return _normalize_all(raw_jobs, normalize_jsearch_job, "JSearch")


def safe_fetch(fetch: Callable[[str], list[Job]], query: str) -> list[Job]:
    """Runs one job source; a failure is logged (type only, never keys) and yields no jobs."""
    try:
        return fetch(query)
    except ConfigError as e:
        logger.warning("%s skipped: %s", fetch.__name__, e)
    except Exception as e:
        logger.warning("%s failed: %s", fetch.__name__, type(e).__name__)
    return []


# def fetch_all_jobs(query: str) -> list[Job]:
#     """Combines Adzuna + JSearch results into one job pool."""
#     return safe_fetch(fetch_adzuna_jobs, query) + safe_fetch(fetch_jsearch_jobs, query)

def fetch_all_jobs(query: str) -> list[Job]:
    """Combines Adzuna + JSearch results into one job pool."""
    adzuna_jobs = safe_fetch(fetch_adzuna_jobs, query)
    jsearch_jobs = safe_fetch(fetch_jsearch_jobs, query)
    logger.warning("Fetched %d Adzuna and %d JSearch jobs", len(adzuna_jobs), len(jsearch_jobs))
    return adzuna_jobs + jsearch_jobs