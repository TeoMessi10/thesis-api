"""
Thesis — RAG-spike
Indexerar en kvartalsrapport (PDF) och svarar på frågor med källhänvisningar.

Körning: python rag.py
"""

import os
import pickle
import re
from pathlib import Path
from dataclasses import dataclass
from typing import Optional

import numpy as np
import pdfplumber
from dotenv import load_dotenv
from openai import OpenAI
from anthropic import Anthropic

# ---------- Setup ----------
load_dotenv()

openai_client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
anthropic_client = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

PDF_PATH = Path("volvo_q3.pdf")
CACHE_PATH = Path("embeddings.pkl")

# Tuning-parametrar — bra defaults
CHUNK_SIZE_TOKENS = 400     # ungefär — vi använder ord som proxy
CHUNK_OVERLAP_TOKENS = 100
TOP_K = 10                # hur många chunks vi skickar till LLM
EMBED_MODEL = "text-embedding-3-small"
CLAUDE_MODEL = "claude-sonnet-4-5"


# ---------- Datatyper ----------
@dataclass
class Chunk:
    """En textbit + metadata."""
    chunk_id: int
    page: int
    text: str
    embedding: Optional[list[float]] = None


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
def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Cosinus-likhet mellan två vektorer."""
    a_arr = np.array(a)
    b_arr = np.array(b)
    return float(np.dot(a_arr, b_arr) / (np.linalg.norm(a_arr) * np.linalg.norm(b_arr)))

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


def find_relevant_chunks(query: str, chunks: list[Chunk], top_k: int = TOP_K) -> list[Chunk]:
    """Hittar de top_k chunks som är mest relevanta för frågan.
    Översätter frågan till engelska först för bättre matchning mot engelska rapporter."""
    search_query = translate_query_to_english(query)
    query_embedding = embed_text(search_query)
    scored = [(cosine_similarity(query_embedding, c.embedding), c) for c in chunks]
    scored.sort(key=lambda x: x[0], reverse=True)
    return [c for _, c in scored[:top_k]]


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


# ---------- Pipeline ----------
def build_or_load_index() -> list[Chunk]:
    """Bygger index från PDF, eller laddar från cache om det finns."""
    if CACHE_PATH.exists():
        print(f"📦 Laddar cache från {CACHE_PATH}")
        with open(CACHE_PATH, "rb") as f:
            return pickle.load(f)

    if not PDF_PATH.exists():
        raise FileNotFoundError(
            f"❌ Hittade inte {PDF_PATH}. "
            f"Ladda ner Volvos kvartalsrapport och döp om den."
        )

    print(f"🔨 Bygger index från {PDF_PATH}")
    pages = extract_pdf_text(PDF_PATH)
    chunks = chunk_pages(pages)
    print(f"🧠 Embeddar chunks (kostnad ca $0.02)...")
    chunks = embed_chunks(chunks)

    with open(CACHE_PATH, "wb") as f:
        pickle.dump(chunks, f)
    print(f"💾 Sparade till {CACHE_PATH}")

    return chunks


def ask(question: str, chunks: list[Chunk]) -> None:
    """Ställer en fråga och printar svaret + använda källor."""
    print("\n" + "=" * 70)
    print(f"❓ FRÅGA: {question}")
    print("=" * 70)

    relevant = find_relevant_chunks(question, chunks)
    answer = answer_question(question, relevant)

    print(f"\n💡 SVAR:\n{answer}\n")
    print("📎 ANVÄNDA KÄLLOR (för manuell verifiering):")
    for c in relevant:
        preview = c.text[:120].replace("\n", " ")
        print(f"  - s. {c.page}: {preview}...")


# ---------- Huvudprogram ----------
def main():
    chunks = build_or_load_index()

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
        ask(q, chunks)

    print("\n" + "=" * 70)
    print("✅ Klart!")
    print("=" * 70)
    print("\n📝 NU: öppna PDF:en och verifiera att svaren stämmer.")
    print("   Anteckna allt som är fel eller suspekt.")
    print("\n💬 Ställ dina egna frågor — modifiera test_questions och kör igen.")


if __name__ == "__main__":
    main()