import os
from dotenv import load_dotenv
from supabase import create_client

load_dotenv()
supabase = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])

# Lägg in Volvo (eller hämta om det redan finns)
result = supabase.table("companies").upsert(
    {"ticker": "VOLV-B", "name": "Volvo AB", "sector": "Industri"},
    on_conflict="ticker",
).execute()

company = result.data[0]
print(f"✅ Volvo finns nu i databasen med id: {company['id']}")