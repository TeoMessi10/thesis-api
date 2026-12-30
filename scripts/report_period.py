"""Läser ut vilken period en rapport avser, t.ex. "Q3 2026".

Perioden läses alltid ur rapportens rubrik eller förstasida. Går den inte att
läsa ut returneras None: den gissas aldrig från publiceringsdatumet, eftersom
flera bolag har brutet räkenskapsår.
"""
import re

_YEAR = r"20\d{2}(?:/(?:20)?\d{2})?"

# "1 april 2025 - 31 mars 2026" → brutet räkenskapsår 2025/2026.
_SPLIT_FISCAL_YEAR = re.compile(r"(20\d{2}) - \d{1,2} \w+ (20\d{2})")

_ANNUAL_REPORT = re.compile(
    r"årsredovisning|hållbarhetsredovisning"
    r"|annual(?:-? (?:and|&) sustainability)? report",
    re.IGNORECASE,
)

# Provas i ordning. Uttryckliga kvartal går före ord som "bokslut" och "halvår",
# som i sin tur går före månadsintervall ("1 april 2025 - 31 mars 2026" är ett
# bokslut och inte ett första kvartal).
_QUARTER_PATTERNS: tuple[tuple[int, str], ...] = (
    (1, r"\b(?:Q|Kv|kvartal |quarter )1\b|första kvartalet|\b(?:first|1st)[- ]quarter"),
    (2, r"\b(?:Q|Kv|kvartal |quarter )2\b|andra kvartalet|\b(?:second|2nd)[- ]quarter"),
    (3, r"\b(?:Q|Kv|kvartal |quarter )3\b|tredje kvartalet|\b(?:third|3rd)[- ]quarter"),
    (4, r"\b(?:Q|Kv|kvartal |quarter )4\b|fjärde kvartalet|\b(?:fourth|4th)[- ]quarter"),
    # "Interim Report 3, 2026" (NIBE), men inte "Interim report 1 July - ...".
    (1, r"interim report 1,? 20"),
    (2, r"interim report 2,? 20"),
    (3, r"interim report 3,? 20"),
    (4, r"bokslutskommuniké|bokslutsrapport|year-end report|full[- ]year"),
    (1, r"tremånadersrapport|three-month report"),
    (2, r"halvår|half-year|sexmånadersrapport|six-month report"),
    (3, r"niomånadersrapport|nine-month report"),
    (1, r"- ?(?:31 )?(?:mars|march)\b"),
    (2, r"- ?(?:30 )?(?:juni|june)\b"),
    (3, r"- ?(?:30 )?september\b"),
    (4, r"- ?(?:31 )?december\b"),
)


def _normalize(text: str) -> str:
    """Enhetliga mellanslag och bindestreck (rubrikerna blandar flera sorter)."""
    return re.sub(r"\s+", " ", re.sub(r"[‐‑–—]", "-", text))


def _find_year(text: str) -> str | None:
    split_year = _SPLIT_FISCAL_YEAR.search(text)
    if split_year:
        return "/".join(split_year.groups())
    # Första året gäller: senare årtal är ofta prognoser och mål.
    year = re.search(_YEAR, text)
    return year.group() if year else None


def period_from_headline(headline: str) -> str | None:
    """Returnerar t.ex. "Q3 2026" eller "Helår 2025", annars None."""
    text = _normalize(headline)
    year = _find_year(text)
    if not year:
        return None
    for quarter, pattern in _QUARTER_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return f"Q{quarter} {year}"
    return f"Helår {year}" if _ANNUAL_REPORT.search(text) else None


def period_from_first_page(page_text: str) -> str | None:
    """Som `period_from_headline`, men kräver att period och år står ihop.

    En förstasida innehåller många årtal, så här räcker inte att de förekommer.
    """
    text = _normalize(page_text)
    quarter = re.search(rf"\bQ[1-4] {_YEAR}", text)
    if quarter:
        return quarter.group()
    annual = re.search(rf"(?:årsredovisning|annual report) ({_YEAR})", text, re.IGNORECASE)
    return f"Helår {annual.group(1)}" if annual else None
