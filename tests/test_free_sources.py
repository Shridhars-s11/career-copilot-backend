import html

import pytest

from app.tools import free_sources
from app.tools.filters import fits_fresher, min_years_required
from app.tools.free_sources import (
    html_to_text, is_india_or_remote, matches_user_location, normalize_greenhouse_job,
    normalize_himalayas_job, normalize_lever_job, query_tokens, select_relevant,
)


@pytest.fixture(autouse=True)
def clear_board_cache():
    free_sources._board_cache.clear()


# ---------- HTML to text ----------

def test_html_to_text_keeps_bullets_and_drops_tags_and_scripts():
    text = html_to_text("<p>About &amp; role</p><ul><li>Python</li><li>SQL</li></ul><script>evil()</script>")
    assert "About & role" in text
    assert "- Python" in text and "- SQL" in text
    assert "evil" not in text and "<" not in text


# ---------- India or remote ----------

@pytest.mark.parametrize("location", [
    "Bengaluru, Karnataka, India", "Bangalore", "Remote - India", "Remote", "Remote (APAC)",
    "Remote, Worldwide", "Hybrid - Pune", "Remote - US or India",
])
def test_locations_that_should_be_kept(location):
    assert is_india_or_remote(location) is True


@pytest.mark.parametrize("location", [
    "San Francisco, CA", "Remote - US", "Remote, Canada", "London, UK", "Remote (EMEA)", "", "Berlin",
])
def test_locations_that_should_be_dropped(location):
    assert is_india_or_remote(location) is False


def test_user_location_keeps_remote_and_same_city_even_with_alias():
    assert matches_user_location("Bengaluru, India", "Bangalore, Karnataka") is True
    assert matches_user_location("Remote - India", "Bengaluru") is True
    assert matches_user_location("Pune, India", "Bengaluru") is False
    assert matches_user_location("Pune, India", "") is True


# ---------- Greenhouse ----------

GREENHOUSE_RAW = {
    "id": 127817, "internal_job_id": 1, "title": "AI Engineer", "updated_at": "2026-12-01",
    "location": {"name": "Bengaluru"}, "absolute_url": "https://boards.greenhouse.io/acme/jobs/127817",
    "content": html.escape("<p>Build <b>LLM</b> apps.</p><ul><li>2+ years of experience</li></ul>"),
    "departments": [], "offices": [{"id": 1, "name": "Bengaluru Office", "location": "India"}],
}


def test_greenhouse_job_is_normalized_and_escaped_html_is_cleaned():
    job = normalize_greenhouse_job(GREENHOUSE_RAW, "acme", "Acme")
    assert job["source"] == "greenhouse"
    assert job["external_id"] == "acme:127817"
    assert job["company"] == "Acme" and job["location"] == "Bengaluru"
    assert "Build LLM apps." in job["description"]
    assert "&lt;" not in job["description"] and "<p>" not in job["description"]
    assert job["description_complete"] is True


def test_greenhouse_job_missing_required_fields_is_skipped():
    assert normalize_greenhouse_job({"id": 1, "title": "X"}, "acme", "Acme") is None


def test_long_descriptions_are_capped():
    raw = dict(GREENHOUSE_RAW, content=html.escape("<p>" + "word " * 5000 + "</p>"))
    assert len(normalize_greenhouse_job(raw, "acme", "Acme")["description"]) <= free_sources.MAX_DESCRIPTION_CHARS


# ---------- Lever ----------

LEVER_RAW = {
    "id": "abc-123", "text": "ML Engineer", "hostedUrl": "https://jobs.lever.co/acme/abc-123",
    "applyUrl": "https://jobs.lever.co/acme/abc-123/apply",
    "categories": {"location": "Bengaluru", "team": "AI", "allLocations": ["Bengaluru"]},
    "descriptionPlain": "Join our ML team.", "workplaceType": "hybrid", "country": "IN",
    "lists": [{"text": "Requirements", "content": "<li>3+ years of experience with Python</li>"}],
    "additionalPlain": "We value curiosity.",
}


def test_lever_description_includes_the_requirement_lists():
    job = normalize_lever_job(LEVER_RAW, "acme", "Acme")
    assert job["external_id"] == "acme:abc-123" and job["title"] == "ML Engineer"
    assert "Requirements" in job["description"] and "3+ years" in job["description"]
    assert job["url"].endswith("abc-123")


def test_requirements_hidden_in_lists_are_seen_by_the_fresher_filter():
    job = normalize_lever_job(LEVER_RAW, "acme", "Acme")
    assert min_years_required(job["description"]) == 3
    assert fits_fresher(job) is False


def test_lever_without_location_but_remote_workplace_is_remote():
    raw = dict(LEVER_RAW, categories={}, workplaceType="remote")
    assert normalize_lever_job(raw, "acme", "Acme")["location"] == "Remote"


# ---------- Himalayas ----------

HIMALAYAS_RAW = {
    "guid": "g-1", "title": "AI Engineer", "companyName": "RemoteCo", "description": "<p>Build agents</p>",
    "applicationLink": "https://himalayas.app/apply/g-1", "locationRestrictions": [],
}


def test_worldwide_himalayas_job_is_kept():
    job = normalize_himalayas_job(HIMALAYAS_RAW)
    assert job["location"] == "Remote (worldwide)" and job["external_id"] == "g-1"
    assert job["url"] == "https://himalayas.app/apply/g-1"


def test_himalayas_job_restricted_to_other_countries_is_dropped():
    raw = dict(HIMALAYAS_RAW, locationRestrictions=[{"alpha2": "US", "name": "United States"}])
    assert normalize_himalayas_job(raw) is None


def test_himalayas_job_that_lists_india_is_kept():
    raw = dict(HIMALAYAS_RAW, locationRestrictions=[{"alpha2": "US", "name": "US"}, {"alpha2": "IN", "name": "India"}])
    assert "India" in normalize_himalayas_job(raw)["location"]


# ---------- relevance ----------

def make(title, description=""):
    return {"title": title, "description": description}


def test_query_tokens_drop_filler_words():
    assert query_tokens("AI engineer jobs in India for freshers") == ["ai", "engineer"]


def test_select_relevant_ranks_title_matches_first_and_drops_unrelated():
    jobs = [make("Office Manager"), make("Software Engineer"), make("AI Engineer"), make("Chef", "we need an ai")]
    titles = [j["title"] for j in select_relevant(jobs, "AI engineer")]
    assert titles[0] == "AI Engineer"
    assert "Office Manager" not in titles and "Chef" not in titles


def test_select_relevant_matches_whole_words_only():
    assert select_relevant([make("Maintain systems")], "AI") == []


def test_junior_titles_come_before_senior_ones_when_relevance_ties():
    jobs = [make("Senior AI Engineer"), make("Staff AI Engineer"), make("AI Engineer"), make("AI Engineer Intern")]
    titles = [j["title"] for j in select_relevant(jobs, "AI engineer")]
    assert titles == ["AI Engineer Intern", "AI Engineer", "Senior AI Engineer", "Staff AI Engineer"]


def test_when_the_limit_cuts_jobs_the_senior_ones_go_first():
    jobs = [make(f"Senior AI Engineer {i}") for i in range(5)] + [make("AI Engineer")]
    assert [j["title"] for j in select_relevant(jobs, "AI engineer", limit=1)] == ["AI Engineer"]


def test_better_relevance_still_beats_a_junior_title():
    jobs = [make("Intern", "we use ai"), make("Senior AI Engineer")]
    assert select_relevant(jobs, "AI engineer", limit=1)[0]["title"] == "Senior AI Engineer"


def test_select_relevant_respects_the_limit():
    jobs = [make(f"AI Engineer {i}") for i in range(50)]
    assert len(select_relevant(jobs, "AI engineer", limit=5)) == 5


# ---------- reading boards: failures, cache, copies ----------

class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload, self.status_code = payload, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def test_one_failing_board_does_not_break_the_others(monkeypatch):
    monkeypatch.setattr(free_sources, "GREENHOUSE_BOARDS", {"good": "Good Co", "gone": "Gone Co"})

    def fake_get(url, **kwargs):
        if "gone" in url:
            return FakeResponse({}, status=404)
        return FakeResponse({"jobs": [GREENHOUSE_RAW]})

    monkeypatch.setattr(free_sources.httpx, "get", fake_get)
    jobs = free_sources.fetch_greenhouse_jobs("AI engineer", "Bengaluru")
    assert [j["company"] for j in jobs] == ["Good Co"]


def test_boards_are_cached_and_callers_get_copies(monkeypatch):
    monkeypatch.setattr(free_sources, "GREENHOUSE_BOARDS", {"acme": "Acme"})
    calls = []

    def fake_get(url, **kwargs):
        calls.append(url)
        return FakeResponse({"jobs": [GREENHOUSE_RAW]})

    monkeypatch.setattr(free_sources.httpx, "get", fake_get)
    first = free_sources.fetch_greenhouse_jobs("AI engineer", "")
    first[0]["match_score"] = 0.9            # what ranking does to a job
    second = free_sources.fetch_greenhouse_jobs("AI engineer", "")
    assert len(calls) == 1                    # second search used memory, not the network
    assert "match_score" not in second[0]     # and was not affected by the first search's changes


def test_jobs_outside_india_are_not_kept(monkeypatch):
    monkeypatch.setattr(free_sources, "GREENHOUSE_BOARDS", {"acme": "Acme"})
    us_job = dict(GREENHOUSE_RAW, id=2, location={"name": "San Francisco, CA"}, offices=[])
    monkeypatch.setattr(free_sources.httpx, "get", lambda url, **kw: FakeResponse({"jobs": [us_job]}))
    assert free_sources.fetch_greenhouse_jobs("AI engineer", "") == []


def test_invalid_board_token_is_ignored_without_any_request(monkeypatch):
    monkeypatch.setattr(free_sources, "LEVER_BOARDS", {"../../etc": "Bad"})
    monkeypatch.setattr(free_sources.httpx, "get", lambda *a, **k: pytest.fail("should not be called"))
    assert free_sources.fetch_lever_jobs("engineer", "") == []


def test_himalayas_failure_returns_no_jobs(monkeypatch):
    monkeypatch.setattr(free_sources.httpx, "get", lambda url, **kw: FakeResponse({}, status=429))
    assert free_sources.fetch_himalayas_jobs("AI engineer") == []


# ---------- values must fit the database columns ----------

def test_a_long_country_list_is_shortened_to_fit_the_location_column():
    countries = [{"alpha2": "IN", "name": "India"}] + [{"alpha2": "US", "name": "United States"}] * 40
    job = normalize_himalayas_job(dict(HIMALAYAS_RAW, locationRestrictions=countries))
    assert len(job["location"]) <= 200 and job["location"].startswith("Remote (India")


def test_a_long_title_is_shortened():
    job = normalize_lever_job(dict(LEVER_RAW, text="Engineer " * 60), "acme", "Acme")
    assert len(job["title"]) <= 300


def test_a_job_with_an_oversized_link_is_skipped():
    raw = dict(GREENHOUSE_RAW, absolute_url="https://example.com/" + "a" * 600)
    assert normalize_greenhouse_job(raw, "acme", "Acme") is None