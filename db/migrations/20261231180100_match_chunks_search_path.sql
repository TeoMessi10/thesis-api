-- Fast search_path på match_chunks (ärende #12, Supabase-varningen
-- function_search_path_mutable).
-- Kör i Supabase SQL Editor. Filen kan köras flera gånger.
--
-- ALTER FUNCTION ändrar bara inställningen: signatur, funktionskropp och
-- rättigheter är oförändrade. `extensions` behövs för pgvectors typ och
-- <=>-operator. pg_temp står sist så att en temporär tabell inte kan skugga
-- public.chunks.
--
-- Återställ: alter function public.match_chunks(extensions.vector, uuid, int)
--            reset search_path;

alter function public.match_chunks(extensions.vector, uuid, int)
  set search_path = public, extensions, pg_temp;
