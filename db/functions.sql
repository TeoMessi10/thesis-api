-- Vektorsökning: hittar de mest relevanta chunksen för ett bolag
create or replace function match_chunks(
  query_embedding vector(1536),
  filter_company_id uuid,
  match_count int default 10
)
returns table (
  id uuid,
  chunk_text text,
  page_number int,
  similarity float
)
language sql stable
set search_path = public, extensions, pg_temp
as $$
  select
    chunks.id,
    chunks.chunk_text,
    chunks.page_number,
    1 - (chunks.embedding <=> query_embedding) as similarity
  from chunks
  where chunks.company_id = filter_company_id
  order by chunks.embedding <=> query_embedding
  limit match_count;
$$;
