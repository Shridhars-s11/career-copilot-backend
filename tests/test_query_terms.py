import pytest

from app.tools.free_sources import select_relevant
from app.tools.matching import keyword_score
from app.tools.query_terms import canonicalize, clean_query


@pytest.mark.parametrize("typed, expected", [
    ("AI enigneer", "ai engineer"),
    ("Artificial Intelligence Engineer", "ai engineer"),
    ("artifical intelligence developr", "ai developer"),
    ("Machine-Learning engineer", "ml engineer"),
    ("Generative AI  engineer", "genai engineer"),
])
def test_clean_query(typed, expected):
    assert clean_query(typed) == expected


@pytest.mark.parametrize("query", ["java developer", "data analyst", "react designer", "sales executive"])
def test_correct_words_are_left_alone(query):
    assert clean_query(query) == query


def test_canonicalize_handles_plurals_and_hyphens():
    assert canonicalize("Large-Language Models") == "llm"


def test_a_spelled_out_title_matches_a_short_query():
    jobs = [{"title": "Artificial Intelligence Engineer", "description": ""}]
    assert select_relevant(jobs, "ai engineer") == jobs


def test_skills_match_either_wording():
    assert keyword_score("Experience in machine learning", ["ML"]) == 1.0
    assert keyword_score("Strong ML background", ["Machine Learning"]) == 1.0