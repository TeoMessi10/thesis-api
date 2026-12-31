"""Centraliserad konfiguration.

Läser miljövariabler (.env) en gång och samlar alla inställningar på ett
ställe. Resten av koden importerar `settings` härifrån istället för att
läsa os.environ direkt.
"""
import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _require(name: str) -> str:
    """Hämtar en obligatorisk miljövariabel eller felar tydligt."""
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Saknar miljövariabel: {name}. Lägg till den i .env.")
    return value


@dataclass(frozen=True)
class Settings:
    """Alla inställningar för appen. Skapas en gång som `settings` nedan."""

    # Hemligheter (måste finnas i .env)
    openai_api_key: str
    anthropic_api_key: str
    supabase_url: str
    supabase_key: str
    supabase_jwt_secret: str  # för att verifiera inloggade användares JWT

    # Modeller
    embed_model: str = "text-embedding-3-small"  # 1536 dim
    claude_model: str = "claude-sonnet-5-5"      # Sonnet som standard (4-5 pensionerades 2026-11-30)

    # RAG-tuning (ord används som proxy för tokens: 1 token ≈ 0.75 ord)
    chunk_size_tokens: int = 400
    chunk_overlap_tokens: int = 80
    top_k: int = 10

    # Batch-storlekar mot externa tjänster
    embed_batch: int = 100
    insert_batch: int = 50

    # Rate limit per IP och användare. /metrics är högre eftersom thesis-web
    # hämtar nyckeltal från sin server, där många användare delar IP.
    ask_limit_per_minute: int = 20
    metrics_limit_per_minute: int = 60

    # Styr om proxy-headers med klientens IP går att lita på (se rate_limit.py)
    behind_railway_proxy: bool = False


settings = Settings(
    openai_api_key=_require("OPENAI_API_KEY"),
    anthropic_api_key=_require("ANTHROPIC_API_KEY"),
    supabase_url=_require("SUPABASE_URL"),
    supabase_key=_require("SUPABASE_KEY"),
    supabase_jwt_secret=_require("SUPABASE_JWT_SECRET"),
    # Railway sätter variabeln själv i varje driftsättning
    behind_railway_proxy=bool(os.environ.get("RAILWAY_ENVIRONMENT_NAME")),
)
