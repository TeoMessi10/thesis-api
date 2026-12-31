"""Eval-frågor som tester.

Kör hela RAG-pipelinen mot databasen och verifierar grundkvalitet:
- varje faktasvar innehåller minst en sidhänvisning (källhänvisning)
- en trick-fråga (data saknas) besvaras inte med påhittade siffror

Kräver giltiga API-nycklar i .env och att bolaget redan är indexerat.
Kör: pytest tests/test_qa.py -v -s
"""
import re
import sys
from pathlib import Path

import pytest

# Gör att `app`-paketet hittas när testerna körs från projektroten.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import repository
from app.rag.qa import answer_question
from app.rag.retrieval import find_relevant_chunks

TICKER = "VOLV-B"


@pytest.fixture(scope="module")
def company_id() -> str:
    """Hämtar bolagets id en gång för alla tester i modulen."""
    return repository.get_company_id(TICKER)


def _ask(question: str, company_id: str) -> str:
    chunks = find_relevant_chunks(question, company_id)
    return answer_question(question, chunks).text


@pytest.mark.parametrize(
    "question",
    [
        "Vad var nettoomsättningen per segment (Trucks, Construction Equipment, Buses) under kvartalet?",
        "Jämför rörelsemarginalen i Q3 mot samma kvartal förra året.",
        "Vilka är de tre största orosmolnen som VD:n tar upp i sin VD-kommentar?",
    ],
)
def test_answer_cites_a_source(question: str, company_id: str) -> None:
    """Varje faktasvar ska innehålla minst en sidhänvisning, t.ex. [s. 12]."""
    answer = _ask(question, company_id)
    assert re.search(r"\[s\.\s*\d+\]", answer), f"Saknar sidcitat:\n{answer}"


def test_does_not_hallucinate_missing_data(company_id: str) -> None:
    """Trick-fråga: 2010 finns inte i rapporten → modellen ska neka, inte hitta på."""
    answer = _ask("Vad var Volvos resultat under 2010?", company_id)
    assert "framgår inte" in answer.lower(), f"Borde nekat svar:\n{answer}"
