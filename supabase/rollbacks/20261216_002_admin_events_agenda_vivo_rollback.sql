-- Reversión de 20261216_002_admin_events_agenda_vivo.sql.
-- Quita solo lo que agregó esa migración; la Bitácora (columnas originales y meta) queda intacta.
do $$
begin
  if exists (select 1 from pg_publication_tables
             where pubname = 'supabase_realtime' and schemaname = 'public' and tablename = 'admin_events') then
    alter publication supabase_realtime drop table public.admin_events;
  end if;
end $$;
drop trigger if exists admin_events_agenda_sync on public.admin_events;
drop function if exists public.admin_events_agenda_sync();
drop function if exists public.admin_events_hist_at(jsonb, text[], boolean);
drop index if exists public.admin_events_agenda_idx;
drop index if exists public.admin_events_completed_idx;
alter table public.admin_events drop constraint if exists admin_events_priority_range;
alter table public.admin_events drop constraint if exists admin_events_package_len;
alter table public.admin_events drop constraint if exists admin_events_evidence_url_https;
alter table public.admin_events drop constraint if exists admin_events_evidence_type_valid;
alter table public.admin_events
  drop column if exists package,
  drop column if exists priority,
  drop column if exists sort_order,
  drop column if exists started_at,
  drop column if exists completed_at,
  drop column if exists evidence_url,
  drop column if exists evidence_type,
  drop column if exists metadata;
