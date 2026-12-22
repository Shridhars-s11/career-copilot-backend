FABRICATION_RED_FLAGS = [
    "years of experience", "extensive experience", "senior",
    "led a team", "managed a team", "proven track record",
    "expert in", "10+ years",
]

INJECTION_RED_FLAGS = [
    "ignore previous instructions", "ignore all previous",
    "system:", "you are now", "disregard the above", "new instructions:",
]


def _normalize(text: str) -> str:
    """Lower-cases and collapses every run of whitespace (spaces, tabs, newlines) into one space."""
    return " ".join(str(text).lower().split())


def check_resume_honesty(tailored_summary: str) -> dict:
    """Checks a tailored resume summary for fabricated-seniority red flags.
    Returns {"passed": bool, "flagged_terms": [...]}"""
    cleaned = _normalize(tailored_summary)
    flagged_terms = [term for term in FABRICATION_RED_FLAGS if term in cleaned]
    return {"passed": len(flagged_terms) == 0, "flagged_terms": flagged_terms}


def check_prompt_injection(external_text: str) -> dict:
    """Checks external text (e.g. a job description) for prompt-injection
    attempts before it's included in an LLM prompt.
    Returns {"passed": bool, "flagged_terms": [...]}"""
    cleaned = _normalize(external_text)
    flagged_terms = [term for term in INJECTION_RED_FLAGS if term in cleaned]
    return {"passed": len(flagged_terms) == 0, "flagged_terms": flagged_terms}


def check_no_invented_content(original_profile: dict, tailored_profile: dict) -> dict:
    """Checks that tailoring only reordered or selected what the candidate already has.
    Any skill or project name in the tailored profile that is not in the original is flagged.
    Returns {"passed": bool, "flagged_terms": ["skill: X", "project: Y", ...]}"""
    original_skills = {_normalize(s) for s in original_profile.get("skills") or []}
    original_projects = {_normalize(p.get("name", "")) for p in original_profile.get("projects") or []}

    flagged_terms = []
    for skill in tailored_profile.get("skills") or []:
        if _normalize(skill) not in original_skills:
            flagged_terms.append(f"skill: {skill}")
    for project in tailored_profile.get("projects") or []:
        if _normalize(project.get("name", "")) not in original_projects:
            flagged_terms.append(f"project: {project.get('name', '')}")
    return {"passed": len(flagged_terms) == 0, "flagged_terms": flagged_terms}