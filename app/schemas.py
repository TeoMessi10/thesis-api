"""Pydantic-modeller för API:ts in- och utdata.

Dessa definierar kontraktet mot frontend. Ändrar du något här MÅSTE
motsvarande TypeScript-typer i thesis-web/src/lib/types.ts uppdateras
manuellt i samma arbetspass.
"""
from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError

QUESTION_MIN_LENGTH = 3
QUESTION_MAX_LENGTH = 1000


class CompanyListItem(BaseModel):
    id: str
    ticker: str
    name: str
    sector: str | None = None
    has_reports: bool
    latest_period: str | None = None  # t.ex. "Q3 2026" eller "Helår 2025"
    latest_released_at: str | None = None  # ISO-datum, t.ex. "2026-10-23"


class AskRequest(BaseModel):
    # Gränserna gäller efter trimning. Här står de bara för /docs; kontrollen
    # ligger i validatorn, så att felmeddelandet blir på svenska.
    question: str = Field(
        json_schema_extra={
            "minLength": QUESTION_MIN_LENGTH,
            "maxLength": QUESTION_MAX_LENGTH,
        }
    )

    @field_validator("question")
    @classmethod
    def trim_and_check_length(cls, value: str) -> str:
        question = value.strip()
        if len(question) < QUESTION_MIN_LENGTH:
            raise PydanticCustomError(
                "question_too_short",
                "Frågan måste ha minst {min_length} tecken.",
                {"min_length": QUESTION_MIN_LENGTH},
            )
        if len(question) > QUESTION_MAX_LENGTH:
            raise PydanticCustomError(
                "question_too_long",
                "Frågan får ha högst {max_length} tecken.",
                {"max_length": QUESTION_MAX_LENGTH},
            )
        return question


class Source(BaseModel):
    page_number: int
    similarity: float


class AskResponse(BaseModel):
    answer: str
    sources: list[Source]
    truncated: bool = False  # True om svaret blev för långt och har kortats


class ReportMetric(BaseModel):
    label: str
    value: str  # exakt som i rapporten — ingen omräkning, ingen avrundning
    unit: str | None = None
    page_number: int


class MetricsResponse(BaseModel):
    quarter: str | None = None
    metrics: list[ReportMetric]
