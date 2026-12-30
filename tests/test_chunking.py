"""Offline-enhetstester för `app/rag/chunking.py`.

Körs helt utan nätverk, riktiga API-nycklar eller databas. `app.config`
kräver att vissa miljövariabler finns vid import (den anropar `_require`),
så vi sätter dummy-värden *innan* vi importerar `app.rag.chunking`.

Kör: pytest tests/test_chunking.py
"""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

# Gör att `app`-paketet hittas när testerna körs från projektroten.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Dummy-miljövariabler så att `app.config._require` inte felar i en ren miljö
# utan .env-fil. `setdefault` rör inte riktiga värden om de redan är satta,
# så det stör inte test_qa.py (som behöver riktiga nycklar).
for _name in (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "SUPABASE_URL",
    "SUPABASE_KEY",
    "SUPABASE_JWT_SECRET",
):
    os.environ.setdefault(_name, f"test-{_name.lower()}")

import pytest

from app.rag import chunking
from app.rag.chunking import chunk_pages, clean_text, extract_page_heading


# --------------------------------------------------------------------------- #
# clean_text
# --------------------------------------------------------------------------- #
class TestCleanText:
    def test_collapses_tabs_newlines_and_multiple_spaces(self) -> None:
        raw = "foo\tbar\n\nbaz   qux\t\tend"
        assert clean_text(raw) == "foo bar baz qux end"

    def test_trims_leading_and_trailing_whitespace(self) -> None:
        assert clean_text("   \t hello world \n  ") == "hello world"

    def test_joins_hyphenated_line_break(self) -> None:
        # "develop-\nment" ska bli "development" (avstavning över radbrytning).
        assert clean_text("develop-\nment") == "development"

    def test_joins_hyphen_followed_by_multiple_spaces(self) -> None:
        # Bindestreck direkt efter en bokstav + whitespace + bokstav = avstavning.
        assert clean_text("inter-   national") == "international"

    def test_joins_hyphen_space_only_when_attached_to_preceding_word(self) -> None:
        assert clean_text("foo- bar") == "foobar"
        assert clean_text("foo - bar") == "foo - bar"

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("The develop-\nment of sales", "The development of sales"),
            ("In-\nternational sales", "International sales"),
            ("profit-  \n  ability", "profitability"),
            ("profit-\r\nability", "profitability"),
            ("redo-\nvisning", "redovisning"),
            ("Rörelse-\nresultat", "Rörelseresultat"),
            ("för-\nändring", "förändring"),
            ("bolagsstäm-\nma", "bolagsstämma"),
            ("rå-\nämne", "råämne"),
            ("miljö-\nåtgärder", "miljöåtgärder"),
            ("ÅRSREDO-\nVISNING", "ÅRSREDOVISNING"),
            ("FÖR-\nÄNDRING", "FÖRÄNDRING"),
            ("omkost-\nninger på søn-\nær", "omkostninger på sønær"),
            ("redo-\nvisning och ut-\nveckling", "redovisning och utveckling"),
            # Börjar på en konjunktion men är inte en: ska slås ihop.
            ("ut-\ntillverkning", "uttillverkning"),
            ("cus-\ntomer", "customer"),
        ],
    )
    def test_joins_hyphenated_words(self, raw: str, expected: str) -> None:
        assert clean_text(raw) == expected

    @pytest.mark.parametrize(
        "text",
        [
            "Net result - 123 MSEK",
            "Net result -123 MSEK",
            "-123",
            "- 123",
            "(-123)",
            "Rörelseresultat -1 234,5 MSEK",
            "Resultat per aktie - 0,45 kr",
            "Förändring -12 % jämfört med - 8 %",
            "123 - 45 - -6",
        ],
    )
    def test_preserves_minus_signs(self, text: str) -> None:
        assert clean_text(text) == text

    @pytest.mark.parametrize(
        "text",
        [
            "2024 - 2025",
            "2024-2025",
            "Q1 - Q4",
            "Q1-Q4",
            "januari - mars 2025",
            "January - March 2025",
            "10-15 %",
            "sidorna 4 - 7",
        ],
    )
    def test_preserves_ranges(self, text: str) -> None:
        assert clean_text(text) == text

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Net result -\n123 MSEK", "Net result - 123 MSEK"),
            ("Net result\n-123 MSEK", "Net result -123 MSEK"),
            ("2024 -\n2025", "2024 - 2025"),
            ("2024-\n2025", "2024- 2025"),
            ("Q1 -\nQ4", "Q1 - Q4"),
            ("Q1-\nQ4", "Q1- Q4"),
        ],
    )
    def test_preserves_minus_and_ranges_across_line_breaks(
        self, raw: str, expected: str
    ) -> None:
        assert clean_text(raw) == expected

    @pytest.mark.parametrize(
        "text",
        [
            "års- och hållbarhetsredovisning",
            "ÅRS- OCH HÅLLBARHETSREDOVISNING",
            "in- eller utlåning",
            "kund- samt leverantörsavtal",
            "köp- respektive säljoptioner",
            "små- till medelstora bolag",
            "short- and long-term",
            "short- or long-term",
            "medium- to long-term",
        ],
    )
    def test_preserves_suspended_compounds(self, text: str) -> None:
        assert clean_text(text) == text
        assert clean_text(text.replace("- ", "-\n")) == text

    @pytest.mark.parametrize(
        "text",
        [
            "långsiktig e-handel",
            "Volvo - ett svenskt bolag",
            "EBIT- marginal",
            "Asia- Pacific",
            "rating A- BBB",
            "rating BBB- Stable",
        ],
    )
    def test_preserves_other_hyphens(self, text: str) -> None:
        assert clean_text(text) == text

    def test_mixed_hyphenation_minus_and_range(self) -> None:
        raw = "Års- och hållbarhetsredo-\nvisning 2024 - 2025:\nresul-\ntat - 123 MSEK"
        expected = "Års- och hållbarhetsredovisning 2024 - 2025: resultat - 123 MSEK"
        assert clean_text(raw) == expected

    def test_combined_normalization(self) -> None:
        raw = "  Volvo\tredo-\nvisning   för\n\náret  "
        assert clean_text(raw) == "Volvo redovisning för áret"


# --------------------------------------------------------------------------- #
# extract_page_heading
# --------------------------------------------------------------------------- #
class TestExtractPageHeading:
    def test_extracts_heading_after_page_number(self) -> None:
        assert extract_page_heading("brödtext här 3 CEO'S COMMENTS") == "CEO'S COMMENTS"

    def test_handles_swedish_letters(self) -> None:
        text = "lite text 5 ÅRSREDOVISNING FÖR ÅRET"
        assert extract_page_heading(text) == "ÅRSREDOVISNING FÖR ÅRET"

    def test_handles_ampersand(self) -> None:
        assert extract_page_heading("blah 7 RESEARCH & DEVELOPMENT") == "RESEARCH & DEVELOPMENT"

    def test_handles_apostrophe(self) -> None:
        assert extract_page_heading("x 9 DRIVER'S MANUAL") == "DRIVER'S MANUAL"

    def test_picks_last_match_when_multiple(self) -> None:
        text = "10 FIRST SECTION lite brödtext 20 SECOND SECTION"
        assert extract_page_heading(text) == "SECOND SECTION"

    def test_returns_empty_when_no_heading(self) -> None:
        assert extract_page_heading("ingen rubrik här utan versaler") == ""

    def test_returns_empty_when_number_followed_by_lowercase(self) -> None:
        assert extract_page_heading("sidan 3 lower case text") == ""


# --------------------------------------------------------------------------- #
# chunk_pages
# --------------------------------------------------------------------------- #
class TestChunkPages:
    def _words_of(self, chunk_text: str) -> list[str]:
        return chunk_text.split()

    def test_overlap_matches_settings(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # int(8 * 0.75) = 6 ord per chunk, int(4 * 0.75) = 3 ord overlap.
        fake = SimpleNamespace(chunk_size_tokens=8, chunk_overlap_tokens=4)
        monkeypatch.setattr(chunking, "settings", fake)

        words_per_chunk = int(fake.chunk_size_tokens * 0.75)
        overlap_words = int(fake.chunk_overlap_tokens * 0.75)
        assert (words_per_chunk, overlap_words) == (6, 3)

        text = " ".join(f"w{i}" for i in range(10))  # gemener → ingen rubrik
        chunks = chunk_pages([(1, text)])

        assert len(chunks) == 3
        assert self._words_of(chunks[0]["chunk_text"]) == [f"w{i}" for i in range(6)]

        for a, b in zip(chunks, chunks[1:]):
            tail = self._words_of(a["chunk_text"])[-overlap_words:]
            head = self._words_of(b["chunk_text"])[:overlap_words]
            assert tail == head
            assert len(tail) == overlap_words

    def test_realistic_default_settings_overlap(self) -> None:
        from app.config import settings

        words_per_chunk = int(settings.chunk_size_tokens * 0.75)
        overlap_words = int(settings.chunk_overlap_tokens * 0.75)
        assert words_per_chunk > overlap_words > 0

        text = " ".join(f"token{i}" for i in range(words_per_chunk * 2))
        chunks = chunk_pages([(1, text)])

        assert len(chunks) >= 2
        assert len(self._words_of(chunks[0]["chunk_text"])) == words_per_chunk
        for a, b in zip(chunks, chunks[1:]):
            tail = self._words_of(a["chunk_text"])[-overlap_words:]
            head = self._words_of(b["chunk_text"])[:overlap_words]
            assert tail == head

    def test_page_numbers_preserved_across_pages(self, monkeypatch: pytest.MonkeyPatch) -> None:
        fake = SimpleNamespace(chunk_size_tokens=8, chunk_overlap_tokens=4)
        monkeypatch.setattr(chunking, "settings", fake)

        page_a = " ".join(f"a{i}" for i in range(10))
        page_b = " ".join(f"b{i}" for i in range(8))
        chunks = chunk_pages([(2, page_a), (7, page_b)])

        a_chunks = [c for c in chunks if c["page_number"] == 2]
        b_chunks = [c for c in chunks if c["page_number"] == 7]
        assert a_chunks and b_chunks
        assert len(a_chunks) + len(b_chunks) == len(chunks)
        assert all("a" in c["chunk_text"] for c in a_chunks)
        assert all(c["chunk_text"].split()[0].startswith("b") for c in b_chunks)

    def test_heading_prefix_is_prepended(self) -> None:
        text = "3 CEO'S COMMENTS detta är brödtext om kvartalet"
        chunks = chunk_pages([(1, text)])
        assert chunks
        for c in chunks:
            assert c["chunk_text"].startswith("[CEO'S COMMENTS] ")

    def test_heading_prefix_is_prepended_to_every_chunk(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Rubrikprefixet läggs på *inuti* chunk-loopen, så det ska upprepas på
        # varje chunk när en sida delas i flera.
        fake = SimpleNamespace(chunk_size_tokens=8, chunk_overlap_tokens=4)
        monkeypatch.setattr(chunking, "settings", fake)

        body = " ".join(f"w{i}" for i in range(20))
        text = f"3 CEO'S COMMENTS {body}"
        chunks = chunk_pages([(1, text)])

        assert len(chunks) >= 2
        for c in chunks:
            assert c["chunk_text"].startswith("[CEO'S COMMENTS] ")

    def test_no_prefix_when_no_heading(self) -> None:
        text = "detta är en vanlig sida utan någon rubrik i sidfoten"
        chunks = chunk_pages([(1, text)])
        assert chunks
        for c in chunks:
            assert not c["chunk_text"].startswith("[")
            assert c["chunk_text"] == text  # kort text → en enda chunk, oförändrad

    def test_empty_and_whitespace_pages_are_skipped(self) -> None:
        pages = [
            (1, ""),
            (2, "   \t\n  "),
            (3, "riktig text på sidan tre med innehåll"),
        ]
        chunks = chunk_pages(pages)

        assert all(c["page_number"] == 3 for c in chunks)
        assert len(chunks) >= 1
        assert all(c["chunk_text"].strip() for c in chunks)

    def test_no_empty_chunks_produced(self, monkeypatch: pytest.MonkeyPatch) -> None:
        fake = SimpleNamespace(chunk_size_tokens=8, chunk_overlap_tokens=4)
        monkeypatch.setattr(chunking, "settings", fake)

        text = " ".join(f"x{i}" for i in range(25))
        chunks = chunk_pages([(1, text)])
        assert chunks
        assert all(c["chunk_text"].strip() for c in chunks)
