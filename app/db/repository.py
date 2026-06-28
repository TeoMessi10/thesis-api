"""Databas-operationer mot Supabase.

All tabell- och RPC-access bor här, så att resten av koden slipper känna
till Supabase-detaljer. Ren CRUD + vektorsökning.
"""
from app.clients import supabase
from app.config import settings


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
) -> str:
    """Skapar en dokument-rad för en rapport och returnerar dess id."""
    row = {"company_id": company_id, "doc_type": doc_type, "title": title}
    if released_at:
        row["released_at"] = released_at
    result = supabase.table("documents").insert(row).execute()
    return result.data[0]["id"]


def delete_documents_for_company(company_id: str) -> None:
    """Tar bort alla dokument + chunks för ett bolag (för omindexering).

    OBS: destruktivt. Anropas bara explicit (t.ex. index_document --replace).
    """
    docs = (
        supabase.table("documents").select("id").eq("company_id", company_id).execute()
    )
    for doc in docs.data:
        supabase.table("chunks").delete().eq("document_id", doc["id"]).execute()
        supabase.table("documents").delete().eq("id", doc["id"]).execute()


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
