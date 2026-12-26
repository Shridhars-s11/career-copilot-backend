"""Makes a tailored profile safe by construction: the model may only reorder and reword.

Skill names, project names and tech stacks always come from the original profile.
"""

import re


def _norm(text: str) -> str:
    return " ".join(str(text).lower().split())


def _skill_keys(skill: str) -> set[str]:
    """The full skill plus its parts, so "PostgreSQL" finds "PostgreSQL + pgvector"."""
    parts = re.split(r"\s\+\s|[(),/]", skill)
    return {_norm(part) for part in [skill, *parts] if part.strip()}


def _title(name: str) -> str:
    """The project name without its subtitle: "Agent — RAG System" -> "agent"."""
    return _norm(re.split(r"\s[—–\-|]\s|:", name)[0])


def _reorder(original: list, wanted: list, matches) -> list[tuple]:
    """Pairs of (original item, model item or None): the model's order first, the rest after."""
    left = list(original)
    ordered = []
    for choice in wanted:
        found = next((item for item in left if matches(item, choice)), None)
        if found is not None:  # anything not in the original is dropped
            left.remove(found)
            ordered.append((found, choice))
    return ordered + [(item, None) for item in left]


def repair_tailored(original: dict, tailored: dict) -> dict:
    """Returns `tailored` with every skill, project and tech stack taken from `original`."""
    skills = _reorder(
        original.get("skills") or [],
        tailored.get("skills") or [],
        lambda skill, choice: _norm(choice) in _skill_keys(skill),
    )
    projects = _reorder(
        original.get("projects") or [],
        [p for p in tailored.get("projects") or [] if p.get("name")],
        lambda project, choice: _title(project.get("name", "")) == _title(choice["name"]),
    )
    return {
        **tailored,
        "skills": [skill for skill, _ in skills],
        "projects": [
            {**project, "description": (choice or {}).get("description") or project.get("description", "")}
            for project, choice in projects
        ],
    }