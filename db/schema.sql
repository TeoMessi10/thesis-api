-- Thesis databas-schema
-- Kör i Supabase SQL Editor för att återskapa strukturen

create extension if not exists vector;

create table companies (
  id uuid primary key default gen_random_uuid(),
  ticker text unique not null,
  name text not null,
  sector text,
  created_at timestamptz default now()
);

create table documents (
  id uuid primary key default gen_random_uuid(),
  company_id uuid references companies(id) on delete cascade,
  doc_type text not null,
  title text,
  source_url text,
  released_at date,
  created_at timestamptz default now()
);

create table chunks (
  id uuid primary key default gen_random_uuid(),
  document_id uuid references documents(id) on delete cascade,
  company_id uuid references companies(id) on delete cascade,
  chunk_text text not null,
  page_number int,
  embedding vector(1536),
  created_at timestamptz default now()
);

create table company_summaries (
  id uuid primary key default gen_random_uuid(),
  company_id uuid references companies(id) on delete cascade,
  document_id uuid references documents(id) on delete cascade,
  summary text,
  risks jsonb,
  opportunities jsonb,
  generated_at timestamptz default now()
);

create table query_logs (
  id uuid primary key default gen_random_uuid(),
  company_id uuid references companies(id) on delete set null,
  question text not null,
  answer text,
  sources jsonb,
  latency_ms int,
  ticker text, -- även när bolaget inte finns och company_id är null
  source_count int,
  error text,
  created_at timestamptz default now()
);

-- Kurser för marknadssidan. Bara servern läser och skriver (se RLS nedan).
create table stock_quotes (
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

-- Samma rapport kan bara indexeras en gång per bolag
create unique index if not exists documents_company_source_url_idx
  on documents(company_id, source_url)
  where source_url is not null;

create index on chunks using hnsw (embedding vector_cosine_ops);

-- Row Level Security
alter table companies enable row level security;
alter table documents enable row level security;
alter table chunks enable row level security;
alter table company_summaries enable row level security;
alter table query_logs enable row level security;
alter table stock_quotes enable row level security;

grant select, insert, update, delete on table stock_quotes to service_role;
