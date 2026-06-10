"""
Q&A mot Supabase: fråga → översätt → embedda → sök i databas → svara med källor.
Kör: python qa_from_db.py
"""
import os
from dotenv import load_dotenv
from openai import OpenAI
from anthropic import Anthropic
from supabase import create_client

load_dotenv()
openai_client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
anthropic_client = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
supabase = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])

TICKER = "VOLV-B"
TOP_K = 10
EMBED_MODEL = "text-embedding-3-small"
CLAUDE_MODEL = "claude-sonnet-4-5"

SYSTEM_PROMPT = """Du är en finansiell research-assistent som svarar på svenska.

REGLER:
1. Svara ENBART baserat på källorna nedan. Hittar du inte svaret där, säg "Det framgår inte av källorna."
2. Citera alltid sidnummer i [hakparenteser] efter varje påstående, t.ex. [s. 12].
3. Var koncis och saklig. Inga floskler.
4. Använd siffror exakt som de står i källorna. Hitta INTE på."""


def translate_query_to_english(query: str) -> str:
    response = anthropic_client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=200,
        system="Translate the user's financial question to English. Output ONLY the translation, nothing else.",
        messages=[{"role": "user", "content": query}],
    )
    return response.content[0].text.strip()


def get_company_id(ticker: str) -> str:
    result = supabase.table("companies").select("id").eq("ticker", ticker).single().execute()
    return result.data["id"]


def find_relevant_chunks(query: str, company_id: str, top_k: int = TOP_K) -> list[dict]:
    """Söker i databasen via match_chunks-funktionen."""
    search_query = translate_query_to_english(query)
    query_embedding = openai_client.embeddings.create(
        model=EMBED_MODEL, input=search_query
    ).data[0].embedding

    result = supabase.rpc("match_chunks", {
        "query_embedding": query_embedding,
        "filter_company_id": company_id,
        "match_count": top_k,
    }).execute()
    return result.data


def answer_question(question: str, chunks: list[dict]) -> str:
    sources_text = "\n\n".join([
        f"[KÄLLA s. {c['page_number']}]\n{c['chunk_text']}" for c in chunks
    ])
    user_message = f"KÄLLOR:\n{sources_text}\n\nFRÅGA: {question}\n\nSvara på svenska med sidcitat."
    response = anthropic_client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=1024,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_message}],
    )
    return response.content[0].text


def ask(question: str, company_id: str):
    print("\n" + "=" * 70)
    print(f"❓ FRÅGA: {question}")
    print("=" * 70)
    chunks = find_relevant_chunks(question, company_id)
    answer = answer_question(question, chunks)
    print(f"\n💡 SVAR:\n{answer}\n")
    print("📎 ANVÄNDA KÄLLOR:")
    for c in chunks:
        preview = c["chunk_text"][:90].replace("\n", " ")
        print(f"  - s. {c['page_number']} (sim {c['similarity']:.3f}): {preview}...")


def main():
    company_id = get_company_id(TICKER)
    questions = [
        "Vad var nettoomsättningen per segment (Trucks, Construction Equipment, Buses) under kvartalet?",
        "Jämför rörelsemarginalen i Q3 mot samma kvartal förra året.",
        "Vad var Volvos resultat under 2010?",
        "Vilka är de tre största orosmolnen som VD:n tar upp i sin VD-kommentar?",
    ]
    for q in questions:
        ask(q, company_id)
    print("\n" + "=" * 70)
    print("✅ Klart! Nu körs RAG helt mot databasen.")


if __name__ == "__main__":
    main()