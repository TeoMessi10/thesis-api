"""
Thesis API
Kör: uvicorn main:app --reload
"""
import json
import os
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ValidationError
from dotenv import load_dotenv
from supabase import create_client
from openai import OpenAI
from anthropic import Anthropic

load_dotenv()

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

supabase = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
openai_client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
anthropic_client = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

TOP_K = 10
EMBED_MODEL = "text-embedding-3-small"
CLAUDE_MODEL = "claude-sonnet-4-5"

SYSTEM_PROMPT = """Du är en finansiell research-assistent som svarar på svenska.

REGLER:
1. Svara ENBART baserat på källorna nedan. Hittar du inte svaret där, säg "Det framgår inte av källorna."
2. Citera alltid sidnummer i [hakparenteser] efter varje påstående, t.ex. [s. 12].
3. Var koncis och saklig. Inga floskler.
4. Använd siffror exakt som de står i källorna. Hitta INTE på."""


# ---------- Datamodeller (definierar formatet på in/ut-data) ----------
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


# ---------- RAG-hjälpfunktioner ----------
def translate_query_to_english(query: str) -> str:
    response = anthropic_client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=200,
        system="Translate the user's financial question to English. Output ONLY the translation, nothing else.",
        messages=[{"role": "user", "content": query}],
    )
    return response.content[0].text.strip()


def embed_and_match(search_query_en: str, company_id: str) -> list[dict]:
    """Embeddar en engelsk sökfråga och hämtar top-K chunks via pgvector."""
    query_embedding = openai_client.embeddings.create(
        model=EMBED_MODEL, input=search_query_en
    ).data[0].embedding
    result = supabase.rpc("match_chunks", {
        "query_embedding": query_embedding,
        "filter_company_id": company_id,
        "match_count": TOP_K,
    }).execute()
    return result.data


def find_relevant_chunks(query: str, company_id: str) -> list[dict]:
    return embed_and_match(translate_query_to_english(query), company_id)


def answer_question(question: str, chunks: list[dict]) -> str:
    sources_text = "\n\n".join([
        f"[KÄLLA s. {c['page_number']}]\n{c['chunk_text']}" for c in chunks
    ])
    user_message = f"KÄLLOR:\n{sources_text}\n\nFRÅGA: {question}\n\nSvara på svenska med sidcitat."
    response = anthropic_client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=1024,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_message}],
    )
    return response.content[0].text


# ---------- Endpoints ----------
@app.get("/")
def root():
    return {"status": "ok", "message": "Thesis API körs"}


@app.get("/api/v1/companies/{ticker}")
def get_company(ticker: str):
    """Hämtar ett bolag baserat på dess ticker (t.ex. VOLV-B)."""
    result = supabase.table("companies").select("*").eq("ticker", ticker).execute()
    if not result.data:
        raise HTTPException(status_code=404, detail=f"Bolaget '{ticker}' hittades inte")
    return result.data[0]


@app.post("/api/v1/companies/{ticker}/ask", response_model=AskResponse)
def ask_company(ticker: str, request: AskRequest):
    """Ställer en fråga om ett bolag och får ett källtroget svar."""
    # 1. Hitta bolaget
    company = supabase.table("companies").select("id").eq("ticker", ticker).execute()
    if not company.data:
        raise HTTPException(status_code=404, detail=f"Bolaget '{ticker}' hittades inte")
    company_id = company.data[0]["id"]

    # 2. Sök relevanta chunks
    chunks = find_relevant_chunks(request.question, company_id)
    if not chunks:
        raise HTTPException(status_code=404, detail="Inga rapporter indexerade för detta bolag")

    # 3. Generera svar
    answer = answer_question(request.question, chunks)

    # 4. Returnera svar + källor
    sources = [
        Source(page_number=c["page_number"], similarity=c["similarity"])
        for c in chunks
    ]
    return AskResponse(answer=answer, sources=sources)


# ---------- Nyckeltal ur rapporten ----------
METRICS_SEARCH_QUERY = (
    "key financial figures: net sales, revenue, operating income, "
    "operating margin, earnings per share, net income, cash flow"
)

METRICS_PROMPT = """Du extraherar nyckeltal ur utdrag från en kvartalsrapport.

REGLER:
1. Extrahera ENDAST siffror som uttryckligen står i källorna. Hitta ALDRIG på.
2. Återge värden EXAKT som de står i källan (samma decimaler, tecken och avgränsare).
3. Ange sidnumret där varje nyckeltal står.
4. Max 8 nyckeltal — de viktigaste först (omsättning, rörelseresultat, marginal, vinst per aktie, kassaflöde).
5. Etiketter på svenska. Enheten EXAKT som den står i källan (t.ex. "SEK b.",
   "MSEK", "%", "SEK") — gissa ALDRIG enhet eller skala. Framgår ingen enhet: null.
6. Gäller siffran ett kvartal, använd kvartalets värde — inte helår — och ange kvartalet i "quarter".
7. Svara med ENDAST giltig JSON i exakt detta format, ingen annan text:
{"quarter": "Q1 2026", "metrics": [{"label": "Nettoomsättning", "value": "63 451", "unit": "MSEK", "page_number": 3}]}
Framgår inte kvartalet: använd null."""

# Enkel processcache — extraktionen kostar ett Claude-anrop och rapporten
# ändras inte mellan anrop. Nollställs vid omstart (--reload).
_metrics_cache: dict[str, MetricsResponse] = {}


@app.get("/api/v1/companies/{ticker}/metrics", response_model=MetricsResponse)
def get_company_metrics(ticker: str):
    """Nyckeltal extraherade ur senaste rapporten — alltid med sidhänvisning."""
    company = supabase.table("companies").select("id").eq("ticker", ticker).execute()
    if not company.data:
        raise HTTPException(status_code=404, detail=f"Bolaget '{ticker}' hittades inte")
    company_id = company.data[0]["id"]

    if company_id in _metrics_cache:
        return _metrics_cache[company_id]

    # Sökfrågan är redan på engelska — ingen översättning behövs.
    chunks = embed_and_match(METRICS_SEARCH_QUERY, company_id)
    if not chunks:
        raise HTTPException(status_code=404, detail="Inga rapporter indexerade för detta bolag")

    sources_text = "\n\n".join([
        f"[KÄLLA s. {c['page_number']}]\n{c['chunk_text']}" for c in chunks
    ])
    response = anthropic_client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=800,
        system=METRICS_PROMPT,
        messages=[{"role": "user", "content": f"KÄLLOR:\n{sources_text}"}],
    )
    raw = response.content[0].text

    # Plocka ut JSON-objektet (tål ev. ```json-staket runt svaret)
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end == -1:
        raise HTTPException(status_code=502, detail="Kunde inte tolka nyckeltalen")
    try:
        result = MetricsResponse(**json.loads(raw[start:end + 1]))
    except (json.JSONDecodeError, ValidationError):
        raise HTTPException(status_code=502, detail="Kunde inte tolka nyckeltalen")

    _metrics_cache[company_id] = result
    return result