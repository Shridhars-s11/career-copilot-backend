"""Job source clients: fetch jobs from Adzuna and JSearch and normalize them to one shape."""

import binascii,logging,time,os,httpx,base64

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable
from dotenv import load_dotenv

from app.tools.free_sources import fetch_greenhouse_jobs, fetch_himalayas_jobs, fetch_lever_jobs

load_dotenv()

logger = logging.getLogger(__name__)

ADZUNA_URL = "https://api.adzuna.com/v1/api/jobs/in/search/1"
JSEARCH_URL = "https://jsearch.p.rapidapi.com/search-v2"
REQUEST_TIMEOUT_SECONDS = 30

Job = dict[str, str | bool]
REQUIRED_FIELDS = ("external_id", "title", "url")

# Adzuna returns only a ~500 character snippet of each description, often ending in "…".
ADZUNA_SNIPPET_CHARS = 490
TRUNCATION_MARKERS = ("…", "...")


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
    description = _clean(raw_job.get("description"))
    job = {
        "source": "adzuna",
        "external_id": _clean(raw_job.get("id")),
        "title": _clean(raw_job.get("title")),
        "company": _clean((raw_job.get("company") or {}).get("display_name")) or "Not specified",
        "location": _clean((raw_job.get("location") or {}).get("display_name")) or "Not specified",
        "description": description,
        "url": _clean(raw_job.get("redirect_url")),
        # A cut-off description may hide requirements such as "3+ years of experience".
        "description_complete": (
            len(description) < ADZUNA_SNIPPET_CHARS and not description.endswith(TRUNCATION_MARKERS)
        ),
    }
    return job if _is_valid(job) else None


def _stable_jsearch_id(raw_job: dict) -> str:
    """Returns an id that stays the same for the same posting, whatever search found it.

    JSearch's `job_id` is base64 of "<posting id>:<search-specific data>:<hash>", so it changes
    from search to search. The posting id on its own is the `job_uid` field. If that field is
    missing, the same value is recovered from the front of `job_id`.
    """
    job_uid = _clean(raw_job.get("job_uid"))
    if job_uid:
        return job_uid

    job_id = _clean(raw_job.get("job_id"))
    try:
        decoded = base64.b64decode(job_id + "=" * (-len(job_id) % 4), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return job_id
    return decoded.split(":")[0] or job_id


def normalize_jsearch_job(raw_job: dict) -> Job | None:
    """Flattens one raw JSearch result into our standard job shape, or None if unusable."""
    job = {
        "source": "jsearch",
        "external_id": _stable_jsearch_id(raw_job),
        "title": _clean(raw_job.get("job_title")),
        "company": _clean(raw_job.get("employer_name")) or "Not specified",
        "location": _clean(raw_job.get("job_location")) or "Not specified",
        "description": _clean(raw_job.get("job_description")),
        "url": _clean(raw_job.get("job_apply_link") or raw_job.get("job_google_link")),
        "description_complete": True,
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


def fetch_adzuna_jobs(query: str, location: str = "", results_per_page: int = 10) -> list[Job]:
    """Searches Adzuna (India) for jobs matching `query`, optionally near `location`."""
    params = {
        "app_id": _require_env("ADZUNA_APP_ID"),
        "app_key": _require_env("ADZUNA_APP_KEY"),
        "results_per_page": results_per_page,
        "what": query,
    }
    if location:
        # Adzuna's `where` works best with just the city, so "Bangalore, Karnataka" becomes "Bangalore".
        params["where"] = location.split(",")[0].strip()

    response = httpx.get(ADZUNA_URL, params=params, timeout=REQUEST_TIMEOUT_SECONDS)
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


def fetch_jsearch_jobs(query: str, location: str = "") -> list[Job]:
    """Searches JSearch (India) for jobs matching `query`, optionally near `location`."""
    # JSearch expects the location inside the query text, e.g. "AI engineer jobs in Bengaluru".
    search_text = f"{query} in {location}" if location else query
    response = httpx.get(
        JSEARCH_URL,
        params={"query": search_text, "num_pages": "1", "country": "in"},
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


def safe_fetch(fetch: Callable[[str, str], list[Job]], query: str, location: str) -> list[Job]:
    """Runs one job source; a failure is logged (type only, never keys) and yields no jobs."""
    start = time.perf_counter()
    try:
        return fetch(query, location)
    except ConfigError as e:
        logger.warning("%s skipped: %s", fetch.__name__, e)
    except Exception as e:
        logger.warning("%s failed: %s", fetch.__name__, type(e).__name__)
    finally:
        logger.info("%s took %.1fs", fetch.__name__, time.perf_counter() - start)
    return []

SOURCE_FETCHERS = {
    "adzuna": fetch_adzuna_jobs,
    "jsearch": fetch_jsearch_jobs,
    "greenhouse": fetch_greenhouse_jobs,
    "lever": fetch_lever_jobs,
    "himalayas": fetch_himalayas_jobs,
}


def fetch_all_jobs(query: str, location: str = "", sources: list[str] | None = None) -> list[Job]:
    """Combines results from the given sources (all of them by default) into one job pool.

    The sources are asked at the same time, so the wait is about that of the slowest one rather
    than all of them added together. Results keep the SOURCE_FETCHERS order.
    """
    chosen = [(n, f) for n, f in SOURCE_FETCHERS.items() if sources is None or n in sources]
    if not chosen:
        return []
    with ThreadPoolExecutor(max_workers=len(chosen)) as pool:
        results = list(pool.map(lambda item: safe_fetch(item[1], query, location), chosen))

    jobs: list[Job] = []
    for (name, _), found in zip(chosen, results):
        logger.info("Fetched %d jobs from %s", len(found), name)
        jobs.extend(found)
    return jobs