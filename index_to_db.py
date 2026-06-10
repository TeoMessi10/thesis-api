"""
Indexerar en PDF till Supabase: PDF → chunks → embeddings → databas.
Kör: python index_to_db.py
"""
import os
import re
from pathlib import Path
from dotenv import load_dotenv
from openai import OpenAI
from supabase import create_client
import pdfplumber

load_dotenv()
openai_client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
supabase = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])

PDF_PATH = Path("volvo_q3.pdf")
TICKER = "VOLV-B"
CHUNK_SIZE_TOKENS = 400
CHUNK_OVERLAP_TOKENS = 80
EMBED_MODEL = "text-embedding-3-small"


def clean_text(text: str) -> str:
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"-\s+", "", text)
    return text.strip()


def extract_page_heading(text: str) -> str:
    matches = re.findall(r"\b\d{1,2}\s+([A-ZÅÄÖ][A-ZÅÄÖ\s&']{3,40})", text)
    return matches[-1].strip() if matches else ""


def extract_pdf_text(pdf_path: Path) -> list[tuple[int, str]]:
    pages = []
    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages, start=1):
            text = clean_text(page.extract_text() or "")
            if text.strip():
                pages.append((i, text))
    print(f"📄 Extraherade text från {len(pages)} sidor")
    return pages


def chunk_pages(pages: list[tuple[int, str]]) -> list[dict]:
    """Returnerar en lista av dicts: {page_number, chunk_text}."""
    chunks = []
    words_per_chunk = int(CHUNK_SIZE_TOKENS * 0.75)
    overlap_words = int(CHUNK_OVERLAP_TOKENS * 0.75)

    for page_num, text in pages:
        heading = extract_page_heading(text)
        prefix = f"[{heading}] " if heading else ""
        words = text.split()
        if not words:
            continue
        start = 0
        while start < len(words):
            end = min(start + words_per_chunk, len(words))
            chunk_text = prefix + " ".join(words[start:end])
            chunks.append({"page_number": page_num, "chunk_text": chunk_text})
            if end == len(words):
                break
            start = end - overlap_words

    print(f"🧩 Skapade {len(chunks)} chunks")
    return chunks


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embeddar en lista texter i batchar."""
    embeddings = []
    BATCH = 100
    for i in range(0, len(texts), BATCH):
        batch = texts[i:i + BATCH]
        response = openai_client.embeddings.create(model=EMBED_MODEL, input=batch)
        embeddings.extend([item.embedding for item in response.data])
        print(f"  embeddat {min(i + BATCH, len(texts))}/{len(texts)}")
    return embeddings


def main():
    # 1. Hämta Volvos company_id
    company = supabase.table("companies").select("id").eq("ticker", TICKER).single().execute()
    company_id = company.data["id"]
    print(f"🏢 Bolag: {TICKER} (id: {company_id})")
    # Rensa tidigare dokument för detta bolag (undvik dubbletter vid omindexering)
    existing_docs = supabase.table("documents").select("id").eq("company_id", company_id).execute()
    for doc in existing_docs.data:
        supabase.table("chunks").delete().eq("document_id", doc["id"]).execute()
        supabase.table("documents").delete().eq("id", doc["id"]).execute()
    print("🧹 Rensade tidigare dokument för bolaget")

    # 2. Skapa ett document för rapporten
    doc = supabase.table("documents").insert({
        "company_id": company_id,
        "doc_type": "Q1-rapport",
        "title": "Volvo Q1 2026",
        "released_at": "2026-04-24",
    }).execute()
    document_id = doc.data[0]["id"]
    print(f"📑 Dokument skapat (id: {document_id})")

    # 3. PDF → chunks
    pages = extract_pdf_text(PDF_PATH)
    chunks = chunk_pages(pages)

    # 4. Embedda alla chunks
    print(f"🧠 Embeddar {len(chunks)} chunks...")
    embeddings = embed_texts([c["chunk_text"] for c in chunks])

    # 5. Spara till databasen
    rows = []
    for chunk, embedding in zip(chunks, embeddings):
        rows.append({
            "document_id": document_id,
            "company_id": company_id,
            "chunk_text": chunk["chunk_text"],
            "page_number": chunk["page_number"],
            "embedding": embedding,
        })

    # Infoga i batchar (Supabase gillar inte jätte-inserts)
    BATCH = 50
    for i in range(0, len(rows), BATCH):
        supabase.table("chunks").insert(rows[i:i + BATCH]).execute()
        print(f"  sparat {min(i + BATCH, len(rows))}/{len(rows)} chunks till databasen")

    print(f"✅ Klart! {len(rows)} chunks indexerade i Supabase.")


if __name__ == "__main__":
    main()