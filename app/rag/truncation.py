"""Trimmar ett avklippt svar till sista hela meningen.

Ett klipp kan hamna mitt i ett tal ("119" av "119 525") eller precis före
källhänvisningen. Därför behålls bara text som säkert är hel, och en mening vars
källhänvisning klippts bort tas också bort. I tveksamma fall tas hellre en
mening för mycket bort än en för lite.
"""
import re

TOO_LONG_ANSWER = (
    "Svaret blev för långt för att visas. Försök med en mer avgränsad fråga."
)

_CITATION = r"\[[^\[\]\n]+\]"

# Skiljetecken, ev. avslutande citattecken/fetstil och källhänvisningar.
_SENTENCE_END = re.compile(rf"""[.!?]["”'’)*_]*(?:[ ]*{_CITATION}[.]?)*(?=\s|$)""")
# Punktlistor och tabellrader slutar ofta med en källhänvisning utan punkt.
_LINE_END = re.compile(rf"{_CITATION}[ *_|)]*(?=\n)")

_LIST_NUMBER = re.compile(r"[\s>*_#-]*\d+")
_LAST_WORD = re.compile(r"[^\W\d_][\w.]*$")
_ABBREVIATIONS = {
    "bl.a", "ca", "d.v.s", "dvs", "exkl", "inkl", "jfr", "jmf", "kv", "m.a.o",
    "p.g.a", "pga", "resp", "sid", "t.ex", "t.o.m", "tex", "vs",
}


def trim_to_last_sentence(text: str) -> str:
    """Texten fram till sista hela meningen, eller "" om ingen mening är hel."""
    ends = [m.end() for m in _LINE_END.finditer(text)]
    ends += [m.end() for m in _SENTENCE_END.finditer(text) if _ends_sentence(text, m)]
    return text[: max(ends, default=0)].strip()


def _ends_sentence(text: str, match: re.Match[str]) -> bool:
    before, rest = text[: match.start()], text[match.end():]
    if before.rfind("[") > before.rfind("]"):
        return False  # inne i en källhänvisning: "[s. 12]"
    if rest.lstrip().startswith("["):
        return False  # meningens källhänvisning är avklippt
    if before.endswith("]") or "]" in match.group():
        return True
    if not rest:
        return False  # kan vara ett avklippt tal, eller sakna sin källhänvisning
    if match.group()[0] != ".":
        return True
    return not _is_abbreviation_or_number(before, rest)


def _is_abbreviation_or_number(before: str, rest: str) -> bool:
    """Om punkten hör till en förkortning ("t.ex.") eller ett listnummer ("2.")."""
    if _LIST_NUMBER.fullmatch(before.rpartition("\n")[2]):
        return True
    word = _LAST_WORD.search(before)
    if word and (len(word.group()) == 1 or word.group().lower() in _ABBREVIATIONS):
        return True
    same_line = rest.partition("\n")[0].strip()
    return bool(same_line) and (same_line[0].islower() or same_line[0].isdigit())
