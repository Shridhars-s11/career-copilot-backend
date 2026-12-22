"""Free job sources: no API key and no monthly quota.

- Greenhouse and Lever: each company publishes its open jobs, with full descriptions, as public JSON.
- Himalayas: a public API of remote jobs.

Company boards return ALL of a company's jobs, not search results. So each board is read once,
reduced to jobs in India or remote, kept in memory for a while, and then filtered to the search.
"""

import threading,time,re,logging,html,copy
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from typing import Any, Callable
from app.tools.query_terms import canonicalize

import httpx

from app.tools.company_boards import GREENHOUSE_BOARDS, LEVER_BOARDS
from app.tools.filters import is_senior_title

logger = logging.getLogger(__name__)

GREENHOUSE_URL = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs"
LEVER_URL = "https://api.lever.co/v0/postings/{token}"
HIMALAYAS_URL = "https://himalayas.app/jobs/api/search"

REQUEST_TIMEOUT_SECONDS = 15
MAX_WORKERS = 8                    # boards read in parallel
BOARD_CACHE_SECONDS = 30 * 60      # how long a company's jobs are kept in memory
MAX_DESCRIPTION_CHARS = 8000       # keeps embedding work and memory small
MAX_JOBS_PER_SOURCE = 30           # what one source hands on to ranking

Job = dict[str, str | bool]
TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


def _clean(value: Any) -> str:
    return str(value).strip() if value is not None else ""


# Column sizes in app/db/models.py. Postgres rejects longer values, which would fail the whole search.
COLUMN_LIMITS = {"title": 300, "company": 200, "location": 200}
URL_LIMIT = 500


def _fit_columns(job: Job) -> Job | None:
    """Shortens long text to fit the database. A link can't be shortened, so such a job is skipped."""
    if len(job["url"]) > URL_LIMIT:
        return None
    for field, limit in COLUMN_LIMITS.items():
        if len(job[field]) > limit:
            job[field] = job[field][: limit - 1] + "…"
    return job


# ---------- HTML to plain text ----------

class _TextExtractor(HTMLParser):
    BLOCK_TAGS = {"p", "div", "br", "ul", "ol", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}
    SKIPPED_TAGS = {"script", "style"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIPPED_TAGS:
            self._skip_depth += 1
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIPPED_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif tag in self.BLOCK_TAGS or tag == "li":
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip_depth:
            self.parts.append(data)


def html_to_text(raw_html: str) -> str:
    """Turns HTML into readable plain text, keeping line breaks and list bullets."""
    parser = _TextExtractor()
    parser.feed(raw_html)
    parser.close()
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\r\f\v\xa0]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ---------- location: India or remote ----------

INDIA_RE = re.compile(
    r"\b(?:india|bengaluru|bangalore|karnataka|mumbai|pune|hyderabad|delhi|gurgaon|gurugram|noida|"
    r"chennai|kolkata|ahmedabad|jaipur|kochi|coimbatore|chandigarh|indore)\b"
)
REMOTE_RE = re.compile(r"\b(?:remote|anywhere|work from home|wfh)\b")
WORLDWIDE_RE = re.compile(r"\b(?:worldwide|global|anywhere|apac|asia)\b")
OTHER_REGION_RE = re.compile(
    r"\b(?:us|usa|united states|canada|uk|united kingdom|emea|europe|eu|latam|germany|france|spain|"
    r"netherlands|ireland|australia|brazil|mexico|japan|singapore|israel)\b"
)
CITY_ALIASES = {"bangalore": "bengaluru", "karnataka": "bengaluru", "gurgaon": "gurugram"}


def is_india_or_remote(location_text: str) -> bool:
    """True for jobs located in India, or remote jobs not restricted to another region."""
    text = location_text.lower()
    if INDIA_RE.search(text):
        return True
    if REMOTE_RE.search(text):
        return bool(WORLDWIDE_RE.search(text)) or not OTHER_REGION_RE.search(text)
    return False


def matches_user_location(job_location: str, user_location: str) -> bool:
    """True if the job is remote, or in the city the user typed (or the user typed no city)."""
    city = user_location.split(",")[0].strip().lower()
    city = CITY_ALIASES.get(city, city)
    if not city or city == "india":
        return True
    text = job_location.lower()
    for alias, canonical in CITY_ALIASES.items():
        text = text.replace(alias, canonical)
    return city in text or bool(REMOTE_RE.search(text))


# ---------- matching a board's jobs to the search ----------

STOPWORDS = {
    "a", "an", "and", "at", "for", "in", "of", "or", "the", "to", "with", "job", "jobs", "fresher",
    "freshers", "entry", "level", "india", "remote", "hiring", "opening", "openings", "role", "roles",
    "position",
}


def query_tokens(query: str) -> list[str]:
    words = re.findall(r"[a-z0-9+#.]+", query.lower())
    return [w.strip(".") for w in words if w.strip(".") not in STOPWORDS and len(w.strip(".")) >= 2]


def _word_pattern(token: str) -> re.Pattern:
    return re.compile(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])")


JUNIOR_TITLE_RE = re.compile(
    r"\b(?:intern|internship|trainee|graduate|junior|jr|entry|apprentice|fresher)\b", re.IGNORECASE
)


def _seniority_rank(title: str) -> int:
    """0 for junior-sounding titles, 1 for neutral ones, 2 for senior ones. Lower comes first."""
    if is_senior_title(title):
        return 2
    return 0 if JUNIOR_TITLE_RE.search(title) else 1


def select_relevant(jobs: list[Job], query: str, limit: int = MAX_JOBS_PER_SOURCE) -> list[Job]:
    """Keeps jobs that mention the query's words, best matches first.

    A word in the title scores 1, a word only in the description scores 0.5. A job needs at least
    half the query's words to count. Among equal scores, junior titles come before senior ones, so
    when there are more matches than `limit`, the senior roles are the ones cut.
    """
    tokens = query_tokens(canonicalize(query))
    if not tokens:
        return jobs[:limit]
    patterns = [_word_pattern(t) for t in tokens]
    scored = []
    for job in jobs:
        title, description = canonicalize(job["title"]).lower(), canonicalize(job["description"]).lower()
        score = 0.0
        for pattern in patterns:
            if pattern.search(title):
                score += 1
            elif pattern.search(description):
                score += 0.5
        if score >= 0.5 * len(tokens):
            scored.append((score, job))
    scored.sort(key=lambda pair: (-pair[0], _seniority_rank(pair[1]["title"])))
    return [job for _, job in scored[:limit]]


# ---------- Greenhouse ----------

def normalize_greenhouse_job(raw: dict, token: str, company: str) -> Job | None:
    """Flattens one Greenhouse job. Its `content` is HTML with the tags escaped as entities."""
    location_name = _clean((raw.get("location") or {}).get("name"))
    offices = raw.get("offices") or []
    office_name = _clean(offices[0].get("name")) if offices and isinstance(offices[0], dict) else ""
    description = html_to_text(html.unescape(_clean(raw.get("content"))))[:MAX_DESCRIPTION_CHARS]
    job = {
        "source": "greenhouse",
        "external_id": f"{token}:{_clean(raw.get('id'))}",
        "title": _clean(raw.get("title")),
        "company": company,
        "location": location_name or office_name or "Not specified",
        "description": description,
        "url": _clean(raw.get("absolute_url")),
        "description_complete": True,
    }
    if not (_clean(raw.get("id")) and job["title"] and job["url"]):
        return None
    return _fit_columns(job)


def _greenhouse_location_text(raw: dict) -> str:
    parts = [_clean((raw.get("location") or {}).get("name"))]
    for office in raw.get("offices") or []:
        if isinstance(office, dict):
            parts += [_clean(office.get("name")), _clean(office.get("location"))]
    return " ".join(parts)


def _load_greenhouse_board(token: str, company: str) -> list[Job]:
    response = httpx.get(
        GREENHOUSE_URL.format(token=token), params={"content": "true"}, timeout=REQUEST_TIMEOUT_SECONDS
    )
    response.raise_for_status()
    jobs = []
    for raw in response.json().get("jobs", []):
        if isinstance(raw, dict) and is_india_or_remote(_greenhouse_location_text(raw)):
            job = normalize_greenhouse_job(raw, token, company)
            if job:
                jobs.append(job)
    return jobs


# ---------- Lever ----------

def _lever_description(raw: dict) -> str:
    """Builds the full text: intro, each list (usually responsibilities and requirements), closing."""
    intro = _clean(raw.get("descriptionPlain")) or html_to_text(_clean(raw.get("description")))
    sections = [intro]
    for item in raw.get("lists") or []:
        if isinstance(item, dict):
            sections.append(f"{_clean(item.get('text'))}\n{html_to_text(_clean(item.get('content')))}")
    sections.append(_clean(raw.get("additionalPlain")) or html_to_text(_clean(raw.get("additional"))))
    return "\n\n".join(s.strip() for s in sections if s.strip())[:MAX_DESCRIPTION_CHARS]


def normalize_lever_job(raw: dict, token: str, company: str) -> Job | None:
    categories = raw.get("categories") or {}
    all_locations = [_clean(x) for x in categories.get("allLocations") or []]
    location = _clean(categories.get("location")) or ", ".join(x for x in all_locations if x)
    job = {
        "source": "lever",
        "external_id": f"{token}:{_clean(raw.get('id'))}",
        "title": _clean(raw.get("text")),
        "company": company,
        "location": location or ("Remote" if _clean(raw.get("workplaceType")) == "remote" else "Not specified"),
        "description": _lever_description(raw),
        "url": _clean(raw.get("hostedUrl")) or _clean(raw.get("applyUrl")),
        "description_complete": True,
    }
    if not (_clean(raw.get("id")) and job["title"] and job["url"]):
        return None
    return _fit_columns(job)


def _lever_location_text(raw: dict) -> str:
    categories = raw.get("categories") or {}
    parts = [_clean(categories.get("location")), _clean(raw.get("workplaceType"))]
    parts += [_clean(x) for x in categories.get("allLocations") or []]
    return " ".join(parts)


def _load_lever_board(token: str, company: str) -> list[Job]:
    response = httpx.get(
        LEVER_URL.format(token=token), params={"mode": "json"}, timeout=REQUEST_TIMEOUT_SECONDS
    )
    response.raise_for_status()
    postings = response.json()
    jobs = []
    for raw in postings if isinstance(postings, list) else []:
        if not isinstance(raw, dict):
            continue
        in_india = _clean(raw.get("country")).upper() == "IN" or is_india_or_remote(_lever_location_text(raw))
        if in_india:
            job = normalize_lever_job(raw, token, company)
            if job:
                jobs.append(job)
    return jobs


# ---------- reading many boards, with a short in-memory cache ----------

_board_cache: dict[str, tuple[float, list[Job]]] = {}
_cache_lock = threading.Lock()


def _read_board(kind: str, token: str, company: str, loader: Callable[[str, str], list[Job]]) -> list[Job]:
    """Returns one company's India/remote jobs, from memory if read recently. Failures give []."""
    if not TOKEN_PATTERN.match(token):
        logger.warning("%s: ignoring invalid board token %r", kind, token)
        return []
    key = f"{kind}:{token}"
    with _cache_lock:
        hit = _board_cache.get(key)
        if hit and time.monotonic() - hit[0] < BOARD_CACHE_SECONDS:
            return hit[1]
    try:
        jobs = loader(token, company)
    except Exception as error:  # one broken or missing board must not break the search
        logger.warning("%s board %r failed: %s", kind, token, type(error).__name__)
        return []
    with _cache_lock:
        _board_cache[key] = (time.monotonic(), jobs)
    return jobs


def _fetch_boards(kind: str, boards: dict[str, str], loader, query: str, location: str) -> list[Job]:
    if not boards:
        return []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        results = pool.map(lambda item: _read_board(kind, item[0], item[1], loader), boards.items())
        jobs = [job for board_jobs in results for job in board_jobs]
    jobs = [job for job in jobs if matches_user_location(job["location"], location)]
    # Copies, so later steps (ranking adds scores to each job) never change what is kept in memory.
    return [dict(job) for job in select_relevant(jobs, query)]


def fetch_greenhouse_jobs(query: str, location: str = "") -> list[Job]:
    return _fetch_boards("greenhouse", GREENHOUSE_BOARDS, _load_greenhouse_board, query, location)


def fetch_lever_jobs(query: str, location: str = "") -> list[Job]:
    return _fetch_boards("lever", LEVER_BOARDS, _load_lever_board, query, location)


# ---------- Himalayas (remote jobs) ----------

def _himalayas_country_codes(restrictions: Any) -> list[str]:
    codes = []
    for item in restrictions or []:
        code = item.get("alpha2") if isinstance(item, dict) else item
        if code:
            codes.append(str(code).upper())
    return codes


def normalize_himalayas_job(raw: dict) -> Job | None:
    """Flattens one Himalayas job. Returns None when it is restricted to countries without India."""
    restrictions = raw.get("locationRestrictions") or []
    codes = _himalayas_country_codes(restrictions)
    if codes and "IN" not in codes:
        return None  # an empty list means open to applicants worldwide
    if codes:
        names = [r.get("name", "") for r in restrictions if isinstance(r, dict)]
        location = "Remote (" + ", ".join(n for n in names if n) + ")"
    else:
        location = "Remote (worldwide)"
    job = {
        "source": "himalayas",
        "external_id": _clean(raw.get("guid")),
        "title": _clean(raw.get("title")),
        "company": _clean(raw.get("companyName")) or "Not specified",
        "location": location,
        "description": html_to_text(_clean(raw.get("description")))[:MAX_DESCRIPTION_CHARS],
        "url": _clean(raw.get("applicationLink")),  # Himalayas requires apply links to go through it
        "description_complete": True,
    }
    if not (job["external_id"] and job["title"] and job["url"]):
        return None
    return _fit_columns(job)


def fetch_himalayas_jobs(query: str, location: str = "") -> list[Job]:
    """Searches Himalayas for remote jobs open to applicants in India. `location` is not used."""
    response = httpx.get(
        HIMALAYAS_URL, params={"q": query, "country": "IN"}, timeout=REQUEST_TIMEOUT_SECONDS
    )
    if response.status_code != 200:
        logger.warning("Himalayas returned HTTP %s", response.status_code)
        return []
    raw_jobs = response.json().get("jobs", [])
    jobs = [normalize_himalayas_job(raw) for raw in raw_jobs if isinstance(raw, dict)]
    return [job for job in jobs if job]