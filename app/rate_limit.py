"""Enkel rate limit i minnet, per IP och per inloggad användare.

Räknarna bor i processen: de nollställs vid omstart och delas inte mellan
instanser. Körs API:t i flera instanser behövs en gemensam räknare i stället.
"""
import ipaddress
import math
import time
from collections import deque
from collections.abc import Callable
from threading import Lock

from fastapi import Depends, HTTPException, Request, status

from app.auth import get_optional_user_id
from app.config import settings

WINDOW_SECONDS = 60.0


class RateLimiter:
    """Tillåter högst `limit` anrop per nyckel under ett glidande fönster."""

    def __init__(
        self,
        limit: int,
        window: float = WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limit = limit
        self._window = window
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._next_cleanup = 0.0
        self._lock = Lock()  # FastAPI kör synkrona endpoints i flera trådar

    def hit(self, keys: list[str]) -> float | None:
        """Räknar ett anrop mot alla nycklar.

        Returnerar None om anropet tillåts, annars antal sekunder att vänta.
        Nekade anrop räknas inte.
        """
        with self._lock:
            now = self._clock()
            self._cleanup(now)
            waits = [wait for key in keys if (wait := self._wait(key, now)) is not None]
            if waits:
                return max(waits)
            for key in keys:
                self._hits.setdefault(key, deque()).append(now)
            return None

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()

    def _wait(self, key: str, now: float) -> float | None:
        hits = self._hits.get(key)
        if hits is None:
            return None
        while hits and hits[0] <= now - self._window:
            hits.popleft()
        return hits[0] + self._window - now if len(hits) >= self._limit else None

    def _cleanup(self, now: float) -> None:
        """Glömmer inaktiva nycklar, så att minnet inte växer med varje ny IP."""
        if now < self._next_cleanup:
            return
        self._next_cleanup = now + self._window
        self._hits = {
            key: hits for key, hits in self._hits.items() if hits[-1] > now - self._window
        }


def client_ip(request: Request) -> str:
    """Klientens IP. Proxy-headers används bara bakom Railway.

    Railways edge skriver över X-Real-IP och X-Forwarded-For i varje publikt
    anrop, så klienten kan inte förfalska dem där. X-Real-IP går först eftersom
    antalet hopp i X-Forwarded-For inte är garanterat. Utan proxy framför kan
    vem som helst sätta headrarna, och då gäller bara anslutningens adress.
    """
    if settings.behind_railway_proxy:
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[0]
        for candidate in (request.headers.get("x-real-ip", ""), forwarded):
            if ip := _normalize_ip(candidate):
                return ip
    host = request.client.host if request.client else "okänd"
    return _normalize_ip(host) or host


def _normalize_ip(value: str) -> str | None:
    """IPv4-adressen, eller /64-nätet för IPv6. None om värdet inte är en IP.

    En IPv6-kund får normalt ett helt /64-nät. Utan grupperingen räcker det att
    byta adress inom nätet för att komma runt gränsen.
    """
    try:
        ip = ipaddress.ip_address(value.strip())
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv4Address):
        return str(ip)
    if ip.ipv4_mapped:
        return str(ip.ipv4_mapped)
    return str(ipaddress.ip_network((int(ip), 64), strict=False))


def _enforce(limiter: RateLimiter, request: Request, user_id: str | None) -> None:
    keys = [f"ip:{client_ip(request)}"]
    if user_id:
        keys.append(f"user:{user_id}")
    wait = limiter.hit(keys)
    if wait is not None:
        seconds = math.ceil(wait)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"För många anrop. Försök igen om {seconds} s.",
            headers={"Retry-After": str(seconds)},
        )


ask_limiter = RateLimiter(settings.ask_limit_per_minute)
metrics_limiter = RateLimiter(settings.metrics_limit_per_minute)


def limit_ask(
    request: Request, user_id: str | None = Depends(get_optional_user_id)
) -> None:
    """FastAPI-dependency: 429 när gränsen för frågor är nådd."""
    _enforce(ask_limiter, request, user_id)


def limit_metrics(
    request: Request, user_id: str | None = Depends(get_optional_user_id)
) -> None:
    """FastAPI-dependency: 429 när gränsen för nyckeltal är nådd."""
    _enforce(metrics_limiter, request, user_id)
