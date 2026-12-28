import pytest
import requests

import http_pool


def test_dropped_kept_alive_connection_is_retried_on_a_new_one(monkeypatch):
    def dropped(*a, **k):
        raise requests.ConnectionError("remote end closed connection")

    fresh = []
    monkeypatch.setattr(http_pool._adapter, "send", dropped)
    monkeypatch.setattr(http_pool.requests, "get", lambda url, **kw: fresh.append((url, kw)) or "answer")

    assert http_pool.get("https://example.test/a", headers={"X": "1"}, timeout=5) == "answer"
    assert fresh == [("https://example.test/a", {"headers": {"X": "1"}, "timeout": 5})]


@pytest.mark.parametrize("error", [requests.ConnectTimeout, requests.ReadTimeout])
def test_timeouts_are_not_retried(monkeypatch, error):
    """The callers have their own timeout handling; a hidden retry would
    double every wait when NAV is slow."""
    def slow(*a, **k):
        raise error("slow")

    monkeypatch.setattr(http_pool._adapter, "send", slow)
    monkeypatch.setattr(http_pool.requests, "get", lambda *a, **k: pytest.fail("retried a timeout"))
    with pytest.raises(error):
        http_pool.get("https://example.test/a", timeout=5)
