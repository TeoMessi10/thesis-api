"""Extraktion av nyckeltal ur senaste rapporten — alltid med sidhänvisning.

Skiljer sig från Q&A: här ställer användaren ingen fråga, vi letar efter en
fast uppsättning nyckeltal. Sökfrågan är redan på engelska, så ingen
översättning behövs (till skillnad från retrieval.find_relevant_chunks).

Perioden kommer från dokumentet och varje värde kontrolleras mot källtexten:
modellen väljer ut siffror, men avgör varken kvartal eller vad som är belagt.

Resultatet cachas per dokument i `company_summaries`, eftersom extraktionen
kostar ett Claude-anrop. Ett nytt dokument har ett nytt id och får därför
aldrig den gamla rapportens siffror.
"""
import json
import logging

from pydantic import BaseModel, ValidationError

from app.clients import anthropic_client, claude_text
from app.config import settings
from app.db import repository
from app.rag.embeddings import embed_query
from app.rag.metric_verification import is_metric_supported
from app.schemas import MetricsResponse, ReportMetric

logger = logging.getLogger(__name__)

# Höj när prompten eller kontrollerna ändras, så att sparade svar räknas om.
CACHE_VERSION = 1

# Sökfrågan är på engelska eftersom de flesta nordiska bolag rapporterar på
# engelska — samma skäl som översättningssteget i retrieval.
METRICS_SEARCH_QUERY = (
    "key financial figures: net sales, revenue, operating income, "
    "operating margin, earnings per share, net income, cash flow"
)

METRICS_PROMPT = """Du extraherar nyckeltal ur utdrag från en finansiell rapport.

REGLER:
1. Extrahera ENDAST siffror som uttryckligen står i källorna. Hitta ALDRIG på.
2. Återge värden EXAKT som de står i källan (samma decimaler, tecken och avgränsare).
3. Ange sidnumret där varje nyckeltal står.
4. Max 8 nyckeltal — de viktigaste först (omsättning, rörelseresultat, marginal, vinst per aktie, kassaflöde).
5. Etiketter på svenska. Enheten EXAKT som den står i källan (t.ex. "SEK b.",
   "MSEK", "%", "SEK") — gissa ALDRIG enhet eller skala. Framgår ingen enhet: null.
6. Alla värden ska gälla den PERIOD som anges före källorna. Använd ALDRIG
   jämförelseperioden (samma kvartal föregående år, ofta inom parentes), andra
   kvartal, ackumulerade värden (t.ex. januari–september) eller rullande 12 månader.
   Helårsvärden används bara när PERIOD är ett helår.
7. Tabeller har ofta flera kolumner, t.ex. "3/2026 2/2026 1/2026 4/2025" eller
   "Kv 3 Kv 2 Kv 1". Läs kolumnrubriken och ta värdet i periodens kolumn.
8. Hittar du inget värde för perioden: utelämna nyckeltalet.
9. Svara med ENDAST giltig JSON i exakt detta format, ingen annan text:
{"metrics": [{"label": "Nettoomsättning", "value": "63 451", "unit": "MSEK", "page_number": 3}]}"""


class _ExtractedMetrics(BaseModel):
    """Modellens svar, innan värdena har kontrollerats mot källorna."""

    metrics: list[ReportMetric]


class _CachedMetrics(BaseModel):
    """Innehållet i `company_summaries.summary` för sparade nyckeltal."""

    metrics_cache_version: int
    response: MetricsResponse


def extract_metrics(company_id: str) -> MetricsResponse:
    """Returnerar nyckeltal för bolagets senaste rapport.

    Kastar LookupError om inga chunks finns och ValueError om Claudes svar
    inte går att tolka som giltig JSON. main.py översätter dem till HTTP-fel
    (404 respektive 502) — den här modulen känner inte till HTTP.
    """
    document = repository.get_latest_document(company_id)
    if document is None:
        raise LookupError("Inga rapporter indexerade för detta bolag")

    cached = _read_cache(document["id"])
    if cached:
        return cached

    chunks = _find_metric_chunks(company_id, document["id"])
    if not chunks:
        raise LookupError("Inga rapporter indexerade för detta bolag")

    period = repository.period_from_title(document["title"])
    extracted = _ask_claude(document, period, chunks)
    result = MetricsResponse(
        quarter=period, metrics=_keep_supported(extracted, chunks, period)
    )
    # Ett tomt svar sparas inte: då skulle panelen vara tom till nästa rapport.
    if result.metrics:
        _write_cache(company_id, document["id"], result)
    return result


def _find_metric_chunks(company_id: str, document_id: str) -> list[dict]:
    # Sökfrågan är redan engelsk → embedda direkt, ingen översättning.
    query_embedding = embed_query(METRICS_SEARCH_QUERY)
    chunks = repository.match_chunks(query_embedding, company_id, settings.top_k)
    if not chunks:
        return []
    return repository.keep_chunks_from_document(chunks, document_id)


def _ask_claude(
    document: dict, period: str | None, chunks: list[dict]
) -> list[ReportMetric]:
    response = anthropic_client.messages.create(
        model=settings.claude_model,
        max_tokens=800,
        thinking={"type": "between_tools"},  # strikt JSON-extraktion — inget resonemang
        system=METRICS_PROMPT,
        messages=[{"role": "user", "content": _user_message(document, period, chunks)}],
    )
    raw = claude_text(response)

    # Plocka ut JSON-objektet (tål ev. ```json-staket runt svaret).
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("Kunde inte tolka nyckeltalen")
    try:
        return _ExtractedMetrics(**json.loads(raw[start:end + 1])).metrics
    except (json.JSONDecodeError, ValidationError) as exc:
        raise ValueError("Kunde inte tolka nyckeltalen") from exc


def _user_message(document: dict, period: str | None, chunks: list[dict]) -> str:
    sources_text = "\n\n".join(
        f"[KÄLLA s. {c['page_number']}]\n{c['chunk_text']}" for c in chunks
    )
    return (
        f"DOKUMENT: {document['title'] or 'okänd titel'}\n"
        f"PERIOD: {period or 'den senaste period som rapporten avser'}\n"
        f"PUBLICERAD: {document['released_at'] or 'okänt datum'}\n\n"
        f"KÄLLOR:\n{sources_text}"
    )


def _keep_supported(
    metrics: list[ReportMetric], chunks: list[dict], period: str | None
) -> list[ReportMetric]:
    """Tar bort värden som inte går att belägga i den citerade källan."""
    supported = []
    for metric in metrics:
        if is_metric_supported(metric.value, metric.page_number, chunks, period):
            supported.append(metric)
        else:
            logger.warning(
                "Nyckeltal utan stöd i källan togs bort: %s = %s (s. %s, %s)",
                metric.label, metric.value, metric.page_number, period,
            )
    return supported


# Cachen är en besparing, inte en förutsättning. Fel mot den loggas och svaret
# räknas fram ändå, t.ex. om synken tar bort dokumentet under extraktionen.
def _read_cache(document_id: str) -> MetricsResponse | None:
    try:
        summaries = repository.list_document_summaries(document_id)
    except Exception:
        logger.exception("Kunde inte läsa sparade nyckeltal")
        return None
    for summary in summaries:
        try:
            cached = _CachedMetrics.model_validate_json(summary)
        except ValidationError:
            continue  # tabellen kan även innehålla annat än nyckeltal
        if cached.metrics_cache_version == CACHE_VERSION:
            return cached.response
    return None


def _write_cache(company_id: str, document_id: str, response: MetricsResponse) -> None:
    cached = _CachedMetrics(metrics_cache_version=CACHE_VERSION, response=response)
    try:
        repository.insert_document_summary(
            company_id, document_id, cached.model_dump_json()
        )
    except Exception:
        logger.exception("Kunde inte spara nyckeltalen")
