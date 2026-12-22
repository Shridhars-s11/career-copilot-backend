"""Treats different wordings of the same thing as equal, and fixes typos in the user's search."""

import difflib
import re

# (long form, short form). Order matters: "artificial intelligence" becomes "ai" first, so that
# "generative artificial intelligence" can then become "genai".
SYNONYMS = [
    (r"artificial[\s-]+intelligence", "ai"),
    (r"machine[\s-]+learning", "ml"),
    (r"large[\s-]+language[\s-]+models?", "llm"),
    (r"natural[\s-]+language[\s-]+processing", "nlp"),
    (r"retrieval[\s-]+augmented[\s-]+generation", "rag"),
    (r"(?:generative|gen)[\s-]+ai", "genai"),
]
_SYNONYM_PATTERNS = [(re.compile(rf"\b{long}\b"), short) for long, short in SYNONYMS]

# Words a typo can be corrected to. Add to this list as you notice new typos.
KNOWN_WORDS = [
    "engineer", "engineering", "developer", "scientist", "science", "analyst", "analytics",
    "artificial", "intelligence", "machine", "learning", "software", "python", "intern",
    "internship", "research", "generative", "language", "backend", "frontend",
]
TYPO_SIMILARITY = 0.8  # 0 to 1: higher means only very close spellings are corrected


def canonicalize(text: str) -> str:
    """Lower-cases `text` and replaces long forms with their short form."""
    text = text.lower()
    for pattern, short in _SYNONYM_PATTERNS:
        text = pattern.sub(short, text)
    return text


def _fix_word(match: re.Match) -> str:
    word = match.group(0)
    if len(word) < 5 or word in KNOWN_WORDS:  # short words are too easy to "correct" wrongly
        return word
    close = difflib.get_close_matches(word, KNOWN_WORDS, n=1, cutoff=TYPO_SIMILARITY)
    return close[0] if close else word


def clean_query(query: str) -> str:
    """Fixes typos in the user's search words, then applies the short forms."""
    fixed = re.sub(r"[a-z]+", _fix_word, query.lower())
    return " ".join(canonicalize(fixed).split())