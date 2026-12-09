"""Retrieval: översätt fråga → embedda → vektorsök i databasen.

Översättningen till engelska görs före retrieval eftersom de flesta
nordiska bolag rapporterar på engelska — det förbättrar matchningen
markant och löste ett verkligt cross-language-problem.
"""
from app.clients import anthropic_client, claude_text
from app.config import settings
from app.db import repository
from app.rag.embeddings import embed_query


def translate_query(query: str) -> str:
    """Översätter en finansiell fråga till engelska."""
    response = anthropic_client.messages.create(
        model=settings.claude_model,
        max_tokens=200,
        thinking={"type": "between_tools"},  # ren översättning — inget resonemang
        system=(
            "Translate the user's financial question to English. "
            "Output ONLY the translation, nothing else."
        ),
        messages=[{"role": "user", "content": query}],
    )
    return claude_text(response).strip()


def find_relevant_chunks(
    query: str, company_id: str, top_k: int | None = None
) -> list[dict]:
    """Hittar de mest relevanta chunksen för frågan via pgvector i databasen.

    Själva likhetsberäkningen sker i Postgres genom RPC-funktionen
    `match_chunks`. Returnerar chunks med page_number, chunk_text och similarity.
    """
    top_k = top_k or settings.top_k
    english_query = translate_query(query)
    query_embedding = embed_query(english_query)
    return repository.match_chunks(query_embedding, company_id, top_k)
