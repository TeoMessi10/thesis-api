import os
from dotenv import load_dotenv
from supabase import create_client

load_dotenv()

supabase = create_client(
    os.environ["SUPABASE_URL"],
    os.environ["SUPABASE_KEY"],
)

# Testa: hämta alla bolag (tom lista är OK — det bevisar bara att anslutningen funkar)
result = supabase.table("companies").select("*").execute()
print("✅ Ansluten till Supabase!")
print(f"Antal bolag i databasen: {len(result.data)}")