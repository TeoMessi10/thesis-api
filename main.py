"""Thesis API.

Tunn HTTP-yta: endpoints validerar in/ut-data och delegerar all logik till
app/-modulerna (rag, db, auth). Ingen affärslogik bor här.

Kör: uvicorn main:app --reload
"""
import os

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.auth import get_current_user_id
from app.db import repository
from app.db.query_logs import log_query
from app.rag import metrics
from app.rag.qa import answer_question
from app.rag.retrieval import find_relevant_chunks
from app.rate_limit import limit_ask, limit_metrics
from app.schemas import (
    AskRequest,
    AskResponse,
    CompanyListItem,
    MetricsResponse,
    Source,
)

app = FastAPI(title="Thesis API")

# Tillåtna origins styrs via env (ingen hårdkodning):
# - CORS_ORIGINS: kommaseparerad lista med exakta origins (t.ex. localhost).
# - CORS_ORIGIN_REGEX: valfri regex som matchar dynamiska URL:er. Vercel ger
#   varje deploy en unik hash i domänen, så en regex är enklast i praktiken.
# Exempel:
# CORS_ORIGINS=http://localhost:3000,https://thesis.vercel.app
# CORS_ORIGIN_REGEX=https://.*-teos-projects-67d90538\.vercel\.app
_cors_origins = os.environ.get("CORS_ORIGINS", "http://localhost:3000")
allowed_origins = [o.strip() for o in _cors_origins.split(",") if o.strip()]
cors_origin_regex = os.environ.get("CORS_ORIGIN_REGEX")  # valfri

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_origin_regex=cors_origin_regex,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI:s vanliga 422-svar, men utan att eka tillbaka indata.

    Ekot skickar tillbaka hela den för långa frågan, och ger 500 när indata är
    ogiltig Unicode.
    """
    errors = [{k: v for k, v in error.items() if k != "input"} for error in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})


# ---------- Endpoints ----------
@app.get("/")
def root():
    return {"status": "ok", "message": "Thesis API körs"}


@app.get("/api/v1/me")
def get_me(user_id: str = Depends(get_current_user_id)):
    """Returnerar inloggad användares id. Bevisar att JWT-auth fungerar."""
    return {"user_id": user_id}


@app.get("/api/v1/companies", response_model=list[CompanyListItem])
def list_companies():
    """Alla bolag, med uppgift om senaste indexerade rapport (om någon finns)."""
    return repository.list_companies()


@app.get("/api/v1/companies/{ticker}")
def get_company(ticker: str):
    """Hämtar ett bolag baserat på dess ticker (t.ex. VOLV-B)."""
    company = repository.get_company_by_ticker(ticker)
    if not company:
        raise HTTPException(status_code=404, detail=f"Bolaget '{ticker}' hittades inte")
    return company


@app.post(
    "/api/v1/companies/{ticker}/ask",
    response_model=AskResponse,
    dependencies=[Depends(limit_ask)],
)
def ask_company(ticker: str, request: AskRequest):
    """Ställer en fråga om ett bolag och får ett källtroget svar."""
    with log_query(ticker, request.question) as log:
        company = repository.get_company_by_ticker(ticker)
        if not company:
            raise HTTPException(status_code=404, detail=f"Bolaget '{ticker}' hittades inte")
        log.company_id = company["id"]

        chunks = find_relevant_chunks(request.question, company["id"])
        if not chunks:
            raise HTTPException(status_code=404, detail="Inga rapporter indexerade för detta bolag")
        log.sources = [
            Source(page_number=c["page_number"], similarity=c["similarity"])
            for c in chunks
        ]

        answer = answer_question(request.question, chunks)
        log.answer = answer.text
        return AskResponse(
            answer=answer.text, sources=log.sources, truncated=answer.truncated
        )


@app.get(
    "/api/v1/companies/{ticker}/metrics",
    response_model=MetricsResponse,
    dependencies=[Depends(limit_metrics)],
)
def get_company_metrics(ticker: str):
    """Nyckeltal extraherade ur senaste rapporten — alltid med sidhänvisning."""
    company = repository.get_company_by_ticker(ticker)
    if not company:
        raise HTTPException(status_code=404, detail=f"Bolaget '{ticker}' hittades inte")

    try:
        return metrics.extract_metrics(company["id"])
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
