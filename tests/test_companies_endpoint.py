"""Offline-tester för GET /api/v1/companies."""
import pytest
from fastapi.testclient import TestClient

from main import app
from tests.fake_supabase import FakeSupabase

client = TestClient(app)


def _add_company(db: FakeSupabase, ticker: str, name: str) -> str:
    return db.add("companies", ticker=ticker, name=name, sector="Industri")["id"]


def _add_document(
    db: FakeSupabase, company_id: str, title: str | None, released_at: str | None
) -> None:
    db.add(
        "documents",
        company_id=company_id,
        doc_type="Q3-rapport",
        title=title,
        released_at=released_at,
    )


def test_lists_companies_with_and_without_reports(db: FakeSupabase) -> None:
    volvo = _add_company(db, "VOLV-B", "Volvo AB")
    vertevo = _add_company(db, "SKFVER-B", "SKF Vertevo AB")
    _add_document(db, volvo, "Volvo Q3 2026", "2026-10-23")

    response = client.get("/api/v1/companies")

    assert response.status_code == 200
    assert response.json() == [
        {
            "id": vertevo,
            "ticker": "SKFVER-B",
            "name": "SKF Vertevo AB",
            "sector": "Industri",
            "has_reports": False,
            "latest_period": None,
            "latest_released_at": None,
        },
        {
            "id": volvo,
            "ticker": "VOLV-B",
            "name": "Volvo AB",
            "sector": "Industri",
            "has_reports": True,
            "latest_period": "Q3 2026",
            "latest_released_at": "2026-10-23",
        },
    ]


def test_uses_the_most_recently_released_report(db: FakeSupabase) -> None:
    volvo = _add_company(db, "VOLV-B", "Volvo AB")
    _add_document(db, volvo, "Volvo Q3 2026", "2026-10-23")
    _add_document(db, volvo, "Volvo Q1 2026", "2026-04-24")
    _add_document(db, volvo, "Volvo utan datum", None)

    [company] = client.get("/api/v1/companies").json()

    assert company["latest_period"] == "Q3 2026"
    assert company["latest_released_at"] == "2026-10-23"


@pytest.mark.parametrize(
    ("title", "period"),
    [
        ("Addtech Helår 2025/2026", "Helår 2025/2026"),
        ("Investor: Bokslutskommuniké", None),
        (None, None),
    ],
)
def test_latest_period_is_read_from_the_title(
    db: FakeSupabase, title: str | None, period: str | None
) -> None:
    _add_document(db, _add_company(db, "X", "X AB"), title, "2026-07-02")

    [company] = client.get("/api/v1/companies").json()

    assert company["has_reports"] is True
    assert company["latest_period"] == period


def test_returns_an_empty_list_without_companies(db: FakeSupabase) -> None:
    assert client.get("/api/v1/companies").json() == []


def test_single_company_endpoint_is_unchanged(db: FakeSupabase) -> None:
    _add_company(db, "VOLV-B", "Volvo AB")

    found = client.get("/api/v1/companies/VOLV-B")

    assert found.status_code == 200
    assert found.json() == db.tables["companies"][0]
    assert client.get("/api/v1/companies/SAKNAS").status_code == 404
