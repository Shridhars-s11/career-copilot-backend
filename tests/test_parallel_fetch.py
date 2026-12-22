import threading

from app.tools import job_sources


def test_sources_run_at_the_same_time_and_keep_their_order(monkeypatch):
    # Both fetchers wait for each other: this only finishes if they really run in parallel.
    barrier = threading.Barrier(2, timeout=5)

    def make(name):
        def fetch(query, location):
            barrier.wait()
            return [{"source": name}]
        return fetch

    monkeypatch.setattr(job_sources, "SOURCE_FETCHERS", {"one": make("one"), "two": make("two")})
    assert [j["source"] for j in job_sources.fetch_all_jobs("ai")] == ["one", "two"]


def test_one_failing_source_does_not_lose_the_others(monkeypatch):
    def broken(query, location):
        raise RuntimeError("boom")

    monkeypatch.setattr(job_sources, "SOURCE_FETCHERS", {"bad": broken, "ok": lambda q, l: [{"source": "ok"}]})
    assert job_sources.fetch_all_jobs("ai") == [{"source": "ok"}]


def test_no_chosen_sources_gives_no_jobs():
    assert job_sources.fetch_all_jobs("ai", "", []) == []