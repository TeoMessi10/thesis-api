"""Offline-tester för kontrollen av nyckeltal mot källtexten.

Fixturerna är utdrag ur bolagens publicerade Q3-rapporter 2026, delade i chunks
precis som i databasen.
"""
import json
from pathlib import Path

import pytest

from app.rag.metric_verification import is_metric_supported

FIXTURES = Path(__file__).parent / "fixtures"
VOLVO = json.loads((FIXTURES / "volvo_q3_2026_chunks.json").read_text("utf-8"))
ERICSSON = json.loads((FIXTURES / "ericsson_q3_2026_chunks.json").read_text("utf-8"))


def _supported(value: str, text: str, period: str | None = "Q3 2026") -> bool:
    return is_metric_supported(value, 1, [{"page_number": 1, "chunk_text": text}], period)


@pytest.mark.parametrize(
    ("chunks", "value", "page"),
    [
        (VOLVO, "119.525", 2),
        (VOLVO, "119 525", 25),
        (VOLVO, "119,525", 25),
        (VOLVO, "119\u00a0525", 25),
        (VOLVO, "119525", 25),
        (VOLVO, "119,5", 2),
        (VOLVO, "14.354", 25),
        (VOLVO, "12,0 %", 25),
        (VOLVO, "-3.330", 25),
        (VOLVO, "−3.330", 25),
        (VOLVO, "5,29", 2),
        (ERICSSON, "59,5", 1),
        (ERICSSON, "8,9", 1),
        (ERICSSON, "14.9 %", 1),
        (ERICSSON, "59 478", 20),
        (ERICSSON, "59.478", 20),
        (ERICSSON, "8 864", 20),
    ],
)
def test_accepts_values_for_the_quarter(chunks: list[dict], value: str, page: int) -> None:
    assert is_metric_supported(value, page, chunks, "Q3 2026")


@pytest.mark.parametrize(
    ("chunks", "value", "page"),
    [
        (VOLVO, "110.765", 25),  # Q1 2026
        (VOLVO, "126.273", 25),  # Q2 2026
        (VOLVO, "110.692", 25),  # Q3 2025
        (VOLVO, "356.563", 25),  # nio månader
        (VOLVO, "356.563", 2),
        (VOLVO, "9,6", 25),  # Q1, även i en chunk som börjar mitt i tabellen
        (ERICSSON, "49 332", 20),  # Q1 2026
        (ERICSSON, "1 443", 20),
        (ERICSSON, "56,2", 1),  # Q3 2025, i tabell och inom parentes
        (ERICSSON, "161,5", 1),  # januari–september
        (ERICSSON, "161 500", 34),
        (ERICSSON, "49 332", 34),  # januari–mars
    ],
)
def test_rejects_values_from_other_periods(chunks: list[dict], value: str, page: int) -> None:
    assert not is_metric_supported(value, page, chunks, "Q3 2026")


@pytest.mark.parametrize(
    ("chunks", "value", "page"),
    [
        (VOLVO, "119.526", 25),  # finns inte
        (VOLVO, "119,6", 2),  # felavrundat
        (VOLVO, "119.525", 7),  # sidan finns inte bland källorna
        (VOLVO, "5,29", 25),  # står på en annan sida
        (VOLVO, "3.330", 25),  # tappat minustecken
        (VOLVO, "525", 25),  # del av 119.525
        (VOLVO, "119", 25),
        (ERICSSON, "478", 20),  # del av 59 478
        (ERICSSON, "49,3", 1),  # står bara i Q1-rapporten
        (ERICSSON, "1,4", 1),
        (VOLVO, "5,29 (3,71)", 2),  # två tal
        (VOLVO, "ej angivet", 2),
        (VOLVO, "", 2),
    ],
)
def test_rejects_values_that_cannot_be_verified(
    chunks: list[dict], value: str, page: int
) -> None:
    assert not is_metric_supported(value, page, chunks, "Q3 2026")


def test_negative_value_in_parentheses_is_accepted_as_written() -> None:
    assert _supported("(1,739)", "Cash flow (1,739) 2,518")
    assert not _supported("1,739", "Cash flow (1,739) 2,518")


def test_group_total_to_the_right_is_kept_when_columns_are_segments() -> None:
    text = "Industri Koncernen Mkr 2026 2025 2026 2025 Omsättning 114.014 105.244 119.525 110.692"
    assert _supported("119.525", text)


def test_quarter_header_with_another_first_quarter_is_not_judged() -> None:
    text = "Mkr Q1 2026 Q2 2026 Q3 2026 Omsättning 110,7 126,2 119,5"
    assert _supported("119,5", text)


@pytest.mark.parametrize("period", ["Helår 2025", None])
def test_columns_are_only_judged_for_quarterly_reports(period: str | None) -> None:
    assert _supported("119,5", "Omsättning 110,7 119,5", period)
