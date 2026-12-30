"""PDF → text → chunks.

Ren textbearbetning utan externa anrop. Varje chunk representeras som en
dict med `page_number` och `chunk_text` så att spårbarheten (sidnummer)
följer med hela vägen till databasen.
"""
import re
from pathlib import Path

import pdfplumber

from app.config import settings


# Latin-1-bokstäver, så att även t.ex. é, ü, æ och ø räknas (inte bara åäö).
_LOWER = "a-zß-öø-ÿ"
_UPPER = "A-ZÀ-ÖØ-Þ"

# Ord som följer på ett utelämnat efterled: "års- och hållbarhetsredovisning",
# "short- and long-term". Där hör bindestrecket till texten.
_CONJUNCTIONS = "och|eller|samt|respektive|till|og|and|or|to"

# En avstavning är "bokstäver- bokstäver" med samma skiftläge på båda sidor.
# Blandat skiftläge ("EBIT- marginal", "Asia- Pacific") är ett riktigt
# bindestreck. Minst två bokstäver krävs på varje sida: ord avstavas inte efter
# en ensam bokstav, och kreditbetyg som "A-" och "BBB- Stable" ska bevaras.
_HYPHENATION = re.compile(
    rf"(?:(?<=[{_LOWER}{_UPPER}][{_LOWER}])- (?=[{_LOWER}]{{2}})"
    rf"|(?<=[{_UPPER}]{{2}})- (?=[{_UPPER}]{{2}}))"
    rf"(?!(?i:{_CONJUNCTIONS})\b)"
)


def clean_text(text: str) -> str:
    """Normaliserar whitespace och slår ihop avstavade ord.

    Minustecken, intervall och tankstreck bevaras, så att siffror inte ändrar
    betydelse på vägen från rapporten till databasen.
    """
    text = re.sub(r"\s+", " ", text)
    text = _HYPHENATION.sub("", text)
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
