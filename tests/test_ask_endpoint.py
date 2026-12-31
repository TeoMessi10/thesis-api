"""Offline-tester för POST /ask och rate limit på /metrics.

Bara Claude, OpenAI och databasen är utbytta. Resten av kedjan körs på riktigt.
"""
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from threading import Event
from types import SimpleNamespace

import jwt
import pytest
from fastapi.testclient import TestClient
from postgrest.exceptions import APIError

from app import rate_limit
from app.config import settings
from app.db import query_logs, repository
from app.rag import metrics, qa, retrieval
from app.rag.truncation import TOO_LONG_ANSWER
from app.schemas import MetricsResponse
from main import app
from tests.fake_supabase import FakeSupabase

URL = "/api/v1/companies/VOLV-B/ask"
QUESTION = "Hur gick kvartalet?"
CHUNKS = [
    {"page_number": 2, "chunk_text": "Net sales increased by 8%", "similarity": 0.9},
    {"page_number": 7, "chunk_text": "Cash flow", "similarity": 0.5},
]

client = TestClient(app, raise_server_exceptions=False)


class FakeClaude:
    def __init__(self) -> None:
        self.reply = "Omsättningen ökade med 8 % [s. 2]."
        self.stop_reason = "end_turn"
        self.requests: list[dict] = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **request: object) -> SimpleNamespace:
        self.requests.append(request)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=self.reply)],
            stop_reason=self.stop_reason,
        )


class ImmediateExecutor:
    """Kör loggningen direkt, så att testet kan läsa resultatet."""

    def submit(self, function, *args: object) -> Future:
        future: Future = Future()
        future.set_result(function(*args))
        return future


@pytest.fixture(autouse=True)
def logs(monkeypatch: pytest.MonkeyPatch, db: FakeSupabase) -> list[dict]:
    db.tables["query_logs"] = []
    db.add("companies", ticker="VOLV-B", name="Volvo AB")
    monkeypatch.setattr(query_logs, "supabase", db)
    monkeypatch.setattr(query_logs, "_executor", ImmediateExecutor())
    monkeypatch.setattr(repository, "match_chunks", lambda *args: CHUNKS)
    return db.tables["query_logs"]


@pytest.fixture(autouse=True)
def claude(monkeypatch: pytest.MonkeyPatch) -> FakeClaude:
    fake = FakeClaude()
    monkeypatch.setattr(qa, "anthropic_client", fake)
    monkeypatch.setattr(retrieval, "anthropic_client", fake)
    monkeypatch.setattr(retrieval, "embed_query", lambda text: [0.0])
    return fake


def _ask(question: object = QUESTION, url: str = URL, **headers: str):
    return client.post(url, json={"question": question}, headers=headers)


# ---------- Validering ----------
@pytest.mark.parametrize("question", ["", "   \n\t ", " ab "])
def test_too_short_question_gives_422(question: str, claude: FakeClaude) -> None:
    response = _ask(question)

    assert response.status_code == 422
    assert response.json()["detail"][0]["msg"] == "Frågan måste ha minst 3 tecken."
    assert claude.requests == []


@pytest.mark.parametrize("length", [1001, 30_000])
def test_too_long_question_gives_422(length: int, claude: FakeClaude) -> None:
    response = _ask("a" * length)

    assert response.status_code == 422
    assert response.json()["detail"][0]["msg"] == "Frågan får ha högst 1000 tecken."
    assert len(response.content) < 500  # frågan ekas inte tillbaka
    assert claude.requests == []


@pytest.mark.parametrize("body", [r'{"question": "\ud800"}', '{"question": null}', "{}"])
def test_malformed_question_gives_422(body: str) -> None:
    response = client.post(URL, content=body, headers={"Content-Type": "application/json"})

    assert response.status_code == 422


@pytest.mark.parametrize("question", ["abc", "a" * 1000])
def test_length_is_checked_after_trimming(question: str, logs: list[dict]) -> None:
    assert _ask(f"  {question}\n").status_code == 200
    assert logs[0]["question"] == question


# ---------- Svaret ----------
def test_complete_answer_is_returned_unchanged() -> None:
    response = _ask()

    assert response.status_code == 200
    assert response.json() == {
        "answer": "Omsättningen ökade med 8 % [s. 2].",
        "sources": [
            {"page_number": 2, "similarity": 0.9},
            {"page_number": 7, "similarity": 0.5},
        ],
        "truncated": False,
    }


@pytest.mark.parametrize(
    ("reply", "answer"),
    [
        (
            "Omsättningen ökade med 8 % [s. 2]. Det faktiska utfallet k",
            "Omsättningen ökade med 8 % [s. 2].",
        ),
        ("Det faktiska utfallet k", TOO_LONG_ANSWER),
    ],
)
def test_cut_off_answer_is_trimmed(claude: FakeClaude, reply: str, answer: str) -> None:
    claude.reply, claude.stop_reason = reply, "max_tokens"

    body = _ask().json()

    assert body["answer"] == answer
    assert body["truncated"] is True


# ---------- Rate limit ----------
def test_ask_is_limited_per_ip(claude: FakeClaude, logs: list[dict]) -> None:
    for _ in range(settings.ask_limit_per_minute):
        assert _ask().status_code == 200
    calls = len(claude.requests)

    response = _ask()

    assert response.status_code == 429
    assert response.json()["detail"].startswith("För många anrop. Försök igen om ")
    assert 1 <= int(response.headers["retry-after"]) <= 60
    assert len(claude.requests) == calls
    assert len(logs) == settings.ask_limit_per_minute


def test_metrics_has_its_own_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(metrics, "extract_metrics", lambda company_id: MetricsResponse(metrics=[]))
    url = "/api/v1/companies/VOLV-B/metrics"
    for _ in range(settings.metrics_limit_per_minute):
        assert client.get(url).status_code == 200

    assert client.get(url).status_code == 429
    assert _ask().status_code == 200


def _bearer(user_id: str, secret: str = settings.supabase_jwt_secret) -> str:
    token = jwt.encode({"sub": user_id, "aud": "authenticated"}, secret, algorithm="HS256")
    return f"Bearer {token}"


@pytest.fixture
def behind_railway(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        rate_limit, "settings", replace(settings, behind_railway_proxy=True)
    )


def _ask_from_new_ips(count: int, token: str) -> list[int]:
    return [
        _ask(**{"X-Real-IP": f"203.0.113.{n}", "Authorization": token}).status_code
        for n in range(count)
    ]


def test_ask_is_limited_per_user_across_ips(behind_railway: None) -> None:
    limit = settings.ask_limit_per_minute

    assert _ask_from_new_ips(limit + 1, _bearer("anna")) == [200] * limit + [429]
    assert _ask(**{"X-Real-IP": "198.51.100.1", "Authorization": _bearer("bo")}).status_code == 200


def test_invalid_token_is_treated_as_anonymous(behind_railway: None) -> None:
    limit = settings.ask_limit_per_minute
    forged = _bearer("anna", secret="fel-hemlighet-som-ar-tillrackligt-lang")

    assert _ask_from_new_ips(limit + 1, forged) == [200] * (limit + 1)


# ---------- Loggning ----------
def test_answered_question_is_logged(db: FakeSupabase, logs: list[dict]) -> None:
    _ask()

    [row] = logs
    assert row["ticker"] == "VOLV-B"
    assert row["company_id"] == db.tables["companies"][0]["id"]
    assert row["question"] == QUESTION
    assert row["answer"] == "Omsättningen ökade med 8 % [s. 2]."
    assert row["source_count"] == 2
    assert row["sources"][0] == {"page_number": 2, "similarity": 0.9}
    assert row["latency_ms"] >= 0
    assert row["error"] is None


def test_unknown_company_is_logged(logs: list[dict]) -> None:
    assert _ask(url="/api/v1/companies/SAKNAS/ask").status_code == 404

    [row] = logs
    assert (row["ticker"], row["company_id"], row["source_count"]) == ("SAKNAS", None, 0)
    assert row["error"] == "404: Bolaget 'SAKNAS' hittades inte"


def test_unexpected_error_is_logged_without_its_message(
    monkeypatch: pytest.MonkeyPatch, logs: list[dict]
) -> None:
    def fail(*args: object) -> None:
        raise ConnectionError("Incorrect API key provided: sk-hemlig")

    monkeypatch.setattr(retrieval, "embed_query", fail)

    assert _ask().status_code == 500
    assert logs[0]["error"] == "ConnectionError"
    assert "sk-hemlig" not in str(logs)


def test_log_failure_does_not_affect_the_answer(db: FakeSupabase, logs: list[dict]) -> None:
    db.fail_on.add(("query_logs", "insert"))

    assert _ask().status_code == 200
    assert logs == []


def test_slow_log_does_not_delay_the_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    release, saved = Event(), Event()

    def slow_insert(row: dict) -> None:
        release.wait(5)
        saved.set()

    monkeypatch.setattr(query_logs, "_executor", ThreadPoolExecutor(1))
    monkeypatch.setattr(query_logs, "_insert", slow_insert)

    assert _ask().status_code == 200
    assert not saved.is_set()
    release.set()
    assert saved.wait(5)


def test_logs_what_fits_before_the_migration_has_run(
    monkeypatch: pytest.MonkeyPatch, db: FakeSupabase, logs: list[dict]
) -> None:
    class OldSchema:
        def table(self, name: str) -> "OldSchema":
            return self

        def insert(self, row: dict):
            if "error" in row:
                raise APIError({"code": "PGRST204", "message": "Could not find the column"})
            return db.table("query_logs").insert(row)

    monkeypatch.setattr(query_logs, "supabase", OldSchema())

    assert _ask().status_code == 200
    [row] = logs
    assert row["question"] == QUESTION
    assert len(row["sources"]) == 2
    assert "ticker" not in row
