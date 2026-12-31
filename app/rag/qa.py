"""Q&A med Claude under strikt källhänvisning.

Kärnprincip: aldrig hallucinera. Varje påstående ska kunna spåras till en
källa (sidnummer i rapporten).
"""
from typing import NamedTuple

from app.clients import anthropic_client, claude_text
from app.config import settings
from app.rag.truncation import TOO_LONG_ANSWER, trim_to_last_sentence

# Tak för svarets längd. Normala svar är betydligt kortare.
MAX_ANSWER_TOKENS = 4096

SYSTEM_PROMPT = """Du är en finansiell research-assistent som svarar på svenska.

REGLER:
1. Svara ENBART baserat på källorna nedan. Hittar du inte svaret där, säg "Det framgår inte av källorna."
2. Citera alltid sidnummer i [hakparenteser] efter varje påstående, t.ex. [s. 12].
3. Var koncis och saklig. Inga floskler.
4. Om frågan kräver beräkning, visa hur du räknat.
5. Använd siffror exakt som de står i källorna. Hitta INTE på."""


class Answer(NamedTuple):
    text: str
    truncated: bool


def answer_question(question: str, chunks: list[dict]) -> Answer:
    """Skickar fråga + källor till Claude och returnerar svaret.

    Slår svaret i taket kortas det till sista hela meningen.
    """
    sources_text = "\n\n".join(
        f"[KÄLLA s. {c['page_number']}]\n{c['chunk_text']}" for c in chunks
    )
    user_message = (
        f"KÄLLOR:\n{sources_text}\n\n"
        f"FRÅGA: {question}\n\n"
        "Svara på svenska med sidcitat."
    )
    response = anthropic_client.messages.create(
        model=settings.claude_model,
        max_tokens=MAX_ANSWER_TOKENS,
        # Utan detta spenderar modellen token-budgeten på thinking-block och
        # svaret blir tomt. Källbundet QA behöver inget resonemangssteg.
        thinking={"type": "between_tools"},
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_message}],
    )
    text = claude_text(response)
    if response.stop_reason != "max_tokens":
        return Answer(text, truncated=False)
    return Answer(trim_to_last_sentence(text) or TOO_LONG_ANSWER, truncated=True)
