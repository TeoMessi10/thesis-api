"""
Thesis API
Kör: uvicorn main:app --reload
"""
import os
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from dotenv import load_dotenv
from supabase import create_client
from openai import OpenAI
from anthropic import Anthropic

load_dotenv()

app = FastAPI(title="Thesis API")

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


# ---------- RAG-hjälpfunktioner ----------
def translate_query_to_english(query: str) -> str:
    response = anthropic_client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=200,
        system="Translate the user's financial question to English. Output ONLY the translation, nothing else.",
        messages=[{"role": "user", "content": query}],
    )
    return response.content[0].text.strip()


def find_relevant_chunks(query: str, company_id: str) -> list[dict]:
    search_query = translate_query_to_english(query)
    query_embedding = openai_client.embeddings.create(
        model=EMBED_MODEL, input=search_query
    ).data[0].embedding
    result = supabase.rpc("match_chunks", {
        "query_embedding": query_embedding,
        "filter_company_id": company_id,
        "match_count": TOP_K,
    }).execute()
    return result.data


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