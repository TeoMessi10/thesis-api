"""Hittar börsbolagens rapporter i Nasdaq Nordics öppna nyhets-API.

Modulen känner inte till databasen. Den hämtar rapportmeddelanden, laddar ner
deras PDF-bilagor och väljer den bilaga som är själva rapporten.
"""
import re
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pdfplumber

from scripts.report_period import period_from_first_page, period_from_headline

NEWS_API_URL = "https://api.news.eu.nasdaq.com/news/query.action"

ANNUAL_REPORT = 270
REPORT_CATEGORIES = {
    153: "Interimsrapport",
    78: "Halvårsrapport",
    73: "Bokslutskommuniké",
    ANNUAL_REPORT: "Bokslut och Verksamhetsberättelse",
}

# Bilagor med högst så här många sidor är pressmeddelanden, inte rapporter.
MAX_PRESS_RELEASE_PAGES = 4
_NOT_A_REPORT = re.compile(r"presentation|fact[\s_-]?book|slides", re.IGNORECASE)
_STOCKHOLM = ZoneInfo("Europe/Stockholm")


@dataclass(frozen=True)
class ReportPdf:
    """En PDF-bilaga till ett rapportmeddelande.

    `pdf_path`, `page_count` och `size_bytes` är kända först efter nedladdning,
    `period` först när rapporten är vald.
    """

    url: str
    file_name: str
    language: str
    category_id: int
    headline: str
    released_on: date
    page_count: int = 0
    size_bytes: int = 0
    pdf_path: Path | None = None
    period: str | None = None


def create_http_client() -> httpx.Client:
    return httpx.Client(
        timeout=60,
        follow_redirects=True,
        transport=httpx.HTTPTransport(retries=3),
    )


def fetch_report_items(client: httpx.Client, nasdaq_company: str) -> list[dict]:
    """Hämtar bolagets rapportmeddelanden (övriga nyheter filtreras bort)."""
    response = client.get(
        NEWS_API_URL,
        params={
            "type": "json",
            "showAttachments": "true",
            "showCnsSpecific": "true",
            "globalGroup": "exchangeNotice",
            "globalName": "NordicMainMarkets",
            "limit": 200,
            "company": nasdaq_company,
        },
    )
    response.raise_for_status()
    # Bolagsnamnet kontrolleras även här: skulle API:t sluta filtrera får ett
    # annat bolags rapport aldrig hamna under fel ticker.
    return [
        item
        for item in response.json()["results"]["item"]
        if item["company"] == nasdaq_company and item["categoryId"] in REPORT_CATEGORIES
    ]


def is_report_pdf(mimetype: str, file_name: str) -> bool:
    """Är bilagan en PDF som inte är en presentation eller factbook?"""
    is_pdf = mimetype == "application/pdf" or file_name.lower().endswith(".pdf")
    return is_pdf and not _NOT_A_REPORT.search(file_name)


def group_pdfs_by_release_date(items: list[dict]) -> list[list[ReportPdf]]:
    """Grupperar PDF-bilagorna per publiceringsdatum, senaste datumet först.

    Svensk och engelsk version ligger i skilda meddelanden, ibland med några
    minuters mellanrum. Datumet håller ihop dem.
    """
    groups: dict[date, list[ReportPdf]] = {}
    for item in items:
        released_at = datetime.strptime(item["releaseTime"], "%Y-%m-%d %H:%M:%S %z")
        released_on = released_at.astimezone(_STOCKHOLM).date()
        for attachment in item.get("attachment", []):
            if not is_report_pdf(attachment["mimetype"], attachment["fileName"]):
                continue
            groups.setdefault(released_on, []).append(
                ReportPdf(
                    url=attachment["attachmentUrl"],
                    file_name=attachment["fileName"],
                    language=item["language"],
                    category_id=item["categoryId"],
                    headline=item["headline"],
                    released_on=released_on,
                )
            )
    return [groups[released_on] for released_on in sorted(groups, reverse=True)]


def select_report_pdf(
    candidates: list[ReportPdf], prefer_english: bool = False
) -> ReportPdf | None:
    """Väljer den fullständiga rapporten bland bilagor från samma dag.

    Korta pressmeddelanden, presentationer och factbooks sorteras bort. Därefter
    avgör, i tur och ordning: kvartalsrapport före årsredovisning (H&M släpper
    båda samma dag), rätt språk, flest sidor och störst fil.
    """
    languages = ("en", "sv") if prefer_english else ("sv", "en")

    def rank(pdf: ReportPdf) -> tuple:
        language_rank = (
            -languages.index(pdf.language) if pdf.language in languages else -len(languages)
        )
        # URL:en sist gör valet stabilt när samma PDF publicerats flera gånger.
        # Annars skulle synken kunna indexera om samma rapport varje dag.
        return (
            pdf.category_id != ANNUAL_REPORT,
            language_rank,
            pdf.page_count,
            pdf.size_bytes,
            pdf.url,
        )

    reports = [
        pdf
        for pdf in candidates
        if pdf.page_count > MAX_PRESS_RELEASE_PAGES
        and not _NOT_A_REPORT.search(pdf.file_name)
    ]
    return max(reports, key=rank, default=None)


def download_pdf(client: httpx.Client, pdf: ReportPdf, target: Path) -> ReportPdf:
    """Laddar ner bilagan till `target` och fyller i sidantal och storlek."""
    response = client.get(pdf.url)
    response.raise_for_status()
    target.write_bytes(response.content)
    with pdfplumber.open(target) as document:
        page_count = len(document.pages)
    return replace(
        pdf, pdf_path=target, page_count=page_count, size_bytes=len(response.content)
    )


def detect_period(report: ReportPdf, same_day: list[ReportPdf]) -> str | None:
    """Läser ut rapportens period, t.ex. "Q3 2026".

    Rubriken räcker oftast. Annars provas rubrikerna för samma rapport på andra
    språk ("Bokslutskommuniké" heter "Year-end report 2025" på engelska) och
    sist rapportens förstasida.
    """
    siblings = [pdf for pdf in same_day if pdf.category_id == report.category_id]
    for pdf in [report, *siblings]:
        period = period_from_headline(pdf.headline)
        if period:
            return period
    with pdfplumber.open(report.pdf_path) as document:
        return period_from_first_page(document.pages[0].extract_text() or "")


def find_latest_report(
    client: httpx.Client, nasdaq_company: str, prefer_english: bool, work_dir: Path
) -> ReportPdf | None:
    """Returnerar bolagets senaste rapport, nedladdad till `work_dir`.

    Rapportkategorierna innehåller ibland annat än rapporter (Atlas Copco lägger
    chefsutnämningar under 270). Saknar det senaste datumet en riktig rapport
    provas därför nästa.
    """
    items = fetch_report_items(client, nasdaq_company)
    for day, pdfs in enumerate(group_pdfs_by_release_date(items)):
        downloaded = [
            download_pdf(client, pdf, work_dir / f"{day}-{i}.pdf")
            for i, pdf in enumerate(pdfs)
        ]
        report = select_report_pdf(downloaded, prefer_english)
        if report:
            return replace(report, period=detect_period(report, downloaded))
    return None
