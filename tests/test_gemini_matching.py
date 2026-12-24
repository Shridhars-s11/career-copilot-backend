from types import SimpleNamespace

import pytest

from app.tools import embeddings, matching


class FakeModels:
    def __init__(self):
        self.calls = []

    def embed_content(self, model, contents, config):
        self.calls.append(contents)
        vectors = [[1.0, 0.0] if "python" in t.lower() else [0.0, 1.0] for t in contents]
        return SimpleNamespace(embeddings=[SimpleNamespace(values=v) for v in vectors])


@pytest.fixture
def api(monkeypatch):
    models = FakeModels()
    monkeypatch.setattr(embeddings, "_client", lambda: SimpleNamespace(models=models))
    embeddings._cache.clear()
    return models


def job(description):
    return {"description": description}


def test_all_jobs_go_in_one_call_and_the_closest_is_first(api):
    ranked = matching.rank_jobs("Python developer", ["SQL"], [job("Java SQL"), job("Python SQL")])
    assert ranked[0]["description"] == "Python SQL"
    assert len(api.calls) == 2  # one for the profile, one for all the jobs


def test_the_same_text_is_not_sent_twice(api):
    for _ in range(2):
        matching.rank_jobs("Python developer", [], [job("Python role")])
    assert len(api.calls) == 2


def test_long_text_is_shortened(api):
    matching.rank_jobs("p" * 9000, [], [job("j" * 9000)])
    assert all(len(text) == embeddings.MAX_CHARS for call in api.calls for text in call)


def test_keyword_ranking_is_used_when_the_api_fails(api, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("429 quota")

    monkeypatch.setattr(api, "embed_content", fail)
    ranked = matching.rank_jobs("x", ["SQL", "Python"], [job("SQL"), job("SQL and Python")])
    assert [j["match_score"] for j in ranked] == [1.0, 0.5]
    assert all("embedding" not in j for j in ranked)