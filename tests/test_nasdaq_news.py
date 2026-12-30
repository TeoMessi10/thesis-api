"""Offline-tester för hur rapporten väljs bland Nasdaqs PDF-bilagor.

Filnamn, sidantal och rubriker är hämtade från verkliga meddelanden 2026.
"""
from datetime import date

import httpx
import pytest

from scripts.nasdaq_news import (
    ReportPdf,
    detect_period,
    fetch_report_items,
    group_pdfs_by_release_date,
    is_report_pdf,
    select_report_pdf,
)
from scripts.report_period import period_from_first_page, period_from_headline


def _pdf(file_name: str, language: str, page_count: int, **fields: object) -> ReportPdf:
    defaults = {
        "url": f"https://attachment.example/{language}/{file_name}",
        "category_id": 153,
        "headline": "Q3 2026",
        "released_on": date(2026, 10, 22),
    }
    return ReportPdf(
        file_name=file_name, language=language, page_count=page_count, **{**defaults, **fields}
    )


def _item(**fields: object) -> dict:
    return {
        "company": "Volvo, AB",
        "categoryId": 153,
        "language": "sv",
        "headline": "Volvokoncernen - det tredje kvartalet 2026",
        "releaseTime": "2026-10-23 05:23:36 +0000",
        "attachment": [
            {
                "mimetype": "application/pdf",
                "fileName": "10228801.pdf",
                "attachmentUrl": "https://attachment.example/sv",
            }
        ],
        **fields,
    }


class TestSelectReportPdf:
    def test_skips_short_press_releases(self) -> None:
        report = _pdf("10228801.pdf", "sv", 40)
        assert select_report_pdf([_pdf("pm.pdf", "sv", 2), report]) == report

    @pytest.mark.parametrize(("page_count", "selected"), [(4, False), (5, True)])
    def test_four_pages_is_the_limit(self, page_count: int, selected: bool) -> None:
        assert bool(select_report_pdf([_pdf("a.pdf", "sv", page_count)])) is selected

    def test_skips_presentation_factbook_and_slides_even_when_longer(self) -> None:
        report = _pdf("10228213.pdf", "sv", 57)
        candidates = [
            _pdf("SEB Q3 26 Result Presentation.pdf", "sv", 90),
            _pdf("SEB Q3 26 FactBook.pdf", "sv", 90),
            _pdf("Q3 slides.pdf", "sv", 90),
            report,
        ]
        assert select_report_pdf(candidates) == report

    def test_prefers_swedish_even_when_english_is_longer(self) -> None:
        swedish = _pdf("10207189.pdf", "sv", 66)
        assert select_report_pdf([_pdf("10207199.pdf", "en", 67), swedish]) == swedish

    def test_prefer_english_for_abb(self) -> None:
        # ABB:s svenska PDF är en sammanfattning på 16 sidor.
        english = _pdf("ABB-Q3-2026-press-release.pdf", "en", 61)
        candidates = [_pdf("10196579.pdf", "sv", 16), english]
        assert select_report_pdf(candidates, prefer_english=True) == english

    def test_prefer_english_for_astrazeneca_skips_the_summary(self) -> None:
        report = _pdf("AZN 2026 Q3 - Announcement 2.pdf", "en", 41)
        candidates = [_pdf("10302277.pdf", "en", 2), report]
        assert select_report_pdf(candidates, prefer_english=True) == report

    def test_falls_back_to_english_when_swedish_is_only_a_press_release(self) -> None:
        english = _pdf("report.pdf", "en", 30)
        assert select_report_pdf([_pdf("pm.pdf", "sv", 2), english]) == english

    def test_finnish_notice_ranks_below_swedish_and_english(self) -> None:
        # Nordeas finska meddelande bär samma engelska PDF som det engelska.
        english = _pdf("Q3 ENG.pdf", "en", 62)
        assert select_report_pdf([_pdf("Q3 ENG.pdf", "fi", 62), english]) == english

    def test_picks_the_longest_report(self) -> None:
        annual = _pdf("03039621.pdf", "sv", 350, category_id=270)
        candidates = [_pdf("Pillar 3 2025.pdf", "sv", 113, category_id=270), annual]
        assert select_report_pdf(candidates) == annual

    def test_quarterly_report_beats_annual_report_released_the_same_day(self) -> None:
        # H&M släppte båda 2026-03-26.
        quarterly = _pdf("q1.pdf", "sv", 30)
        annual = _pdf("ar.pdf", "sv", 99, category_id=270)
        assert select_report_pdf([annual, quarterly]) == quarterly

    def test_choice_is_stable_when_the_same_pdf_is_published_twice(self) -> None:
        first = _pdf("ar.pdf", "sv", 230, url="https://attachment.example/a")
        second = _pdf("ar.pdf", "sv", 230, url="https://attachment.example/b")
        assert select_report_pdf([first, second]) == select_report_pdf([second, first])

    def test_returns_none_without_a_real_report(self) -> None:
        assert select_report_pdf([]) is None
        assert select_report_pdf([_pdf("pm.pdf", "sv", 1)]) is None


@pytest.mark.parametrize(
    ("mimetype", "file_name", "expected"),
    [
        ("application/pdf", "10228801.pdf", True),
        ("application/octet-stream", "report.PDF", True),
        ("application/vnd.ms-excel", "2026 Q3 Financial tables.xlsx", False),
        ("application/zip", "abvolvo-2025-12-31-1-sv.zip", False),
        ("application/pdf", "Q3 2026 Investor presentation for Web.pdf", False),
        ("application/pdf", "Fact book Q3.pdf", False),
    ],
)
def test_is_report_pdf(mimetype: str, file_name: str, expected: bool) -> None:
    assert is_report_pdf(mimetype, file_name) is expected


def test_groups_by_stockholm_date_newest_first() -> None:
    groups = group_pdfs_by_release_date(
        [
            _item(releaseTime="2026-07-17 05:20:00 +0000"),
            _item(releaseTime="2026-10-20 04:52:00 +0000"),
            _item(releaseTime="2026-10-20 04:50:00 +0000", language="en"),
            _item(releaseTime="2026-10-20 22:30:00 +0000"),  # 00:30 den 21:a i Stockholm
            _item(releaseTime="2026-11-01 08:00:00 +0000", attachment=[]),
        ]
    )
    assert [(group[0].released_on, len(group)) for group in groups] == [
        (date(2026, 10, 21), 1),
        (date(2026, 10, 20), 2),
        (date(2026, 7, 17), 1),
    ]


def test_fetch_keeps_only_reports_from_the_requested_company() -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        items = [_item(categoryId=category) for category in (153, 78, 73, 270, 75, 436)]
        items.append(_item(company="Volvo Car AB"))
        return httpx.Response(200, json={"results": {"item": items}, "count": len(items)})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        items = fetch_report_items(client, "Volvo, AB")

    assert [item["categoryId"] for item in items] == [153, 78, 73, 270]
    assert {item["company"] for item in items} == {"Volvo, AB"}
    assert requests[0].url.params["company"] == "Volvo, AB"
    assert requests[0].url.params["limit"] == "200"


@pytest.mark.parametrize(
    ("headline", "period"),
    [
        ("Volvokoncernen - det tredje kvartalet 2026", "Q3 2026"),
        ("SKF Kv3 2026: Förbättrad marginal", "Q3 2026"),
        ("Third-quarter report 2026", "Q3 2026"),
        ("Delårsrapport Kvartal 1 2026", "Q1 2026"),
        ("NIBE Industrier AB (publ), Interim Report 3, 2026", "Q3 2026"),
        ("H & M Hennes & Mauritz AB Niomånadersrapport 2026", "Q3 2026"),
        ("Handelsbankens delårsrapport\xa0Januari - september 2026", "Q3 2026"),
        ("Alfa Laval AB (publ) Interim report 1 July - 30 September 2026", "Q3 2026"),
        ("Halvårsrapport Q2 2026", "Q2 2026"),
        ("Resultat för första halvåret 2026 och beslut om halvårsutdelning", "Q2 2026"),
        ("Tele2 reports Q4 and full‑year 2025 results", "Q4 2025"),
        ("Tele2 reports fourth quarter 2024 results and guidance for 2025", "Q4 2024"),
        ("Swedbanks bokslutskommuniké 2025", "Q4 2025"),
        ("Bokslutskommuniké 1 april 2025 - 31 mars 2026", "Q4 2025/2026"),
        ("Addtechs årsredovisning för 2025/2026 offentliggjord", "Helår 2025/2026"),
        ("Boliden publishes Annual and Sustainability Report 2025", "Helår 2025"),
        ("3rd Quarter Results", None),
        ("Bokslutskommuniké", None),
        ("Stable growth and improved operating margin", None),
    ],
)
def test_period_from_headline(headline: str, period: str | None) -> None:
    assert period_from_headline(headline) == period


@pytest.mark.parametrize(
    ("page_text", "period"),
    [
        ("30 October 2026\nAstraZeneca results: 9M and Q3 2026\nQ3 2025", "Q3 2026"),
        ("INTERIM REPORT 1 2026\nQ1\n2026\nQ1 Q1 FY\n2026 2025", "Q1 2026"),
        ("Årsredovisning\n2025\nNordea Årsredovisning 2025 1", "Helår 2025"),
        ("Bokslutskommuniké\nMarknaden som rådde 2025 består under 2026", None),
    ],
)
def test_period_from_first_page(page_text: str, period: str | None) -> None:
    assert period_from_first_page(page_text) == period


def test_period_falls_back_to_the_other_language() -> None:
    swedish = _pdf("sv.pdf", "sv", 37, category_id=73, headline="Bokslutskommuniké")
    english = _pdf("en.pdf", "en", 37, category_id=73, headline="Year-end report 2025")
    assert detect_period(swedish, [swedish, english]) == "Q4 2025"
