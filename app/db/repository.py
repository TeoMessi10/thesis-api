"""Databas-operationer mot Supabase.

All tabell- och RPC-access bor här, så att resten av koden slipper känna
till Supabase-detaljer. Ren CRUD + vektorsökning.
"""
import re

from app.clients import supabase
from app.config import settings

# Dokumenttitlar slutar med perioden: "Volvo Q1 2026", "Addtech Helår 2025/2026".
_PERIOD_IN_TITLE = re.compile(r"\b(?:Q[1-4]|Helår) 20\d{2}(?:/\d{2,4})?\b")


def upsert_company(ticker: str, name: str, sector: str) -> dict:
    """Lägger till eller uppdaterar ett bolag. Returnerar bolagsraden."""
    result = (
        supabase.table("companies")
        .upsert(
            {"ticker": ticker, "name": name, "sector": sector},
            on_conflict="ticker",
        )
        .execute()
    )
    return result.data[0]


def list_companies() -> list[dict]:
    """Alla bolag i namnordning, med uppgifter om den senaste rapporten.

    `has_reports` är False och övriga rapportfält None för bolag som ännu inte
    har någon indexerad rapport.
    """
    companies = (
        supabase.table("companies")
        .select("id, ticker, name, sector")
        .order("name")
        .order("ticker")
        .execute()
        .data
    )
    documents = (
        supabase.table("documents")
        .select("company_id, title, released_at")
        .order("released_at", desc=True, nullsfirst=False)
        .order("created_at", desc=True)
        .execute()
        .data
    )
    latest_by_company: dict[str, dict] = {}
    for document in documents:
        latest_by_company.setdefault(document["company_id"], document)

    return [
        {**company, **_latest_report_fields(latest_by_company.get(company["id"]))}
        for company in companies
    ]


def _latest_report_fields(document: dict | None) -> dict:
    if document is None:
        return {"has_reports": False, "latest_period": None, "latest_released_at": None}
    return {
        "has_reports": True,
        "latest_period": period_from_title(document["title"]),
        "latest_released_at": document["released_at"],
    }


def period_from_title(title: str | None) -> str | None:
    """Perioden i en dokumenttitel, t.ex. "Q3 2026", eller None om den saknas."""
    period = _PERIOD_IN_TITLE.search(title or "")
    return period.group() if period else None


def get_company_by_ticker(ticker: str) -> dict | None:
    """Hämtar hela bolagsraden för en ticker, eller None om den saknas.

    Används av API-endpoints som vill svara med 404 när bolaget inte finns.
    """
    result = supabase.table("companies").select("*").eq("ticker", ticker).execute()
    return result.data[0] if result.data else None


def get_company_id(ticker: str) -> str:
    """Hämtar company_id för en ticker. Bolaget måste finnas (seedas separat)."""
    result = supabase.table("companies").select("id").eq("ticker", ticker).execute()
    if not result.data:
        raise ValueError(
            f"Hittade inget bolag med ticker '{ticker}'. Kör seed-skriptet först."
        )
    return result.data[0]["id"]


def create_document(
    company_id: str,
    doc_type: str,
    title: str,
    released_at: str | None = None,
    source_url: str | None = None,
) -> str:
    """Skapar en dokument-rad för en rapport och returnerar dess id."""
    row = {"company_id": company_id, "doc_type": doc_type, "title": title}
    if released_at:
        row["released_at"] = released_at
    if source_url:
        row["source_url"] = source_url
    result = supabase.table("documents").insert(row).execute()
    return result.data[0]["id"]


def list_documents(company_id: str) -> list[dict]:
    """Bolagets dokument: id, source_url och released_at."""
    return (
        supabase.table("documents")
        .select("id, source_url, released_at")
        .eq("company_id", company_id)
        .execute()
        .data
    )


def get_latest_document(company_id: str) -> dict | None:
    """Bolagets senaste rapport: id, title och released_at, eller None."""
    result = (
        supabase.table("documents")
        .select("id, title, released_at")
        .eq("company_id", company_id)
        .order("released_at", desc=True, nullsfirst=False)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


def delete_document(document_id: str) -> None:
    """Tar bort ett dokument, dess chunks och det som härletts ur det.

    OBS: destruktivt.
    """
    supabase.table("company_summaries").delete().eq("document_id", document_id).execute()
    supabase.table("chunks").delete().eq("document_id", document_id).execute()
    supabase.table("documents").delete().eq("id", document_id).execute()


def delete_documents_for_company(company_id: str) -> None:
    """Tar bort alla dokument + chunks för ett bolag (för omindexering).

    OBS: destruktivt. Anropas bara explicit (t.ex. index_document --replace).
    """
    for document in list_documents(company_id):
        delete_document(document["id"])


def insert_chunks(
    company_id: str,
    document_id: str,
    chunks: list[dict],
    embeddings: list[list[float]],
) -> None:
    """Sparar chunks + embeddings i Supabase i batchar."""
    rows = [
        {
            "company_id": company_id,
            "document_id": document_id,
            "chunk_text": chunk["chunk_text"],
            "page_number": chunk["page_number"],
            "embedding": embedding,
        }
        for chunk, embedding in zip(chunks, embeddings)
    ]
    for i in range(0, len(rows), settings.insert_batch):
        batch = rows[i:i + settings.insert_batch]
        supabase.table("chunks").insert(batch).execute()
        print(
            f"  sparat {min(i + settings.insert_batch, len(rows))}/{len(rows)} "
            "chunks till databasen"
        )


def match_chunks(
    query_embedding: list[float], company_id: str, top_k: int
) -> list[dict]:
    """Vektorsökning i Postgres via RPC-funktionen `match_chunks`."""
    result = supabase.rpc(
        "match_chunks",
        {
            "query_embedding": query_embedding,
            "filter_company_id": company_id,
            "match_count": top_k,
        },
    ).execute()
    return result.data


def keep_chunks_from_document(chunks: list[dict], document_id: str) -> list[dict]:
    """Behåller de chunks från `match_chunks` som hör till dokumentet.

    `match_chunks` söker i hela bolaget. Medan synken byter rapport finns både
    den gamla och den nya rapportens chunks i databasen.
    """
    result = (
        supabase.table("chunks")
        .select("id")
        .eq("document_id", document_id)
        .in_("id", [chunk["id"] for chunk in chunks])
        .execute()
    )
    ids = {row["id"] for row in result.data}
    return [chunk for chunk in chunks if chunk["id"] in ids]


def list_document_summaries(document_id: str) -> list[str]:
    """Texterna i `company_summaries` för ett dokument, senaste först."""
    result = (
        supabase.table("company_summaries")
        .select("summary")
        .eq("document_id", document_id)
        .order("generated_at", desc=True)
        .execute()
    )
    return [row["summary"] for row in result.data if row["summary"]]


def insert_document_summary(company_id: str, document_id: str, summary: str) -> None:
    """Sparar en text som härletts ur ett dokument."""
    supabase.table("company_summaries").insert(
        {"company_id": company_id, "document_id": document_id, "summary": summary}
    ).execute()
