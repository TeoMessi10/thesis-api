-- Frågeloggen: ticker, antal källor och fel (ärende #12).
-- Kör i Supabase SQL Editor. Bara tillägg: inga befintliga rader ändras, och
-- filen kan köras flera gånger.
--
-- ticker sparas som text eftersom company_id är null när bolaget inte finns.

alter table public.query_logs
  add column if not exists ticker text,
  add column if not exists source_count int,
  add column if not exists error text;
