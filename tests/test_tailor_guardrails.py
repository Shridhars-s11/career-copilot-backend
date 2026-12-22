"""Tests for check_no_invented_content: tailoring may reorder or select, never invent."""

from app.guardrails.policies import check_no_invented_content

ORIGINAL = {
    "skills": ["Python", "FastAPI", "SQL", "LangChain"],
    "projects": [
        {"name": "Career Copilot", "description": "Job finder", "tech_used": ["FastAPI"]},
        {"name": "Earnings Agent", "description": "RAG over filings", "tech_used": ["LangGraph"]},
    ],
}


def test_unchanged_profile_passes():
    assert check_no_invented_content(ORIGINAL, ORIGINAL) == {"passed": True, "flagged_terms": []}


def test_reordering_and_dropping_is_allowed():
    tailored = {
        "skills": ["LangChain", "Python"],  # reordered, some dropped
        "projects": [ORIGINAL["projects"][1]],
    }
    assert check_no_invented_content(ORIGINAL, tailored)["passed"] is True


def test_invented_skill_is_flagged():
    tailored = {"skills": ["Python", "Kubernetes"], "projects": []}
    result = check_no_invented_content(ORIGINAL, tailored)
    assert result["passed"] is False
    assert result["flagged_terms"] == ["skill: Kubernetes"]


def test_invented_project_is_flagged():
    tailored = {"skills": ["Python"], "projects": [{"name": "Payments Platform at Acme"}]}
    result = check_no_invented_content(ORIGINAL, tailored)
    assert result["passed"] is False
    assert result["flagged_terms"] == ["project: Payments Platform at Acme"]


def test_case_and_spacing_differences_are_not_treated_as_invention():
    tailored = {"skills": ["python", "  FastAPI "], "projects": [{"name": "career   copilot"}]}
    assert check_no_invented_content(ORIGINAL, tailored)["passed"] is True


def test_missing_or_null_fields_do_not_crash():
    assert check_no_invented_content({}, {})["passed"] is True
    assert check_no_invented_content({"skills": None}, {"skills": None, "projects": None})["passed"] is True
    # an original with nothing means ANY tailored skill is invented
    assert check_no_invented_content({}, {"skills": ["Python"]})["passed"] is False


def test_all_invented_items_are_reported_not_just_the_first():
    tailored = {"skills": ["Go", "Rust"], "projects": []}
    assert check_no_invented_content(ORIGINAL, tailored)["flagged_terms"] == ["skill: Go", "skill: Rust"]