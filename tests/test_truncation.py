"""Offline-tester för app/rag/truncation.py."""
import pytest

from app.rag.truncation import trim_to_last_sentence


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Mitt i ett ord (felet från ärende #12)
        (
            "Omsättningen ökade med 8 % [s. 2]. Det faktiska utfallet k",
            "Omsättningen ökade med 8 % [s. 2].",
        ),
        # Källhänvisning efter punkten följer med
        ("Vinsten ökade. [s. 2] [s. 3] Kassaflödet va", "Vinsten ökade. [s. 2] [s. 3]"),
        # Avklippt källhänvisning: påståendet tas bort
        ("Vinsten ökade [s. 2]. Skulden föll. [s. 1", "Vinsten ökade [s. 2]."),
        ("Vinsten ökade [s. 2]. Skulden föll [s. 1", "Vinsten ökade [s. 2]."),
        # Punkten sist kan sakna sin källhänvisning eller vara ett avklippt tal
        ("Vinsten ökade [s. 2]. Skulden föll.", "Vinsten ökade [s. 2]."),
        ("Vinsten ökade [s. 2]. Skulden är 119.", "Vinsten ökade [s. 2]."),
        ("Vinsten ökade [s. 2]. Skulden föll [s. 3].", "Vinsten ökade [s. 2]. Skulden föll [s. 3]."),
        # Punkter som inte avslutar en mening
        ("Vinsten ökade [s. 2]. Tillväxt i bl.a. Kina och", "Vinsten ökade [s. 2]."),
        ("Vinsten ökade [s. 2]. Skulden var 119.525 och", "Vinsten ökade [s. 2]."),
        ("Vinsten ökade [s. 2]. Den var SEK 5 b. Trots det", "Vinsten ökade [s. 2]."),
        ("1. Trucks ökade [s. 2].\n2. Buses min", "1. Trucks ökade [s. 2]."),
        ("**1.** Trucks ökade [s. 2].\n**2. Buses** min", "**1.** Trucks ökade [s. 2]."),
        # Listor och tabeller utan punkt. En ensam rubrik lämnas inte kvar.
        ("- Trucks: 80 [s. 2]\n- Buses: 5 [s. 3]\n- Penta: 1", "- Trucks: 80 [s. 2]\n- Buses: 5 [s. 3]"),
        ("| Trucks | 80 [s. 2] |\n| Buses | 5", "| Trucks | 80 [s. 2] |"),
        ("Vinsten ökade [s. 2].\n\n## Risker\n\nValutan k", "Vinsten ökade [s. 2]."),
        ("**Vinsten ökade.** Skulden f", "**Vinsten ökade.**"),
        # Ingen hel mening
        ("Det faktiska utfallet k", ""),
        ("", ""),
    ],
)
def test_keeps_only_whole_sentences(text: str, expected: str) -> None:
    assert trim_to_last_sentence(text) == expected
