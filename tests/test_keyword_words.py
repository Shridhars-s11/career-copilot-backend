import pytest

from app.tools.matching import keyword_score


@pytest.mark.parametrize("skill, text", [
    ("Java", "We use JavaScript"),
    ("Go", "A good engineer"),
    ("R", "Our React team"),
    ("C", "Strong C++ and C# skills"),
    ("SQL", "NoSQL stores"),
    ("AI", "Send us an email"),
])
def test_skill_inside_another_word_does_not_count(skill, text):
    assert keyword_score(text, [skill]) == 0.0


@pytest.mark.parametrize("skill, text", [
    ("Java", "Java, Spring"),
    ("Go", "Experience in Go."),
    ("C++", "Modern C++ required"),
    ("C#", "C# developer"),
    ("Node.js", "APIs in Node.js."),
    (".NET", "Built on .NET"),
    ("LLM", "Work with LLMs"),
    ("REST API", "Design REST APIs"),
    ("python", "PYTHON/FastAPI"),
    ("scikit-learn", "uses scikit-learn daily"),
])
def test_real_mentions_count(skill, text):
    assert keyword_score(text, [skill]) == 1.0


def test_score_is_the_fraction_of_skills_found():
    assert keyword_score("We need a Python developer", ["Python", "FastAPI", "Docker"]) == pytest.approx(1 / 3)