"""
Thesis — RAG-spike
Indexerar en kvartalsrapport (PDF) till Supabase och svarar på frågor med
källhänvisningar. Chunks + embeddings lagras i tabellen `chunks` och
vektorsökningen sker i databasen via RPC-funktionen `match_chunks`.

Körning: python rag.py
"""

import os
import re
from pathlib import Path
from dataclasses import dataclass
from typing import Optional

import pdfplumber
from dotenv import load_dotenv
from openai import OpenAI
from anthropic import Anthropic
from supabase import create_client, Client

# ---------- Setup ----------
load_dotenv()

openai_client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
anthropic_client = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
supabase: Client = create_client(
    os.environ["SUPABASE_URL"],
    os.environ["SUPABASE_KEY"],
)

PDF_PATH = Path("volvo_q3.pdf")

# Vilket bolag denna spike indexerar
COMPANY_TICKER = "VOLV-B"
DOCUMENT_TITLE = "Volvo — Q3 Report"
DOCUMENT_TYPE = "quarterly_report"

# Tuning-parametrar — bra defaults
CHUNK_SIZE_TOKENS = 400     # ungefär — vi använder ord som proxy
CHUNK_OVERLAP_TOKENS = 100
TOP_K = 10                # hur många chunks vi skickar till LLM
EMBED_MODEL = "text-embedding-3-small"
CLAUDE_MODEL = "claude-sonnet-4-5"
INSERT_BATCH = 100        # hur många chunks vi skickar per insert till Supabase


# ---------- Datatyper ----------
@dataclass
class Chunk:
    """En textbit + metadata."""
    page: int
    text: str
    chunk_id: int = 0
    embedding: Optional[list[float]] = None
    similarity: Optional[float] = None


# ---------- PDF-parsing ----------
def extract_pdf_text(pdf_path: Path) -> list[tuple[int, str]]:
    """Returnerar [(sidnummer, text), ...] för varje sida med innehåll."""
    pages = []
    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            text = clean_text(text)
            if text.strip():
                pages.append((i, text))
    print(f"📄 Extraherade text från {len(pages)} sidor")
    return pages


def clean_text(text: str) -> str:
    """Tar bort extra whitespace och rensar bort vanliga PDF-artefakter."""
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"-\s+", "", text)  # avstavningar
    return text.strip()


# ---------- Chunking ----------
# ---------- Chunking ----------
def extract_page_heading(text: str) -> str:
    """
    Plockar ut sidans rubrik ur Volvos sidfot-format.
    Volvo skriver t.ex. '... 3 CEO'S COMMENTS' eller '... 8 BUSINESS SEGMENT OVERVIEW'
    i slutet av varje sida. Vi fångar texten efter sidnumret.
    """
    # Leta efter mönstret: siffra följt av VERSALER (rubriken)
    matches = re.findall(r"\b\d{1,2}\s+([A-ZÅÄÖ][A-ZÅÄÖ\s&']{3,40})", text)
    if matches:
        # Ta den sista träffen (rubriken ligger oftast i sidfoten)
        return matches[-1].strip()
    return ""


def chunk_pages(pages: list[tuple[int, str]]) -> list[Chunk]:
    """
    Delar varje sidas text i ~400-tokens chunks med 80-token overlap.
    Varje chunk får sidans rubrik inklistrad i början, vilket gör att
    embeddingen förstår vad chunken handlar om (t.ex. 'CEO'S COMMENTS').
    Vi använder ord-uppskattning: 1 token ≈ 0.75 ord.
    """
    chunks: list[Chunk] = []
    chunk_id = 0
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
            # Prependa rubriken till varje chunk så embeddingen vet kontexten
            chunk_text = prefix + " ".join(words[start:end])
            chunks.append(Chunk(chunk_id=chunk_id, page=page_num, text=chunk_text))
            chunk_id += 1
            if end == len(words):
                break
            start = end - overlap_words

    print(f"🧩 Skapade {len(chunks)} chunks")
    return chunks


# ---------- Embeddings ----------
def embed_text(text: str) -> list[float]:
    """Embeddar en text via OpenAI."""
    response = openai_client.embeddings.create(
        model=EMBED_MODEL,
        input=text,
    )
    return response.data[0].embedding


def embed_chunks(chunks: list[Chunk]) -> list[Chunk]:
    """Embeddar alla chunks i batchar (snabbare och billigare)."""
    BATCH = 100
    for i in range(0, len(chunks), BATCH):
        batch = chunks[i:i + BATCH]
        texts = [c.text for c in batch]
        response = openai_client.embeddings.create(model=EMBED_MODEL, input=texts)
        for chunk, item in zip(batch, response.data):
            chunk.embedding = item.embedding
        print(f"  embeddat {min(i + BATCH, len(chunks))}/{len(chunks)} chunks")
    return chunks


# ---------- Similarity search ----------
def translate_query_to_english(query: str) -> str:
    """
    Översätter frågan till engelska före retrieval, eftersom de flesta
    nordiska bolag rapporterar på engelska. Förbättrar matchningen markant.
    """
    response = anthropic_client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=200,
        system="Translate the user's financial question to English. Output ONLY the translation, nothing else.",
        messages=[{"role": "user", "content": query}],
    )
    return response.content[0].text.strip()


def find_relevant_chunks(query: str, company_id: str, top_k: int = TOP_K) -> list[Chunk]:
    """Hittar de top_k mest relevanta chunksen för frågan via pgvector i databasen.
    Översätter frågan till engelska först för bättre matchning mot engelska rapporter.
    Själva likhetsberäkningen sker i Postgres genom RPC-funktionen `match_chunks`."""
    search_query = translate_query_to_english(query)
    query_embedding = embed_text(search_query)

    response = supabase.rpc(
        "match_chunks",
        {
            "query_embedding": query_embedding,
            "match_count": top_k,
            "filter_company_id": company_id,
        },
    ).execute()

    return [
        Chunk(
            page=row["page_number"],
            text=row["chunk_text"],
            similarity=row.get("similarity"),
        )
        for row in response.data
    ]


# ---------- Q&A med Claude ----------
SYSTEM_PROMPT = """Du är en finansiell research-assistent som svarar på svenska.

REGLER:
1. Svara ENBART baserat på källorna nedan. Hittar du inte svaret där, säg "Det framgår inte av källorna."
2. Citera alltid sidnummer i [hakparenteser] efter varje påstående, t.ex. [s. 12].
3. Var koncis och saklig. Inga floskler.
4. Om frågan kräver beräkning, visa hur du räknat.
5. Använd siffror exakt som de står i källorna. Hitta INTE på."""

def answer_question(question: str, relevant_chunks: list[Chunk]) -> str:
    """Skickar fråga + chunks till Claude och returnerar svaret."""
    sources_text = "\n\n".join([
        f"[KÄLLA s. {c.page}]\n{c.text}"
        for c in relevant_chunks
    ])

    user_message = f"""KÄLLOR:
{sources_text}

FRÅGA: {question}

Svara på svenska med sidcitat."""

    response = anthropic_client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=1024,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_message}],
    )
    return response.content[0].text


# ---------- Databas ----------
def get_company_id(ticker: str) -> str:
    """Hämtar company_id för en ticker. Bolaget måste redan finnas (seedas separat)."""
    response = supabase.table("companies").select("id").eq("ticker", ticker).execute()
    if not response.data:
        raise ValueError(
            f"❌ Hittade inget bolag med ticker '{ticker}'. Kör seed-skriptet först."
        )
    return response.data[0]["id"]


def get_or_create_document(company_id: str) -> str:
    """Hämtar (eller skapar) dokument-raden för rapporten vi indexerar.
    Chunks länkas både till bolaget och till dokumentet för spårbarhet."""
    existing = (
        supabase.table("documents")
        .select("id")
        .eq("company_id", company_id)
        .eq("title", DOCUMENT_TITLE)
        .execute()
    )
    if existing.data:
        return existing.data[0]["id"]

    response = (
        supabase.table("documents")
        .insert(
            {
                "company_id": company_id,
                "doc_type": DOCUMENT_TYPE,
                "title": DOCUMENT_TITLE,
            }
        )
        .execute()
    )
    return response.data[0]["id"]


def count_existing_chunks(company_id: str) -> int:
    """Räknar hur många chunks som redan finns för bolaget (för att undvika dubbelindexering)."""
    response = (
        supabase.table("chunks")
        .select("id", count="exact")
        .eq("company_id", company_id)
        .execute()
    )
    return response.count or 0


def store_chunks(chunks: list[Chunk], company_id: str, document_id: str) -> None:
    """Sparar chunks + embeddings i Supabase i batchar (snabbare än en rad i taget)."""
    rows = [
        {
            "company_id": company_id,
            "document_id": document_id,
            "chunk_text": c.text,
            "page_number": c.page,
            "embedding": c.embedding,
        }
        for c in chunks
    ]
    for i in range(0, len(rows), INSERT_BATCH):
        batch = rows[i:i + INSERT_BATCH]
        supabase.table("chunks").insert(batch).execute()
        print(f"  sparade {min(i + INSERT_BATCH, len(rows))}/{len(rows)} chunks i databasen")


# ---------- Pipeline ----------
def build_or_load_index() -> str:
    """Säkerställer att Volvos chunks finns i databasen och returnerar company_id.
    Hoppar över indexering om chunks redan finns — annars läser, chunkar,
    embeddar PDF:en och sparar allt i Supabase."""
    company_id = get_company_id(COMPANY_TICKER)

    existing = count_existing_chunks(company_id)
    if existing > 0:
        print(f"📦 {existing} chunks finns redan i databasen — hoppar över indexering")
        return company_id

    if not PDF_PATH.exists():
        raise FileNotFoundError(
            f"❌ Hittade inte {PDF_PATH}. "
            f"Ladda ner Volvos kvartalsrapport och döp om den."
        )

    print(f"🔨 Bygger index från {PDF_PATH}")
    document_id = get_or_create_document(company_id)
    pages = extract_pdf_text(PDF_PATH)
    chunks = chunk_pages(pages)
    print(f"🧠 Embeddar chunks (kostnad ca $0.02)...")
    chunks = embed_chunks(chunks)
    store_chunks(chunks, company_id, document_id)
    print(f"💾 Sparade {len(chunks)} chunks i Supabase")

    return company_id


def ask(question: str, company_id: str) -> None:
    """Ställer en fråga och printar svaret + använda källor."""
    print("\n" + "=" * 70)
    print(f"❓ FRÅGA: {question}")
    print("=" * 70)

    relevant = find_relevant_chunks(question, company_id)
    answer = answer_question(question, relevant)

    print(f"\n💡 SVAR:\n{answer}\n")
    print("📎 ANVÄNDA KÄLLOR (för manuell verifiering):")
    for c in relevant:
        preview = c.text[:120].replace("\n", " ")
        score = f"{c.similarity:.3f}" if c.similarity is not None else "?"
        print(f"  - s. {c.page} (likhet {score}): {preview}...")


# ---------- Huvudprogram ----------
def main():
    company_id = build_or_load_index()

    test_questions = [
    # Tabell-fråga — testa om pdfplumber fångade siffror i tabeller
    "Vad var nettoomsättningen per segment (Trucks, Construction Equipment, Buses) under kvartalet?",

    # Jämförelsefråga — kräver att AI:n förstår kontext
    "Jämför rörelsemarginalen i Q3 mot samma kvartal förra året.",

    # Trick-fråga — finns inte i rapporten, testa om AI:n hittar på eller säger "framgår inte"
    "Vad var Volvos resultat under 2010?",

    # Kvalitativ fråga — kräver tolkning av VD:ns ton
    "Vilka är de tre största orosmolnen som VD:n tar upp i sin VD-kommentar?",
    ]

    for q in test_questions:
        ask(q, company_id)

    print("\n" + "=" * 70)
    print("✅ Klart!")
    print("=" * 70)
    print("\n📝 NU: öppna PDF:en och verifiera att svaren stämmer.")
    print("   Anteckna allt som är fel eller suspekt.")
    print("\n💬 Ställ dina egna frågor — modifiera test_questions och kör igen.")


if __name__ == "__main__":
    main()