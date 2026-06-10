"""PDF → text → chunks.

Ren textbearbetning utan externa anrop. Varje chunk representeras som en
dict med `page_number` och `chunk_text` så att spårbarheten (sidnummer)
följer med hela vägen till databasen.
"""
import re
from pathlib import Path

import pdfplumber

from app.config import settings


def clean_text(text: str) -> str:
    """Normaliserar whitespace och slår ihop avstavningar."""
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"-\s+", "", text)  # avstavningar
    return text.strip()


def extract_page_heading(text: str) -> str:
    """Plockar sidans rubrik ur sidfoten.

    Volvo skriver t.ex. '... 3 CEO'S COMMENTS' i slutet av varje sida.
    Vi fångar texten efter sidnumret och använder den som kontext-prefix.
    """
    matches = re.findall(r"\b\d{1,2}\s+([A-ZÅÄÖ][A-ZÅÄÖ\s&']{3,40})", text)
    return matches[-1].strip() if matches else ""


def extract_pdf_text(pdf_path: Path) -> list[tuple[int, str]]:
    """Returnerar [(sidnummer, text), ...] för varje sida med innehåll."""
    pages: list[tuple[int, str]] = []
    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages, start=1):
            text = clean_text(page.extract_text() or "")
            if text.strip():
                pages.append((i, text))
    print(f"📄 Extraherade text från {len(pages)} sidor")
    return pages


def chunk_pages(pages: list[tuple[int, str]]) -> list[dict]:
    """Delar varje sidas text i chunks med overlap.

    Rubriken prependas varje chunk så att embeddingen förstår kontexten
    (t.ex. att texten kommer från 'CEO'S COMMENTS').
    """
    chunks: list[dict] = []
    words_per_chunk = int(settings.chunk_size_tokens * 0.75)
    overlap_words = int(settings.chunk_overlap_tokens * 0.75)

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
