"""Offline-tester för GET /api/v1/companies/{ticker}/metrics.

Claude, embeddings och databasen är utbytta. Testerna visar alltså vad som
skickas till modellen och vad som händer med dess svar, inte hur bra den svarar.
"""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.db import repository
from app.rag import metrics
from main import app
from tests.fake_supabase import FakeSupabase

pytestmark = pytest.mark.usefixtures("no_network")

FIXTURES = Path(__file__).parent / "fixtures"
client = TestClient(app)


class FakeClaude:
    """Svarar med `reply` och sparar vad som skickades."""

    def __init__(self) -> None:
        self.reply = ""
        self.requests: list[dict] = []
        self.messages = SimpleNamespace(create=self._create)

    def answer(self, *rows: tuple[str, str, str | None, int], **extra: object) -> None:
        keys = ("label", "value", "unit", "page_number")
        self.reply = json.dumps({"metrics": [dict(zip(keys, row)) for row in rows], **extra})

    def _create(self, **request: object) -> SimpleNamespace:
        self.requests.append(request)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=self.reply)])


@pytest.fixture
def claude(monkeypatch: pytest.MonkeyPatch, db: FakeSupabase) -> FakeClaude:
    def match_chunks(embedding: list[float], company_id: str, top_k: int) -> list[dict]:
        return [c for c in db.tables["chunks"] if c["company_id"] == company_id]

    fake = FakeClaude()
    monkeypatch.setattr(metrics, "anthropic_client", fake)
    monkeypatch.setattr(metrics, "embed_query", lambda text: [0.0])
    monkeypatch.setattr(repository, "match_chunks", match_chunks)
    return fake


def _add_report(
    db: FakeSupabase, company_id: str, title: str, released_at: str, chunks: list[dict]
) -> str:
    document = db.add(
        "documents", company_id=company_id, title=title, released_at=released_at
    )
    for chunk in chunks:
        db.add("chunks", company_id=company_id, document_id=document["id"], **chunk)
    return document["id"]


def _add_company_with_q3(db: FakeSupabase, ticker: str, name: str) -> tuple[str, str]:
    company_id = db.add("companies", ticker=ticker, name=name)["id"]
    chunks = json.loads(
        (FIXTURES / f"{name.lower()}_q3_2026_chunks.json").read_text("utf-8")
    )
    return company_id, _add_report(db, company_id, f"{name} Q3 2026", "2026-10-23", chunks)


def _get(ticker: str = "VOLV-B") -> dict:
    response = client.get(f"/api/v1/companies/{ticker}/metrics")
    assert response.status_code == 200
    return response.json()


def _values(body: dict) -> list[str]:
    return [metric["value"] for metric in body["metrics"]]


def test_volvo_keeps_only_third_quarter_values(db: FakeSupabase, claude: FakeClaude) -> None:
    _add_company_with_q3(db, "VOLV-B", "Volvo")
    claude.answer(
        ("Nettoomsättning", "110.765", "Mkr", 25),  # Q1-kolumnen
        ("Nettoomsättning", "119.525", "Mkr", 25),
        ("Rörelsemarginal", "9,6", "%", 25),  # Q1-kolumnen
        ("Rörelsemarginal", "12,0", "%", 25),
        ("Nettoomsättning", "356.563", "Mkr", 25),  # nio månader
        ("Justerad rörelsemarginal", "12,3", "%", 2),
        ("Resultat per aktie", "6,01", "kronor", 2),  # påhittat
        quarter="Q1 2026",
    )

    body = _get()

    assert body["quarter"] == "Q3 2026"
    assert _values(body) == ["119.525", "12,0", "12,3"]
    assert body["metrics"][0] == {
        "label": "Nettoomsättning",
        "value": "119.525",
        "unit": "Mkr",
        "page_number": 25,
    }


def test_ericsson_keeps_only_third_quarter_values(
    db: FakeSupabase, claude: FakeClaude
) -> None:
    _add_company_with_q3(db, "ERIC-B", "Ericsson")
    claude.answer(
        ("Nettoomsättning", "49,3", "SEK miljarder", 1),  # ur Q1-rapporten
        ("Nettoomsättning", "59,5", "SEK miljarder", 1),
        ("EBIT", "1 443", "SEK miljoner", 20),  # Q1-kolumnen
        ("EBIT", "8,9", "SEK miljarder", 1),
        quarter="Q1 2026",
    )

    body = _get("ERIC-B")

    assert body["quarter"] == "Q3 2026"
    assert _values(body) == ["59,5", "8,9"]


def test_prompt_states_document_period_and_release_date(
    db: FakeSupabase, claude: FakeClaude
) -> None:
    _add_company_with_q3(db, "VOLV-B", "Volvo")
    claude.answer(("Nettoomsättning", "119.525", "Mkr", 25))

    _get()

    [request] = claude.requests
    message = request["messages"][0]["content"]
    assert message.startswith(
        "DOKUMENT: Volvo Q3 2026\nPERIOD: Q3 2026\nPUBLICERAD: 2026-10-23\n\nKÄLLOR:\n[KÄLLA s. 2]"
    )
    assert "jämförelseperioden" in request["system"]
    assert "ackumulerade" in request["system"]


def test_period_is_null_when_the_title_has_none(db: FakeSupabase, claude: FakeClaude) -> None:
    company_id = db.add("companies", ticker="INVE-B", name="Investor")["id"]
    chunk = {"page_number": 1, "chunk_text": "Substansvärde 1 021 Mdr kr"}
    _add_report(db, company_id, "Investor: Rapport", "2026-10-15", [chunk])
    claude.answer(("Substansvärde", "1 021", "Mdr kr", 1), quarter="Q1 2026")

    body = _get("INVE-B")

    assert body["quarter"] is None
    assert _values(body) == ["1 021"]


def test_second_request_uses_the_saved_result(db: FakeSupabase, claude: FakeClaude) -> None:
    _, document_id = _add_company_with_q3(db, "VOLV-B", "Volvo")
    claude.answer(("Nettoomsättning", "119.525", "Mkr", 25))

    first, second = _get(), _get()

    assert first == second
    assert len(claude.requests) == 1
    [saved] = db.tables["company_summaries"]
    assert saved["document_id"] == document_id


def test_new_report_replaces_the_saved_result(db: FakeSupabase, claude: FakeClaude) -> None:
    """Felet i drift: Q1-siffrorna låg kvar efter att Q3-rapporten lästs in."""
    company_id = db.add("companies", ticker="ERIC-B", name="Ericsson")["id"]
    q1_chunk = {"page_number": 1, "chunk_text": "Kv 1 Kv 1 2026 2025 Nettoomsättning 49,3 55,0"}
    q1_id = _add_report(db, company_id, "Ericsson Q1 2026", "2026-04-17", [q1_chunk])
    claude.answer(("Nettoomsättning", "49,3", "SEK miljarder", 1))
    assert _get("ERIC-B")["quarter"] == "Q1 2026"

    q3_chunk = {"page_number": 1, "chunk_text": "Kv 3 Kv 3 2026 2025 Nettoomsättning 59,5 56,2"}
    _add_report(db, company_id, "Ericsson Q3 2026", "2026-10-15", [q3_chunk])
    repository.delete_document(q1_id)
    claude.answer(("Nettoomsättning", "59,5", "SEK miljarder", 1))

    body = _get("ERIC-B")

    assert body["quarter"] == "Q3 2026"
    assert _values(body) == ["59,5"]
    assert len(db.tables["company_summaries"]) == 1


def test_ignores_chunks_from_a_report_that_is_being_replaced(
    db: FakeSupabase, claude: FakeClaude
) -> None:
    company_id, _ = _add_company_with_q3(db, "VOLV-B", "Volvo")
    old_chunk = {"page_number": 2, "chunk_text": "Nettoomsättning 110.765 121.792"}
    _add_report(db, company_id, "Volvo Q1 2026", "2026-04-24", [old_chunk])
    claude.answer(("Nettoomsättning", "110.765", "Mkr", 2))

    body = _get()

    assert body == {"quarter": "Q3 2026", "metrics": []}
    assert "121.792" not in claude.requests[0]["messages"][0]["content"]


def test_empty_result_is_not_saved(db: FakeSupabase, claude: FakeClaude) -> None:
    _add_company_with_q3(db, "VOLV-B", "Volvo")
    claude.answer(("Nettoomsättning", "110.765", "Mkr", 25))
    assert _get()["metrics"] == []

    claude.answer(("Nettoomsättning", "119.525", "Mkr", 25))
    assert _values(_get()) == ["119.525"]


def test_saved_results_from_older_versions_and_other_rows_are_ignored(
    db: FakeSupabase, claude: FakeClaude, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, document_id = _add_company_with_q3(db, "VOLV-B", "Volvo")
    db.add("company_summaries", document_id=document_id, summary="En vanlig sammanfattning")
    claude.answer(("Nettoomsättning", "119.525", "Mkr", 25))
    _get()

    monkeypatch.setattr(metrics, "CACHE_VERSION", metrics.CACHE_VERSION + 1)
    _get()

    assert len(claude.requests) == 2


@pytest.mark.parametrize("action", ["select", "insert"])
def test_cache_failure_does_not_break_the_endpoint(
    db: FakeSupabase, claude: FakeClaude, action: str
) -> None:
    _add_company_with_q3(db, "VOLV-B", "Volvo")
    claude.answer(("Nettoomsättning", "119.525", "Mkr", 25))
    db.fail_on = {("company_summaries", action)}

    assert _values(_get()) == ["119.525"]


def test_company_without_report_gives_404(db: FakeSupabase, claude: FakeClaude) -> None:
    db.add("companies", ticker="VOLV-B", name="Volvo")

    assert client.get("/api/v1/companies/VOLV-B/metrics").status_code == 404
    assert claude.requests == []


@pytest.mark.parametrize("reply", ["Jag hittar inga siffror.", "{trasig}", '{"metrics": [{}]}'])
def test_unreadable_answer_gives_502_and_is_not_saved(
    db: FakeSupabase, claude: FakeClaude, reply: str
) -> None:
    _add_company_with_q3(db, "VOLV-B", "Volvo")
    claude.reply = reply

    assert client.get("/api/v1/companies/VOLV-B/metrics").status_code == 502
    assert db.tables["company_summaries"] == []
