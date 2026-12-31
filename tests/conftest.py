"""Gemensam testuppsättning.

`app.config` läser miljövariablerna vid import, så påhittade värden måste finnas
innan testmodulerna laddas. Finns en .env läses den först, annars skulle de
påhittade värdena slå ut de riktiga nycklar som test_qa.py behöver.
"""
import os
import sys
from pathlib import Path

import pytest
from dotenv import load_dotenv

# Gör att `app` och `scripts` hittas när testerna körs från projektroten.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

load_dotenv()
for _name, _value in {
    "OPENAI_API_KEY": "test-openai",
    "ANTHROPIC_API_KEY": "test-anthropic",
    "SUPABASE_URL": "https://test.supabase.co",  # klienten kräver en giltig URL
    "SUPABASE_KEY": "test-supabase",
    "SUPABASE_JWT_SECRET": "test-jwt-secret",
}.items():
    os.environ.setdefault(_name, _value)

from tests.fake_supabase import FakeSupabase


@pytest.fixture
def db(monkeypatch: pytest.MonkeyPatch) -> FakeSupabase:
    """Byter ut databasen mot en i minnet."""
    from app.db import repository

    fake = FakeSupabase()
    monkeypatch.setattr(repository, "supabase", fake)
    return fake


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Får testet att fallera om något försöker öppna en anslutning."""

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("Offline-test försökte använda nätverket")

    monkeypatch.setattr("socket.socket.connect", refuse)
    monkeypatch.setattr("socket.getaddrinfo", refuse)


@pytest.fixture(autouse=True)
def fresh_rate_limits() -> None:
    """Räknarna bor i processen och skulle annars läcka mellan testerna."""
    from app import rate_limit

    rate_limit.ask_limiter.clear()
    rate_limit.metrics_limiter.clear()
