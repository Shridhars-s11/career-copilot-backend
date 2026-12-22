import logging
import time
from typing import TypedDict

from langgraph.graph import StateGraph, END, START

from app.tools.job_sources import fetch_all_jobs
from app.tools.filters import filter_jobs
from app.tools.matching import rank_jobs
from app.tools.budget import SearchBudgetExhausted, available_sources, record_calls
from app.tools.search_cache import get_cached_jobs, cache_jobs
from app.tools.query_terms import clean_query
from app.db.batch import save_matches
from app.db.session import SessionLocal
from app.guardrails.policies import check_prompt_injection

logger = logging.getLogger(__name__)


class JobFinderState(TypedDict):
    profile_text: str
    skills: list[str]
    query: str
    resume_id: int
    matched_jobs: list[dict]
    location: str
    experience_level: str


def load_job_pool(query: str, location: str) -> list[dict]:
    """Returns jobs for this search: from the cache if fresh, otherwise from the APIs within budget.

    Database sessions are kept short and closed before the slow API calls, so no connection
    sits idle while we wait on the network.
    """
    with SessionLocal() as db:
        cached = get_cached_jobs(db, query, location)
        if cached is not None:
            logger.info("Search cache hit for %r in %r", query, location)
            return cached
        sources = available_sources(db)

    if not sources:
        raise SearchBudgetExhausted("Monthly API budget is used up for every job source")

    jobs = fetch_all_jobs(query, location, sources)

    with SessionLocal() as db:
        record_calls(db, sources)
        cache_jobs(db, query, location, jobs)
    return jobs


def job_finder_node(state: JobFinderState) -> JobFinderState:
    t0 = time.perf_counter()
    query = clean_query(state["query"])
    jobs = load_job_pool(query, state.get("location", ""))
    t1 = time.perf_counter() 

    # Cheap checks first: dropping jobs before ranking saves embedding work on jobs we'd discard anyway.
    jobs = filter_jobs(jobs, state.get("experience_level", "any"))
    jobs = [job for job in jobs if check_prompt_injection(job["description"])["passed"]]

    top_jobs = rank_jobs(state["profile_text"], state["skills"], jobs, top_n=10)
    t2 = time.perf_counter()

    with SessionLocal() as db:
        save_matches(db, top_jobs, state["resume_id"])

    t3 = time.perf_counter()
    logger.info("Timing: fetch %.1fs, rank %.1fs, save %.1fs", t1 - t0, t2 - t1, t3 - t2)

    state["matched_jobs"] = top_jobs
    return state


graph = StateGraph(JobFinderState)
graph.add_node("job_finder", job_finder_node)
graph.add_edge(START, "job_finder")
graph.add_edge("job_finder", END)
app = graph.compile()