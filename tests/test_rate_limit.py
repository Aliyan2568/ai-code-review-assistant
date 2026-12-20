"""Tests for the sliding-window rate limiter and its effect on AI review endpoints."""
from unittest.mock import patch

import pytest

from app.config import get_settings
from app.rate_limit import RateLimiter


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_limiter_allows_up_to_limit_then_blocks():
    clock = FakeClock()
    limiter = RateLimiter(clock)
    assert [limiter.check("a", 3) for _ in range(3)] == [None, None, None]
    assert limiter.check("a", 3) == pytest.approx(60.0)


def test_limiter_window_slides():
    clock = FakeClock()
    limiter = RateLimiter(clock)
    limiter.check("a", 2)
    clock.now += 30
    limiter.check("a", 2)
    assert limiter.check("a", 2) == pytest.approx(30.0)
    clock.now += 30  # the first hit is now 60s old
    assert limiter.check("a", 2) is None


def test_limiter_counts_clients_separately():
    limiter = RateLimiter(FakeClock())
    assert limiter.check("a", 1) is None
    assert limiter.check("b", 1) is None
    assert limiter.check("a", 1) is not None


def review(client, headers=None):
    with patch("app.routes.review.ai_reviewer.review_with_ai", return_value=("ok", [])):
        return client.post("/review", json={"code": "x = 1\n"}, headers=headers or {})


def test_review_endpoint_returns_429_over_limit(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_per_minute", 2)
    assert review(client).status_code == 200
    assert review(client).status_code == 200
    response = review(client)
    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) >= 1


def test_static_only_endpoints_are_not_limited(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_per_minute", 1)
    for _ in range(3):
        assert client.post("/analyze", json={"code": "x = 1"}).status_code == 200


def test_zero_disables_limit(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_per_minute", 0)
    assert all(review(client).status_code == 200 for _ in range(5))


def test_changing_api_key_header_does_not_reset_quota(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_per_minute", 1)
    monkeypatch.setattr(get_settings(), "api_key", "")
    assert review(client, {"X-API-Key": "one"}).status_code == 200
    assert review(client, {"X-API-Key": "two"}).status_code == 429
