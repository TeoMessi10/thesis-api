"""Seedar ett bolag i databasen (generellt, inte bara Volvo).

Exempel:
    python scripts/seed_company.py --ticker VOLV-B --name "Volvo AB" --sector Industri
"""
import argparse
import sys
from pathlib import Path

# Gör att `app`-paketet hittas när skriptet körs direkt från projektroten.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import repository


def main() -> None:
    parser = argparse.ArgumentParser(description="Seeda ett bolag i Supabase.")
    parser.add_argument("--ticker", default="VOLV-B")
    parser.add_argument("--name", default="Volvo AB")
    parser.add_argument("--sector", default="Industri")
    args = parser.parse_args()

    company = repository.upsert_company(args.ticker, args.name, args.sector)
    print(f"✅ {args.name} finns nu i databasen med id: {company['id']}")


if __name__ == "__main__":
    main()
