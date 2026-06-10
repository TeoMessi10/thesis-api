"""Embeddings via OpenAI."""
from app.clients import openai_client
from app.config import settings


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embeddar en lista texter i batchar (snabbare och billigare)."""
    embeddings: list[list[float]] = []
    for i in range(0, len(texts), settings.embed_batch):
        batch = texts[i:i + settings.embed_batch]
        response = openai_client.embeddings.create(
            model=settings.embed_model, input=batch
        )
        embeddings.extend(item.embedding for item in response.data)
        print(f"  embeddat {min(i + settings.embed_batch, len(texts))}/{len(texts)}")
    return embeddings


def embed_query(text: str) -> list[float]:
    """Embeddar en enskild fråga (för retrieval)."""
    response = openai_client.embeddings.create(
        model=settings.embed_model, input=text
    )
    return response.data[0].embedding
