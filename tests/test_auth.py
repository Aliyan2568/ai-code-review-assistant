"""Tests for optional X-API-Key authentication on API endpoints."""
import pytest

from app.config import get_settings


@pytest.fixture
def api_key(monkeypatch):
    monkeypatch.setattr(get_settings(), "api_key", "s3cret")
    return "s3cret"


def test_open_when_no_key_configured(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "api_key", "")
    assert client.get("/rules").status_code == 200


def test_missing_key_is_rejected(client, api_key):
    response = client.post("/analyze", json={"code": "x = 1"})
    assert response.status_code == 401
    assert response.json()["detail"] == "Missing or invalid API key"


def test_wrong_key_is_rejected(client, api_key):
    assert client.get("/reviews", headers={"X-API-Key": "nope"}).status_code == 401


def test_correct_key_is_accepted(client, api_key):
    assert client.post("/analyze", json={"code": "x = 1"}, headers={"X-API-Key": api_key}).status_code == 200
    assert client.get("/reviews", headers={"X-API-Key": api_key}).status_code == 200


@pytest.mark.parametrize("path", ["/", "/health", "/ui"])
def test_public_pages_need_no_key(client, api_key, path):
    assert client.get(path).status_code != 401
