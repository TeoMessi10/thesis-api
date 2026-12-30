"""Pydantic-modeller för API:ts in- och utdata.

Dessa definierar kontraktet mot frontend. Ändrar du något här MÅSTE
motsvarande TypeScript-typer i thesis-web/src/lib/types.ts uppdateras
manuellt i samma arbetspass.
"""
from pydantic import BaseModel


class CompanyListItem(BaseModel):
    id: str
    ticker: str
    name: str
    sector: str | None = None
    has_reports: bool
    latest_period: str | None = None  # t.ex. "Q3 2026" eller "Helår 2025"
    latest_released_at: str | None = None  # ISO-datum, t.ex. "2026-10-23"


class AskRequest(BaseModel):
    question: str


class Source(BaseModel):
    page_number: int
    similarity: float


class AskResponse(BaseModel):
    answer: str
    sources: list[Source]


class ReportMetric(BaseModel):
    label: str
    value: str  # exakt som i rapporten — ingen omräkning, ingen avrundning
    unit: str | None = None
    page_number: int


class MetricsResponse(BaseModel):
    quarter: str | None = None
    metrics: list[ReportMetric]
