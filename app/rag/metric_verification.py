"""Kontrollerar att ett extraherat nyckeltal verkligen står i källtexten.

Ren textbearbetning utan externa anrop. Två saker kontrolleras:

1. Talet finns på den citerade sidan. Bara tusentalsavgränsaren får skilja
   ("119.525", "119 525" och "119525" är samma tal). Avrundning och
   omräkning godtas inte, för då går siffran inte att hitta i rapporten.
2. Talet står inte i fel kolumn. I en tabell som "3/2026 2/2026 1/2026 ..."
   finns även andra kvartals värden i texten, så punkt 1 räcker inte.
"""
import re

_MINUS = r"\-−–"
_THOUSANDS_SEPARATOR = "[ .,]"

# "Avgränsat tal" provas först, så att "119.525" läses som 119525.
_SINGLE_NUMBER = re.compile(
    rf"[^\d{_MINUS}(]*(?P<sign>[{_MINUS}(]?) ?"
    rf"(?P<integer>\d{{1,3}}(?:{_THOUSANDS_SEPARATOR}\d{{3}})+|\d+)"
    r"(?:[.,](?P<decimals>\d+))?\D*"
)

# "Q3", "Q3 2026", "Kv 3", "3/2026"
_QUARTER_LABEL = r"(?<!\S)(?:(?:Q|Kv\.? ?)[1-4](?:[ /-]20\d{2})?|[1-4]/20\d{2})(?!\S)"
_WORD = r"[^\s\d]+(?!\S)"

_CUMULATIVE_LABEL = r"(?<!\S)(?i:jan)[-–](?i:mar|jun|sep|dec)\w*(?!\S)"

# En rubrikrad är en av tre sorter: minst två kvartalsetiketter i följd (med
# enstaka ord som "Förändring" emellan) och resten av raden, bara ackumulerade
# perioder ("Jan-sep Jan-jun Jan-mar"), eller bara årtal.
_TABLE_HEADER = re.compile(
    rf"(?P<quarters>{_QUARTER_LABEL}(?:(?: {_WORD}){{0,3}} {_QUARTER_LABEL})+)"
    rf"(?: (?:20\d{{2}}(?!\S)|{_WORD}))*"
    rf"|(?P<cumulative>{_CUMULATIVE_LABEL}(?: {_CUMULATIVE_LABEL})+)"
    r"|(?<!\S)20\d{2}(?: 20\d{2})+(?!\S)"
)

# Tabellcell precis före talet: en siffra, en procentsats eller ett tomt streck.
_PRECEDING_CELL = re.compile(rf"(?:\d ?%?|(?<=\s)[{_MINUS}—])\s*\(?$")


def is_metric_supported(
    value: str, page_number: int, chunks: list[dict], period: str | None
) -> bool:
    """Står värdet på den citerade sidan, i en kolumn som kan gälla `period`?"""
    pattern = _value_pattern(value)
    if pattern is None:
        return False
    return any(
        not _is_fragment(match) and not _is_in_other_period_column(match, period)
        for chunk in chunks
        if chunk["page_number"] == page_number
        for match in pattern.finditer(chunk["chunk_text"])
    )


def _value_pattern(value: str) -> re.Pattern[str] | None:
    """Mönster som hittar talet oavsett tusentalsavgränsare, None om det inte är ett tal."""
    number = _SINGLE_NUMBER.fullmatch(re.sub(r"\s+", " ", value))
    if number is None:
        return None

    digits = re.sub(r"\D", "", number["integer"])
    pattern = re.sub(r"(?<=\d)(?=(?:\d{3})+$)", f"{_THOUSANDS_SEPARATOR}?", digits)
    if number["decimals"]:
        pattern += rf"[.,]{number['decimals']}"

    # Ett tal inom parentes är jämförelseperioden: "119,5 (110,7)". Det godtas
    # bara om värdet självt återgetts så, som negativa tal i engelska rapporter.
    if number["sign"] == "(":
        before = r"\("
    elif number["sign"]:
        before = rf"(?<![\w(])[{_MINUS}]"
    else:
        before = rf"(?<![\d.,({_MINUS}])"
    return re.compile(rf"{before}(?P<number>{pattern})(?!\d)(?![.,]\d)")


def _is_fragment(match: re.Match[str]) -> bool:
    """Är träffen bara en del av ett större tal, som "525" i "119 525"?

    Bara möjligt när rapporten avgränsar tusental med mellanslag. Med punkt
    eller komma är ett mellanslag alltid en kolumngräns.
    """
    text = match.string
    integer = re.split(r"[.,]", match["number"])[0]
    if len(integer) > 3 or re.search(r"\d[.,]\d{3}(?!\d)", text):
        return False
    continues_before = len(integer) == 3 and re.search(
        r"(?<![\w.,])\d{1,3}(?: \d{3})* $", text[: match.start("number")]
    )
    continues_after = re.match(r" \d{3}(?!\d)", text[match.end("number"):])
    return bool(continues_before or (continues_after and match["number"] == integer))


def _is_in_other_period_column(match: re.Match[str], period: str | None) -> bool:
    """Står träffen i en tabellkolumn som inte går att knyta till kvartalet `period`?

    Kvartalet står först i raden när närmaste rubrik räknar upp kvartal och
    börjar med det sökta. Saknas rubrik börjar chunken mitt i en tabell, och då
    går bara radens första tal att lita på. Tabeller med enbart årtal lämnas:
    de har ofta flera segment i bredd, med koncernens värde längst till höger.
    """
    quarter = re.fullmatch(r"Q([1-4]) (.+)", period or "")
    if quarter is None:
        return False
    before = match.string[: match.start()]
    header = next(reversed(list(_TABLE_HEADER.finditer(before))), None)
    if header is None:
        return _PRECEDING_CELL.search(before) is not None
    if header["cumulative"]:
        return quarter[1] != "1"
    if header["quarters"] is None:
        return False
    first_label = re.search(_QUARTER_LABEL, header["quarters"]).group()
    if not _is_same_quarter(first_label, *quarter.groups()):
        return False
    return _PRECEDING_CELL.search(before[header.end():]) is not None


def _is_same_quarter(label: str, quarter: str, year: str) -> bool:
    """Är t.ex. "3/2026" eller "Kv 3" det sökta kvartalet? Etiketten kan sakna år."""
    label_year = re.search(r"20\d{2}", label)
    label_quarter = re.search(r"[1-4]", label).group()
    return label_quarter == quarter and (label_year is None or label_year.group() == year)
