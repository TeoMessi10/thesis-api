"""Offline-tester för synkens deduplicering och ordningen vid byte av rapport.

Det viktigaste: ett bolag som har en rapport får aldrig bli av med den på grund
av att något går fel.
"""
from datetime import date
from pathlib import Path

import pytest

from scripts import sync_reports
from scripts.nasdaq_news import ReportPdf
from scripts.omxs30 import OMXS30
from tests.fake_supabase import FakeSupabase

pytestmark = pytest.mark.usefixtures("no_network")

NEW_URL = "https://attachment.example/q3"
OLD_URL = "https://attachment.example/q2"
VOLVO = next(company for company in OMXS30 if company.ticker == "VOLV-B")


@pytest.fixture
def pipeline(monkeypatch: pytest.MonkeyPatch, db: FakeSupabase) -> dict[str, object]:
    """Ersätter Nasdaq, PDF-läsning och embeddings. Testet kan ändra värdena."""
    state: dict[str, object] = {
        "report": ReportPdf(
            url=NEW_URL,
            file_name="q3.pdf",
            language="sv",
            category_id=153,
            headline="Volvokoncernen - det tredje kvartalet 2026",
            released_on=date(2026, 10, 23),
            page_count=40,
            pdf_path=Path("q3.pdf"),
            period="Q3 2026",
        ),
        "pages": [(1, "Nettoomsättning 110 miljarder"), (2, "Rörelsemarginal 11 procent")],
        "embed_calls": 0,
    }

    def find(*args: object) -> ReportPdf | None:
        return state["report"]

    def extract(path: Path) -> list[tuple[int, str]]:
        if isinstance(state["pages"], Exception):
            raise state["pages"]
        return state["pages"]

    def embed(texts: list[str]) -> list[list[float]]:
        state["embed_calls"] += 1
        if "embed_error" in state:
            raise state["embed_error"]
        return [[0.0] for _ in texts]

    monkeypatch.setattr(sync_reports, "find_latest_report", find)
    monkeypatch.setattr(sync_reports, "extract_pdf_text", extract)
    monkeypatch.setattr(sync_reports, "embed_texts", embed)
    return state


def _add_volvo(db: FakeSupabase) -> str:
    return db.add("companies", ticker="VOLV-B", name="Volvo AB", sector="Industri")["id"]


def _add_report(db: FakeSupabase, company_id: str, url: str | None, released_at: str) -> str:
    document = db.add(
        "documents",
        company_id=company_id,
        title="Volvo",
        source_url=url,
        released_at=released_at,
    )
    db.add("chunks", company_id=company_id, document_id=document["id"], page_number=1)
    return document["id"]


def _sync(*args: str) -> int:
    return sync_reports.main(["--ticker", "VOLV-B", *args])


def _document_urls(db: FakeSupabase) -> list[str | None]:
    return [document["source_url"] for document in db.tables["documents"]]


def test_indexes_first_report_with_source_url_and_page_numbers(
    db: FakeSupabase, pipeline: dict
) -> None:
    assert _sync() == 0

    [document] = db.tables["documents"]
    assert document["source_url"] == NEW_URL
    assert document["title"] == "Volvo Q3 2026"
    assert document["doc_type"] == "Q3-rapport"
    assert document["released_at"] == "2026-10-23"
    assert [chunk["page_number"] for chunk in db.tables["chunks"]] == [1, 2]
    assert {chunk["document_id"] for chunk in db.tables["chunks"]} == {document["id"]}


def test_skips_report_that_is_already_indexed(db: FakeSupabase, pipeline: dict) -> None:
    document_id = _add_report(db, _add_volvo(db), NEW_URL, "2026-10-23")

    assert _sync() == 0

    assert pipeline["embed_calls"] == 0
    assert [document["id"] for document in db.tables["documents"]] == [document_id]


def test_second_run_changes_nothing(db: FakeSupabase, pipeline: dict) -> None:
    _sync()
    before = {name: list(rows) for name, rows in db.tables.items()}
    _sync()
    assert db.tables == before
    assert pipeline["embed_calls"] == 1


@pytest.mark.parametrize("old_url", [OLD_URL, None])
def test_replaces_older_report(db: FakeSupabase, pipeline: dict, old_url: str | None) -> None:
    old_id = _add_report(db, _add_volvo(db), old_url, "2026-07-17")

    assert _sync() == 0

    assert _document_urls(db) == [NEW_URL]
    assert old_id not in {chunk["document_id"] for chunk in db.tables["chunks"]}


def test_replacing_a_report_removes_its_cached_summaries(
    db: FakeSupabase, pipeline: dict
) -> None:
    old_id = _add_report(db, _add_volvo(db), OLD_URL, "2026-07-17")
    db.add("company_summaries", document_id=old_id, summary="{}")

    assert _sync() == 0

    assert db.tables["company_summaries"] == []


def test_does_not_replace_a_newer_report(db: FakeSupabase, pipeline: dict) -> None:
    _add_report(db, _add_volvo(db), None, "2026-11-30")

    assert _sync() == 0

    assert _document_urls(db) == [None]
    assert pipeline["embed_calls"] == 0


@pytest.mark.parametrize(
    "failure",
    [
        {"pages": ValueError("trasig PDF")},
        {"pages": []},  # inskannad PDF utan text
        {"embed_error": ConnectionError("OpenAI svarar inte")},
    ],
    ids=["extraction", "no-text", "embedding"],
)
def test_keeps_old_report_when_processing_fails(
    db: FakeSupabase, pipeline: dict, failure: dict
) -> None:
    old_id = _add_report(db, _add_volvo(db), OLD_URL, "2026-07-17")
    pipeline.update(failure)

    assert _sync() == 1

    assert _document_urls(db) == [OLD_URL]
    assert [chunk["document_id"] for chunk in db.tables["chunks"]] == [old_id]


@pytest.mark.parametrize("failing_table", ["documents", "chunks"])
def test_keeps_only_old_report_when_saving_fails(
    db: FakeSupabase, pipeline: dict, failing_table: str
) -> None:
    old_id = _add_report(db, _add_volvo(db), OLD_URL, "2026-07-17")
    db.fail_on = {(failing_table, "insert")}

    assert _sync() == 1

    # Det nya dokumentet får inte ligga kvar: då skulle nästa körning tro att
    # rapporten redan är indexerad.
    assert _document_urls(db) == [OLD_URL]
    assert [chunk["document_id"] for chunk in db.tables["chunks"]] == [old_id]

    db.fail_on = set()
    assert _sync() == 0
    assert _document_urls(db) == [NEW_URL]


def test_recovers_when_an_earlier_run_was_interrupted(db: FakeSupabase, pipeline: dict) -> None:
    company_id = _add_volvo(db)
    _add_report(db, company_id, OLD_URL, "2026-07-17")
    _add_report(db, company_id, NEW_URL, "2026-10-23")

    assert _sync() == 0

    assert _document_urls(db) == [NEW_URL]
    assert len(db.tables["chunks"]) == 2


def test_dry_run_writes_nothing(
    db: FakeSupabase, pipeline: dict, capsys: pytest.CaptureFixture
) -> None:
    assert _sync("--dry-run") == 0

    assert not any(db.tables.values())
    assert pipeline["embed_calls"] == 0
    assert NEW_URL in capsys.readouterr().out


def test_seed_only_adds_all_companies_once(db: FakeSupabase, pipeline: dict) -> None:
    db.add("companies", ticker="VOLV-B", name="Volvo AB", sector="Industri")

    for _ in range(2):
        assert sync_reports.main(["--seed-only"]) == 0

    tickers = [company["ticker"] for company in db.tables["companies"]]
    assert sorted(tickers) == sorted(company.ticker for company in OMXS30)
    assert db.tables["documents"] == []


def test_company_without_published_report_is_not_an_error(
    db: FakeSupabase, pipeline: dict
) -> None:
    pipeline["report"] = None
    assert _sync() == 0
    assert db.tables["documents"] == []


def test_one_failing_company_does_not_stop_the_others(
    db: FakeSupabase, pipeline: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    def find(client: object, nasdaq_company: str, *args: object) -> ReportPdf | None:
        if nasdaq_company == "ABB Ltd":
            raise ConnectionError("Nasdaq svarar inte")
        return pipeline["report"]

    monkeypatch.setattr(sync_reports, "find_latest_report", find)

    assert sync_reports.main(["--ticker", "abb", "--ticker", "VOLV-B"]) == 1
    assert _document_urls(db) == [NEW_URL]


def test_unknown_ticker_is_rejected(db: FakeSupabase) -> None:
    with pytest.raises(SystemExit):
        sync_reports.main(["--ticker", "LIFCO-B"])
