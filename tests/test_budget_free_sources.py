from app.tools import budget


def test_free_sources_are_always_available(monkeypatch):
    monkeypatch.setattr(budget, "get_api_usage", lambda db, source, month: 10**9)  # paid budgets all spent
    assert budget.available_sources(db=None) == list(budget.FREE_SOURCES)


def test_paid_sources_with_budget_come_first(monkeypatch):
    monkeypatch.setattr(budget, "get_api_usage", lambda db, source, month: 0)
    assert budget.available_sources(db=None) == ["adzuna", "jsearch", "greenhouse", "lever", "himalayas"]


def test_only_paid_sources_are_counted(monkeypatch):
    recorded = []
    monkeypatch.setattr(budget, "record_api_call", lambda db, source, month: recorded.append(source))
    budget.record_calls(db=None, sources=["adzuna", "greenhouse", "himalayas", "jsearch"])
    assert recorded == ["adzuna", "jsearch"]