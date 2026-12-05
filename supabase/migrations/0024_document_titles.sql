-- contract-1.7 (OQ-97; user 2026-12-04): news headlines on the stock page.
-- 1. source_document_versions.title: the title as received. It may be filled once while it is null (backfill of rows
--    ingested before this column), never changed after; every other column stays append-only as before.
-- 2. stock_headlines: the newest version of each news document x every security of its subject companies.
--    security_invoker: the caller's RLS applies (source_documents / data_sources are researcher+, versions by visibility).

alter table source_document_versions add column if not exists title text;

create or replace function source_document_versions_guard() returns trigger
language plpgsql as $$
begin
  if tg_op = 'DELETE' then
    raise exception 'IMMUTABLE: source document versions are append-only' using errcode = 'P0001';
  end if;
  if old.title is not null and new.title is distinct from old.title then
    raise exception 'IMMUTABLE: the title of document version % is already set', old.doc_version_id
      using errcode = 'P0001';
  end if;
  if (to_jsonb(new) - 'visibility' - 'title') is distinct from (to_jsonb(old) - 'visibility' - 'title') then
    raise exception 'IMMUTABLE: document version % is append-only; corrections create a new version', old.doc_version_id
      using errcode = 'P0001';
  end if;
  return new;
end $$;

create or replace view stock_headlines with (security_invoker = true) as
select s.security_id, d.doc_id, v.doc_version_id, v.version, d.source_id, v.title, d.canonical_url,
       v.source_published_at, v.source_published_precision, v.received_at, v.available_at, v.visibility
  from source_document_versions v
  join source_documents d using (doc_id)
  join data_sources ds on ds.source_id = d.source_id
  join securities s on s.company_id = any (d.subject_company_ids)
 where ds.kind = 'news'
   and v.title is not null
   and not exists (select 1 from source_document_versions n where n.doc_id = v.doc_id and n.version > v.version);

grant select on stock_headlines to authenticated;
