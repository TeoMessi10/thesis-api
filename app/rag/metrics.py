"""Extraktion av nyckeltal ur senaste rapporten — alltid med sidhänvisning.

Skiljer sig från Q&A: här ställer användaren ingen fråga, vi letar efter en
fast uppsättning nyckeltal. Sökfrågan är redan på engelska, så ingen
översättning behövs (till skillnad från retrieval.find_relevant_chunks).

Resultatet cachas per bolag i processen — extraktionen kostar ett Claude-anrop
och rapporten ändras inte mellan anrop. Cachen nollställs vid omstart.
"""
import json

from pydantic import ValidationError

from app.clients import anthropic_client, claude_text
from app.config import settings
from app.db import repository
from app.rag.embeddings import embed_query
from app.schemas import MetricsResponse

# Sökfrågan är på engelska eftersom de flesta nordiska bolag rapporterar på
# engelska — samma skäl som översättningssteget i retrieval.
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

# Enkel processcache, nycklad på company_id.
_cache: dict[str, MetricsResponse] = {}


def extract_metrics(company_id: str) -> MetricsResponse:
    """Returnerar nyckeltal för bolagets senaste rapport.

    Kastar LookupError om inga chunks finns och ValueError om Claudes svar
    inte går att tolka som giltig JSON. main.py översätter dem till HTTP-fel
    (404 respektive 502) — den här modulen känner inte till HTTP.
    """
    if company_id in _cache:
        return _cache[company_id]

    # Sökfrågan är redan engelsk → embedda direkt, ingen översättning.
    query_embedding = embed_query(METRICS_SEARCH_QUERY)
    chunks = repository.match_chunks(query_embedding, company_id, settings.top_k)
    if not chunks:
        raise LookupError("Inga rapporter indexerade för detta bolag")

    sources_text = "\n\n".join(
        f"[KÄLLA s. {c['page_number']}]\n{c['chunk_text']}" for c in chunks
    )
    response = anthropic_client.messages.create(
        model=settings.claude_model,
        max_tokens=800,
        thinking={"type": "between_tools"},  # strikt JSON-extraktion — inget resonemang
        system=METRICS_PROMPT,
        messages=[{"role": "user", "content": f"KÄLLOR:\n{sources_text}"}],
    )
    raw = claude_text(response)

    # Plocka ut JSON-objektet (tål ev. ```json-staket runt svaret).
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("Kunde inte tolka nyckeltalen")
    try:
        result = MetricsResponse(**json.loads(raw[start:end + 1]))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise ValueError("Kunde inte tolka nyckeltalen") from exc

    _cache[company_id] = result
    return result
