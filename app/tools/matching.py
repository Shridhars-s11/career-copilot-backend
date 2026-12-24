"""Ranks fetched jobs against a candidate profile using semantic + keyword matching."""

import re,logging

import numpy as np

from app.tools.embeddings import embed_texts
from app.tools.query_terms import canonicalize

SEMANTIC_WEIGHT = 0.7
KEYWORD_WEIGHT = 0.3
MAX_JOBS_TO_EMBED = 12
logger = logging.getLogger(__name__)
# Score lost by jobs whose description was cut off by the source. Their requirements can't be
# checked and their match is judged on partial text, so they rank below comparable full postings.
INCOMPLETE_DESCRIPTION_PENALTY = 0.15


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Returns a score from -1 to 1 -- higher means more similar in meaning."""
    a = np.array(vec_a)
    b = np.array(vec_b)
    denominator = np.linalg.norm(a) * np.linalg.norm(b)
    if denominator == 0:
        return 0.0
    return float(np.dot(a, b) / denominator)


def normalize_skills(skills: list[str]) -> list[str]:
    """Splits comma-separated entries, trims whitespace, and drops empty items."""
    return [part.strip() for item in skills for part in item.split(",") if part.strip()]


def _skill_pattern(skill: str) -> re.Pattern:
    """Matches `skill` only as a whole word, so "Java" doesn't match "JavaScript".

    "+" and "#" count as part of a word, so "C" doesn't match "C++" or "C#". A plural "s" is
    allowed on longer skills ("LLM" matches "LLMs").
    """
    plural = "s?" if len(skill) >= 3 and skill[-1].isalpha() else ""
    return re.compile(rf"(?<![a-z0-9]){re.escape(skill.lower())}{plural}(?![a-z0-9+#])")


def keyword_score(description: str, skills: list[str]) -> float:
    """Returns the fraction of `skills` that appear as whole words in `description`."""
    if not skills:
        return 0.0
    text = canonicalize(description)
    matched = sum(1 for skill in skills if _skill_pattern(canonicalize(skill)).search(text))
    return matched / len(skills)


def rank_jobs(
    profile_text: str, skills: list[str], jobs: list[dict], top_n: int = 10
) -> list[dict]:
    """Returns the top_n jobs, best first, ranked by a blend of semantic + keyword match.

    Each returned job dict gets 'semantic_score', 'keyword_score' and 'match_score' keys added.
    When skills are given, jobs that mention none of them are dropped. If the embedding API
    fails, jobs are ranked by keywords alone.
    """
    skills = normalize_skills(skills)
    for job in jobs:
        job["keyword_score"] = keyword_score(job["description"], skills)

    # Only the best keyword matches are sent to the API, to stay inside its limits.
    jobs = sorted(jobs, key=lambda job: job["keyword_score"], reverse=True)[:MAX_JOBS_TO_EMBED]
    if skills:
        jobs = [job for job in jobs if job["keyword_score"] > 0]
    if not jobs:
        return []

    try:
        profile_vector = embed_texts([profile_text], "RETRIEVAL_QUERY")[0]
        job_vectors = embed_texts([job["description"] for job in jobs], "RETRIEVAL_DOCUMENT")
    except Exception as error:  # a rate limit or outage must not break the search
        logger.warning("Embedding failed, ranking by keywords only: %s", error)
        profile_vector, job_vectors = None, [None] * len(jobs)

    for job, vector in zip(jobs, job_vectors):
        if vector is None:
            job["semantic_score"] = 0.0
            job.pop("embedding", None)
            score = job["keyword_score"]
        else:
            job["embedding"] = vector
            job["semantic_score"] = cosine_similarity(profile_vector, vector)
            score = (
                SEMANTIC_WEIGHT * job["semantic_score"] + KEYWORD_WEIGHT * job["keyword_score"]
            )
        if not job.get("description_complete", True):
            score -= INCOMPLETE_DESCRIPTION_PENALTY
        job["match_score"] = score

    jobs.sort(key=lambda job: job["match_score"], reverse=True)
    return jobs[:top_n]