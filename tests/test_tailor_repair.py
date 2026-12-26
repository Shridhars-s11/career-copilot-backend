from app.guardrails.tailor_repair import repair_tailored

ORIGINAL = {
    "skills": ["Python", "Docker", "PostgreSQL + pgvector"],
    "projects": [
        {"name": "Resume Bot", "description": "old one", "tech_used": ["Python"]},
        {"name": "Earnings Agent — RAG System", "description": "old two", "tech_used": ["Docker"]},
    ],
}


def test_invented_skills_are_dropped_and_nothing_real_is_lost():
    result = repair_tailored(ORIGINAL, {"skills": ["PostgreSQL", "Backend Development", "Python"]})
    assert result["skills"] == ["PostgreSQL + pgvector", "Python", "Docker"]


def test_a_renamed_project_keeps_its_real_name_and_tech():
    tailored = {"projects": [
        {"name": "Earnings Agent — Backend & Containerization", "description": "new two", "tech_used": ["Kubernetes"]},
        {"name": "Made Up Project", "description": "x"},
    ]}
    first, second = repair_tailored(ORIGINAL, tailored)["projects"]
    assert first == {"name": "Earnings Agent — RAG System", "description": "new two", "tech_used": ["Docker"]}
    assert second == ORIGINAL["projects"][0]


def test_an_empty_answer_keeps_the_original():
    result = repair_tailored(ORIGINAL, {})
    assert result["skills"] == ORIGINAL["skills"] and result["projects"] == ORIGINAL["projects"]