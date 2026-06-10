"""Indexerar en PDF-rapport till databasen: PDF → chunks → embeddings → Supabase.

Exempel:
    python scripts/index_document.py volvo_q3.pdf \\
        --ticker VOLV-B --doc-type "Q1-rapport" \\
        --title "Volvo Q1 2026" --released-at 2026-04-24 --replace

Använd --replace för att först ta bort bolagets tidigare dokument (undviker
dubbletter vid omindexering). Utan --replace läggs ett nytt dokument till.
"""
import argparse
import sys
from pathlib import Path

# Gör att `app`-paketet hittas när skriptet körs direkt från projektroten.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import repository
from app.rag.chunking import chunk_pages, extract_pdf_text
from app.rag.embeddings import embed_texts


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Indexera en PDF-rapport till Supabase."
    )
    parser.add_argument("pdf_path", type=Path, help="Sökväg till PDF-filen")
    parser.add_argument("--ticker", default="VOLV-B")
    parser.add_argument("--doc-type", default="quarterly_report")
    parser.add_argument("--title", default="Volvo Q1 2026")
    parser.add_argument("--released-at", default=None, help="ISO-datum, t.ex. 2026-04-24")
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Ta bort bolagets tidigare dokument innan indexering",
    )
    args = parser.parse_args()

    if not args.pdf_path.exists():
        raise FileNotFoundError(f"Hittade inte {args.pdf_path}")

    company_id = repository.get_company_id(args.ticker)
    print(f"🏢 Bolag: {args.ticker} (id: {company_id})")

    if args.replace:
        repository.delete_documents_for_company(company_id)
        print("🧹 Rensade tidigare dokument för bolaget")

    document_id = repository.create_document(
        company_id, args.doc_type, args.title, args.released_at
    )
    print(f"📑 Dokument skapat (id: {document_id})")

    pages = extract_pdf_text(args.pdf_path)
    chunks = chunk_pages(pages)

    print(f"🧠 Embeddar {len(chunks)} chunks...")
    embeddings = embed_texts([c["chunk_text"] for c in chunks])

    repository.insert_chunks(company_id, document_id, chunks, embeddings)
    print(f"✅ Klart! {len(chunks)} chunks indexerade i Supabase.")


if __name__ == "__main__":
    main()
