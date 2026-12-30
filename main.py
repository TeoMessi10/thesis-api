"""Thesis API.

Tunn HTTP-yta: endpoints validerar in/ut-data och delegerar all logik till
app/-modulerna (rag, db, auth). Ingen affärslogik bor här.

Kör: uvicorn main:app --reload
"""
import os

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.auth import get_current_user_id
from app.db import repository
from app.rag import metrics
from app.rag.qa import answer_question
from app.rag.retrieval import find_relevant_chunks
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


@app.post("/api/v1/companies/{ticker}/ask", response_model=AskResponse)
def ask_company(ticker: str, request: AskRequest):
    """Ställer en fråga om ett bolag och får ett källtroget svar."""
    company = repository.get_company_by_ticker(ticker)
    if not company:
        raise HTTPException(status_code=404, detail=f"Bolaget '{ticker}' hittades inte")

    chunks = find_relevant_chunks(request.question, company["id"])
    if not chunks:
        raise HTTPException(status_code=404, detail="Inga rapporter indexerade för detta bolag")

    answer = answer_question(request.question, chunks)
    sources = [
        Source(page_number=c["page_number"], similarity=c["similarity"])
        for c in chunks
    ]
    return AskResponse(answer=answer, sources=sources)


@app.get("/api/v1/companies/{ticker}/metrics", response_model=MetricsResponse)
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
