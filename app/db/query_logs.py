"""Loggar varje fråga i tabellen `query_logs`, vid sidan av svaret.

Skrivningen sker i en egen tråd och alla fel sväljs: en trasig logg får varken
fördröja eller fälla ett svar.
"""
import logging
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field

from fastapi import HTTPException
from postgrest.exceptions import APIError

from app.clients import supabase
from app.schemas import Source

logger = logging.getLogger(__name__)

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="query-log")

# Kolumner från migrationen 20261231180000_query_logs_ticker_and_error.sql.
_ADDED_COLUMNS = {"ticker", "source_count", "error"}
_UNKNOWN_COLUMN = "PGRST204"  # PostgREST: kolumnen finns inte i schemat


@dataclass
class QueryLog:
    """Det som sparas om en fråga. Fylls på medan frågan besvaras."""

    ticker: str
    question: str
    company_id: str | None = None
    answer: str | None = None
    sources: list[Source] = field(default_factory=list)


@contextmanager
def log_query(ticker: str, question: str) -> Iterator[QueryLog]:
    """Mäter tiden för blocket och loggar frågan, även när blocket kastar fel."""
    entry = QueryLog(ticker=ticker, question=question)
    error: str | None = None
    started = time.perf_counter()
    try:
        yield entry
    except Exception as exc:
        error = _describe(exc)
        raise
    finally:
        latency_ms = round((time.perf_counter() - started) * 1000)
        _submit(_to_row(entry, latency_ms, error))


def _describe(exc: Exception) -> str:
    """Kort felbeskrivning. Okända fel anges bara med typ, eftersom texten från
    externa tjänster kan innehålla delar av nycklar."""
    if isinstance(exc, HTTPException):
        return f"{exc.status_code}: {exc.detail}"
    return type(exc).__name__


def _to_row(entry: QueryLog, latency_ms: int, error: str | None) -> dict:
    return {
        "company_id": entry.company_id,
        "ticker": entry.ticker,
        "question": entry.question,
        "answer": entry.answer,
        "sources": [source.model_dump() for source in entry.sources],
        "source_count": len(entry.sources),
        "latency_ms": latency_ms,
        "error": error,
    }


def _submit(row: dict) -> None:
    try:
        _executor.submit(_save, row)
    except RuntimeError:  # processen håller på att stängas av
        logger.warning("Frågan loggades inte: loggtråden är stängd")


def _save(row: dict) -> None:
    try:
        _insert(row)
    except Exception as exc:
        logger.warning("Frågan loggades inte: %s", type(exc).__name__)


def _insert(row: dict) -> None:
    """Sparar raden. Är migrationen inte körd än sparas det som får plats."""
    try:
        supabase.table("query_logs").insert(row).execute()
    except APIError as exc:
        if exc.code != _UNKNOWN_COLUMN:
            raise
        logger.warning("query_logs saknar kolumner. Kör migrationen i db/migrations/.")
        known = {key: value for key, value in row.items() if key not in _ADDED_COLUMNS}
        supabase.table("query_logs").insert(known).execute()
