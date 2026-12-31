"""Offline-tester för app/rate_limit.py."""
from dataclasses import replace

import pytest
from fastapi import Request

from app import rate_limit
from app.rate_limit import RateLimiter, client_ip


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_allows_calls_again_when_the_window_has_passed() -> None:
    clock = Clock()
    limiter = RateLimiter(2, window=60, clock=clock)

    assert limiter.hit(["ip:a"]) is None
    clock.now += 50
    assert limiter.hit(["ip:a"]) is None
    assert limiter.hit(["ip:a"]) == 10
    assert limiter.hit(["ip:b"]) is None

    clock.now += 10
    assert limiter.hit(["ip:a"]) is None
    assert limiter.hit(["ip:a"]) == 50


def test_a_rejected_call_does_not_use_up_the_other_key() -> None:
    limiter = RateLimiter(1, clock=Clock())
    limiter.hit(["ip:a"])

    assert limiter.hit(["ip:a", "user:u"]) is not None
    assert limiter.hit(["ip:b", "user:u"]) is None


def test_forgets_inactive_keys() -> None:
    clock = Clock()
    limiter = RateLimiter(5, window=60, clock=clock)
    for number in range(100):
        limiter.hit([f"ip:{number}"])

    clock.now += 61
    limiter.hit(["ip:ny"])

    assert list(limiter._hits) == ["ip:ny"]


def _request(peer: str = "100.64.0.2", **headers: str) -> Request:
    raw = [(k.replace("_", "-").encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "headers": raw, "client": (peer, 1234)})


@pytest.fixture
def behind_railway(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        rate_limit, "settings", replace(rate_limit.settings, behind_railway_proxy=True)
    )


def test_ignores_proxy_headers_outside_railway(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        rate_limit, "settings", replace(rate_limit.settings, behind_railway_proxy=False)
    )
    request = _request("198.51.100.1", x_real_ip="203.0.113.7", x_forwarded_for="203.0.113.8")

    assert client_ip(request) == "198.51.100.1"


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({"x_real_ip": "203.0.113.7", "x_forwarded_for": "203.0.113.8"}, "203.0.113.7"),
        ({"x_forwarded_for": "203.0.113.8, 152.233.0.1"}, "203.0.113.8"),
        ({"x_real_ip": "inte-en-ip"}, "100.64.0.2"),
        ({}, "100.64.0.2"),
        ({"x_real_ip": "2001:db8:1:2:aaaa::1"}, "2001:db8:1:2::/64"),
        ({"x_real_ip": "2001:db8:1:2:bbbb::9"}, "2001:db8:1:2::/64"),
        ({"x_real_ip": "::ffff:203.0.113.7"}, "203.0.113.7"),
    ],
)
def test_reads_the_client_ip_behind_railway(
    behind_railway: None, headers: dict[str, str], expected: str
) -> None:
    assert client_ip(_request(**headers)) == expected
