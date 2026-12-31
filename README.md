# thesis-api

Python/FastAPI-backend för **Thesis** — en AI-driven research-plattform för
nordiska privatinvesterare. RAG mot kvartalsrapporter med **obligatorisk
källhänvisning**: varje påstående kan spåras till ett sidnummer i rapporten.

Stack: Python · OpenAI (embeddings) · Anthropic Claude (Q&A) · Supabase
(Postgres + pgvector) · pdfplumber. Ingen LangChain — vi skriver vår egen
tunna RAG direkt mot SDK:erna.

## Projektstruktur

```
thesis-api/
├── main.py                 # FastAPI-appen: endpoints + CORS, delegerar till app/
├── app/                    # All applikationskod
│   ├── config.py           # Inställningar + miljövariabler på ett ställe
│   ├── clients.py          # OpenAI/Anthropic/Supabase-klienter (skapas en gång)
│   ├── auth.py             # Verifiering av Supabase-JWT (inloggade användare)
│   ├── rate_limit.py       # Gräns för antal anrop per IP och användare
│   ├── schemas.py          # Pydantic-modeller = API-kontraktet mot frontend
│   ├── rag/                # RAG-logiken (hjärtat)
│   │   ├── chunking.py     # extract_pdf_text, chunk_pages, clean_text
│   │   ├── embeddings.py   # embed_texts, embed_query
│   │   ├── retrieval.py    # translate_query, find_relevant_chunks
│   │   ├── truncation.py   # Kortar avklippta svar till sista hela meningen
│   │   ├── qa.py           # answer_question, SYSTEM_PROMPT
│   │   └── metrics.py      # extract_metrics: nyckeltal med sidhänvisning
│   └── db/
│       ├── query_logs.py   # log_query: loggar varje fråga i bakgrunden
│       └── repository.py   # get_company_id, insert_chunks, match_chunks, ...
├── db/                     # SQL för Supabase (kör i SQL Editor)
│   ├── schema.sql          # Tabeller + index, för en ny databas
│   ├── functions.sql       # match_chunks (vektorsökning)
│   └── migrations/         # Ändringar att köra på en befintlig databas
├── scripts/                # Körbara skript (inte del av API:t)
│   ├── seed_company.py     # Lägg in/uppdatera ett bolag
│   ├── index_document.py   # Indexera en PDF-rapport
│   ├── omxs30.py           # OMXS30-katalogen (31 värdepapper)
│   ├── nasdaq_news.py      # Hittar senaste rapporten hos Nasdaq Nordic
│   ├── report_period.py    # Läser ut perioden, t.ex. "Q3 2026"
│   └── sync_reports.py     # Synkar alla bolags senaste rapport
├── tests/                  # Offline-tester, utom test_qa.py (eval mot riktiga API:er)
├── requirements.txt        # Produktionsberoenden
├── requirements-dev.txt    # + testverktyg (pytest)
├── railway.json            # Deploy-konfiguration för Railway
└── .env.example            # Miljövariabler som behövs (utan värden)
```

## API

| Metod | Endpoint | Beskrivning |
|---|---|---|
| GET | `/api/v1/companies` | Alla bolag och deras senaste rapport |
| GET | `/api/v1/companies/{ticker}` | Bolagsinfo |
| POST | `/api/v1/companies/{ticker}/ask` | Fritextfråga, svar med sidhänvisningar |
| GET | `/api/v1/companies/{ticker}/metrics` | Nyckeltal ur senaste rapporten |
| GET | `/api/v1/me` | Inloggad användare (kräver Supabase-JWT) |

Interaktiv dokumentation finns på `/docs` när servern körs.

- **Frågans längd:** 3–1000 tecken efter trimning, annars `422`.
- **Rate limit:** 20 frågor och 60 nyckeltalsanrop per minut och IP, och lika
  många per inloggad användare. Därefter `429` med `Retry-After`. Räknarna ligger
  i minnet och gäller en instans.
- **`truncated: true`** i svaret betyder att det blev för långt och har kortats
  till sista hela meningen.
- **Loggning:** varje besvarad eller misslyckad fråga sparas i `query_logs`.
  Anrop som stoppas med `422` eller `429` loggas inte.

## Kom igång

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt   # inkluderar requirements.txt + pytest
cp .env.example .env                  # fyll i dina nycklar
uvicorn main:app --reload             # API:t på http://localhost:8000
```

Deploy sker till Railway vid push till `main`. Startkommandot står i
`railway.json`, och miljövariablerna i `.env.example` sätts under
Service → Variables. Frontend (`thesis-web`) på Vercel tillåts via
`CORS_ORIGINS`/`CORS_ORIGIN_REGEX`.

## Användning

```bash
# 1. Seeda ett bolag
python scripts/seed_company.py --ticker VOLV-B --name "Volvo AB" --sector Industri

# 2. Indexera en rapport (--replace rensar bolagets tidigare dokument)
python scripts/index_document.py volvo_q3.pdf \
    --ticker VOLV-B --doc-type "Q1-rapport" \
    --title "Volvo Q1 2026" --released-at 2026-04-24 --replace

# 3. Kör offline-testerna (inget nätverk, inga nycklar)
pytest --ignore=tests/test_qa.py

# 4. Kör eval-frågorna (kräver riktiga nycklar och kostar API-anrop)
pytest tests/test_qa.py -v -s
```

### Automatisk rapportsynk

`scripts/sync_reports.py` hämtar varje OMXS30-bolags senaste rapport från Nasdaq
Nordics öppna nyhets-API och indexerar den om den är ny.

```bash
python scripts/sync_reports.py --dry-run          # visa vad som skulle göras
python scripts/sync_reports.py --ticker VOLV-B    # bara ett bolag (kan upprepas)
python scripts/sync_reports.py --seed-only        # bara bolagen, inga rapporter
python scripts/sync_reports.py                    # alla bolag
```

Bara den senaste rapporten per bolag behålls. **Bolagets övriga dokument tas bort
när en ny rapport har sparats**, även sådana som indexerats för hand.

`.github/workflows/sync-reports.yml` kör synken varje dag kl. 05:00 UTC och kan
startas för hand under Actions. Den behöver de fem obligatoriska variablerna i
`.env.example` som repository secrets.

## RAG-pipeline

1. PDF → text per sida (pdfplumber)
2. Chunking: ~400 tokens, ~80 overlap, varje chunk får sidans rubrik som prefix
3. Embedding per chunk (OpenAI), sparas i `chunks` (`vector(1536)`, HNSW)
4. Vid fråga: översätt till engelska → embedda → top-K via pgvector
   (`match_chunks`) → Claude med strikt källhänvisningsprompt

## Regler

- Kör **aldrig** destruktiv SQL (DROP/DELETE/TRUNCATE) utan att fråga först.
- Behåll källhänvisning i all RAG-kod — aldrig genvägar som tappar spårbarhet.
- `.env` committas aldrig. Backend använder Supabase secret-nyckel; frontend
  pratar med databasen via REST, aldrig direkt mot Supabase.
