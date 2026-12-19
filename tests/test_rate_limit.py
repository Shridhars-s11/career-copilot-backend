from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.guardrails.rate_limit import SlidingWindowLimiter, rate_limit


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_allows_up_to_the_limit_then_blocks():
    clock = FakeClock()
    limiter = SlidingWindowLimiter(max_calls=3, window_seconds=60, clock=clock)
    assert [limiter.check("a") for _ in range(3)] == [0.0, 0.0, 0.0]
    wait = limiter.check("a")
    assert wait == pytest.approx(60)


def test_visitors_are_counted_separately():
    limiter = SlidingWindowLimiter(max_calls=1, window_seconds=60, clock=FakeClock())
    assert limiter.check("a") == 0.0
    assert limiter.check("b") == 0.0
    assert limiter.check("a") > 0


def test_calls_are_allowed_again_after_the_window():
    clock = FakeClock()
    limiter = SlidingWindowLimiter(max_calls=1, window_seconds=60, clock=clock)
    limiter.check("a")
    clock.now += 30
    assert limiter.check("a") == pytest.approx(30)  # still blocked, 30 seconds left
    clock.now += 31
    assert limiter.check("a") == 0.0


def test_blocked_calls_do_not_extend_the_block():
    clock = FakeClock()
    limiter = SlidingWindowLimiter(max_calls=1, window_seconds=60, clock=clock)
    limiter.check("a")
    for _ in range(10):
        clock.now += 5
        limiter.check("a")  # hammering while blocked
    clock.now += 11  # 61 seconds after the one allowed call
    assert limiter.check("a") == 0.0


def test_dependency_raises_429_with_retry_after():
    dependency = rate_limit(1, 60, "searches")
    request = SimpleNamespace(client=SimpleNamespace(host="1.2.3.4"))
    dependency(request)
    with pytest.raises(HTTPException) as error:
        dependency(request)
    assert error.value.status_code == 429
    assert "searches" in error.value.detail
    assert int(error.value.headers["Retry-After"]) >= 1


def test_dependency_handles_a_missing_client():
    dependency = rate_limit(1, 60)
    dependency(SimpleNamespace(client=None))
    with pytest.raises(HTTPException):
        dependency(SimpleNamespace(client=None))