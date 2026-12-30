-- Rapportsynk + kurstabell (ärende #9).
-- Kör i Supabase SQL Editor. Bara tillägg: inga befintliga rader ändras, och
-- filen kan köras flera gånger.

begin;

-- Samma rapport kan bara indexeras en gång per bolag. Rader utan source_url
-- (indexerade för hand före synken) omfattas inte.
create unique index if not exists documents_company_source_url_idx
  on documents(company_id, source_url)
  where source_url is not null;

create table if not exists stock_quotes (
  ticker text primary key,
  price double precision,
  change_1d double precision,
  pct_1d double precision,
  pct_1m double precision,
  pct_1y double precision,
  prev_close double precision,
  close_1m double precision,
  close_1y double precision,
  currency text not null default 'SEK',
  market_time timestamptz,
  fetched_at timestamptz not null default now(),
  source text not null
);

-- RLS utan policies: anon och authenticated kommer inte åt några rader.
-- service_role kringgår RLS men behöver tabellrättigheter, som Supabase inte
-- längre garanterar automatiskt för nya tabeller.
alter table stock_quotes enable row level security;
grant select, insert, update, delete on table stock_quotes to service_role;

commit;
