"""Turns text into vectors with the Gemini API, so no model has to fit in the server's memory."""

from functools import lru_cache

from google import genai
from google.genai import types

MODEL = "gemini-embedding-001"
DIMENSIONS = 768
MAX_CHARS = 2000  # about 500 tokens: keeps one search well under the per-minute token limit
CACHE_SIZE = 500

_cache: dict[tuple[str, str], list[float]] = {}


@lru_cache(maxsize=1)
def _client() -> genai.Client:
    """Created on first use, so importing this file needs no API key."""
    return genai.Client(http_options=types.HttpOptions(timeout=15_000))  # milliseconds


def embed_texts(texts: list[str], task_type: str) -> list[list[float]]:
    """Returns one vector per text, in the same order, using a single API call.

    task_type is "RETRIEVAL_QUERY" for the candidate profile and "RETRIEVAL_DOCUMENT" for jobs.
    Raises if the API call fails.
    """
    keys = [(task_type, text[:MAX_CHARS]) for text in texts]
    missing = list(dict.fromkeys(key for key in keys if key not in _cache))

    if missing:
        result = _client().models.embed_content(
            model=MODEL,
            contents=[text for _, text in missing],
            config=types.EmbedContentConfig(task_type=task_type, output_dimensionality=DIMENSIONS),
        )
        if len(_cache) + len(missing) > CACHE_SIZE:
            _cache.clear()
        _cache.update({key: e.values for key, e in zip(missing, result.embeddings, strict=True)})

    return [_cache[key] for key in keys]