"""Synkar OMXS30-bolagens senaste rapporter från Nasdaq Nordic till databasen.

För varje bolag behålls bara den senaste rapporten. En ny rapport laddas ner,
delas i chunks, embeddas och sparas INNAN den gamla tas bort, så att ett fel på
vägen aldrig lämnar bolaget utan rapport.

Exempel:
    python scripts/sync_reports.py --dry-run                   # skriver inget
    python scripts/sync_reports.py --ticker VOLV-B --ticker ABB
    python scripts/sync_reports.py --seed-only                 # bara bolagen
"""
import argparse
import sys
import tempfile
from pathlib import Path

import httpx

# Gör att `app`-paketet hittas när skriptet körs direkt från projektroten.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import repository
from app.rag.chunking import chunk_pages, extract_pdf_text
from app.rag.embeddings import embed_texts
from scripts.nasdaq_news import (
    ANNUAL_REPORT,
    ReportPdf,
    create_http_client,
    find_latest_report,
)
from scripts.omxs30 import OMXS30, Omxs30Company


def seed_companies(companies: list[Omxs30Company]) -> None:
    """Lägger till bolagen i `companies`. Kan köras hur många gånger som helst."""
    for company in companies:
        repository.upsert_company(company.ticker, company.name, company.sector)
    print(f"🏢 {len(companies)} bolag finns i databasen")


def document_title(company: Omxs30Company, report: ReportPdf) -> str:
    """T.ex. "Volvo Q3 2026". API:t läser perioden ur titeln."""
    name = company.name.removesuffix(" AB")
    return f"{name} {report.period}" if report.period else f"{name}: {report.headline}"


def document_type(report: ReportPdf) -> str:
    """T.ex. "Q3-rapport", samma form som de dokument som indexerats för hand."""
    if report.period and report.period.startswith("Q"):
        return f"{report.period.split()[0]}-rapport"
    return "Årsredovisning" if report.category_id == ANNUAL_REPORT else "Rapport"


def reason_to_skip(report: ReportPdf, documents: list[dict]) -> str | None:
    """Varför rapporten inte ska indexeras, eller None om den ska det."""
    released_at = report.released_on.isoformat()
    if any((document["released_at"] or "") > released_at for document in documents):
        return "databasen har redan en nyare rapport"
    # Ligger det kvar fler dokument avbröts en tidigare körning innan den var
    # klar. Då görs rapporten om i stället för att hoppas över.
    if len(documents) == 1 and documents[0]["source_url"] == report.url:
        return "redan indexerad"
    return None


def replace_company_report(
    company_id: str, company: Omxs30Company, report: ReportPdf, documents: list[dict]
) -> None:
    """Indexerar rapporten och tar sedan bort bolagets tidigare dokument."""
    chunks = chunk_pages(extract_pdf_text(report.pdf_path))
    if not chunks:
        raise ValueError(f"Ingen text kunde läsas ur {report.url}")
    embeddings = embed_texts([chunk["chunk_text"] for chunk in chunks])

    # Rester av samma rapport från en avbruten körning krockar med det unika
    # indexet på source_url och måste bort före den nya raden.
    previous = [d for d in documents if d["source_url"] != report.url]
    for document in documents:
        if document["source_url"] == report.url:
            repository.delete_document(document["id"])

    document_id = repository.create_document(
        company_id,
        document_type(report),
        document_title(company, report),
        released_at=report.released_on.isoformat(),
        source_url=report.url,
    )
    try:
        repository.insert_chunks(company_id, document_id, chunks, embeddings)
    except BaseException:  # även Ctrl+C och avbrutet jobb: lämna inget halvfärdigt
        repository.delete_document(document_id)
        raise

    for document in previous:
        repository.delete_document(document["id"])


def sync_company(client: httpx.Client, company: Omxs30Company, dry_run: bool) -> str:
    """Synkar ett bolag och returnerar en rad som beskriver vad som hände."""
    with tempfile.TemporaryDirectory(prefix="thesis-sync-") as work_dir:
        report = find_latest_report(
            client, company.nasdaq_company, company.prefer_english, Path(work_dir)
        )
        if report is None:
            return "ingen rapport publicerad hos Nasdaq"

        row = repository.get_company_by_ticker(company.ticker)
        documents = repository.list_documents(row["id"]) if row else []
        description = (
            f"{document_title(company, report)} "
            f"({report.released_on}, {report.language}, {report.page_count} s.)"
        )
        skip_reason = reason_to_skip(report, documents)
        if skip_reason:
            return f"hoppar över {description}: {skip_reason}"
        if dry_run:
            return f"skulle indexera {description} {report.url}"
        if row is None:
            raise LookupError(f"{company.ticker} saknas i companies")

        replace_company_report(row["id"], company, report, documents)
        return f"indexerade {description}"


def sync_companies(companies: list[Omxs30Company], dry_run: bool) -> list[str]:
    """Synkar bolagen ett i taget och returnerar tickers som misslyckades.

    Ett fel för ett bolag stoppar inte de övriga.
    """
    failed: list[str] = []
    with create_http_client() as client:
        for company in companies:
            try:
                print(f"✅ {company.ticker}: {sync_company(client, company, dry_run)}")
            except Exception as exc:
                print(f"❌ {company.ticker}: {type(exc).__name__}: {exc}")
                failed.append(company.ticker)
    return failed


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Synka OMXS30-bolagens senaste rapporter från Nasdaq Nordic."
    )
    parser.add_argument(
        "--ticker",
        action="append",
        type=str.upper,
        choices=[company.ticker for company in OMXS30],
        metavar="TICKER",
        help="Synka bara detta bolag, t.ex. VOLV-B. Kan anges flera gånger.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Visa vad som skulle göras utan att skriva till databasen",
    )
    parser.add_argument(
        "--seed-only",
        action="store_true",
        help="Lägg bara till bolagen i databasen, hämta inga rapporter",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    companies = [c for c in OMXS30 if not args.ticker or c.ticker in args.ticker]

    if args.dry_run:
        print(f"🔍 Torrkörning för {len(companies)} bolag: inget skrivs till databasen")
    else:
        seed_companies(companies)
    if args.seed_only:
        return 0

    failed = sync_companies(companies, args.dry_run)
    if failed:
        print(f"Misslyckades: {', '.join(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
