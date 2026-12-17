-- Agenda y Pendientes en vivo de /admin (16-dic-2026).
-- Aditiva e idempotente: solo agrega columnas opcionales a public.admin_events,
-- un disparador que las llena a partir de meta.estado (así scripts/bitacora_pedido.sh
-- sigue funcionando sin cambios) y la publicación Realtime. No cambia ni borra columnas,
-- políticas ni datos existentes. RLS sigue igual: solo admins (is_donexto_admin) y service_role.

alter table public.admin_events add column if not exists package text;
alter table public.admin_events add column if not exists priority smallint;
alter table public.admin_events add column if not exists sort_order integer;
alter table public.admin_events add column if not exists started_at timestamptz;
alter table public.admin_events add column if not exists completed_at timestamptz;
alter table public.admin_events add column if not exists evidence_url text;
alter table public.admin_events add column if not exists evidence_type text;
-- Datos estructurados NO sensibles de la agenda (nunca correos, tokens ni datos personales).
alter table public.admin_events add column if not exists metadata jsonb not null default '{}'::jsonb;

do $$
begin
  if not exists (select 1 from pg_constraint where conname = 'admin_events_priority_range') then
    alter table public.admin_events add constraint admin_events_priority_range
      check (priority is null or priority between 1 and 5);
  end if;
  if not exists (select 1 from pg_constraint where conname = 'admin_events_package_len') then
    alter table public.admin_events add constraint admin_events_package_len
      check (package is null or length(package) between 1 and 80);
  end if;
  if not exists (select 1 from pg_constraint where conname = 'admin_events_evidence_url_https') then
    alter table public.admin_events add constraint admin_events_evidence_url_https
      check (evidence_url is null or (evidence_url ~ '^https://' and length(evidence_url) <= 500));
  end if;
  if not exists (select 1 from pg_constraint where conname = 'admin_events_evidence_type_valid') then
    alter table public.admin_events add constraint admin_events_evidence_type_valid
      check (evidence_type is null or evidence_type in ('pr','commit','deploy','doc','otro'));
  end if;
end $$;

create index if not exists admin_events_agenda_idx
  on public.admin_events (package, priority, sort_order);
create index if not exists admin_events_completed_idx
  on public.admin_events (completed_at desc) where completed_at is not null;

-- Primer/último momento de un estado dentro de meta.historial (null si no hay).
create or replace function public.admin_events_hist_at(meta jsonb, estados text[], ultimo boolean)
returns timestamptz language sql immutable set search_path = public, pg_catalog as $$
  select case when ultimo then max((h->>'at')::timestamptz) else min((h->>'at')::timestamptz) end
  from jsonb_array_elements(case when jsonb_typeof(meta->'historial') = 'array' then meta->'historial' else '[]'::jsonb end) h
  where h->>'estado' = any(estados) and (h->>'at') is not null;
$$;
revoke all on function public.admin_events_hist_at(jsonb, text[], boolean) from public, anon;

-- Llena started_at / completed_at a partir del estado del pedido (meta.estado).
create or replace function public.admin_events_agenda_sync()
returns trigger language plpgsql set search_path = public, pg_catalog as $$
declare
  estado text;
begin
  if new.package is null and nullif(btrim(coalesce(new.meta->>'paquete', '')), '') is not null then
    new.package := left(btrim(new.meta->>'paquete'), 80);
  end if;
  -- Solo entradas con seguimiento (meta.estado) o con paquete; los demás eventos no se tocan.
  if not (coalesce(new.meta, '{}'::jsonb) ? 'estado') and new.package is null then
    return new;
  end if;
  estado := coalesce(new.meta->>'estado', case when new.status = 'resuelto' then 'hecho' else 'pendiente' end);
  if estado in ('en_curso', 'hecho') and new.started_at is null then
    new.started_at := coalesce(public.admin_events_hist_at(new.meta, array['en_curso', 'hecho'], false), now());
  end if;
  if estado = 'hecho' then
    if new.completed_at is null then
      new.completed_at := coalesce(new.ended_at, public.admin_events_hist_at(new.meta, array['hecho'], true), now());
    end if;
  elsif estado in ('pendiente', 'en_curso') then
    new.completed_at := null;
  end if;
  return new;
end;
$$;
revoke all on function public.admin_events_agenda_sync() from public, anon, authenticated;
drop trigger if exists admin_events_agenda_sync on public.admin_events;
create trigger admin_events_agenda_sync before insert or update on public.admin_events
  for each row execute function public.admin_events_agenda_sync();

-- Relleno inicial solo de las columnas nuevas, con los disparadores apagados para NO mover
-- updated_at (la "última actividad") ni tocar título, detalle, estado o meta.
alter table public.admin_events disable trigger admin_events_touch;
alter table public.admin_events disable trigger admin_events_agenda_sync;

update public.admin_events e
set started_at = coalesce(public.admin_events_hist_at(e.meta, array['en_curso', 'hecho'], false), e.occurred_at)
where e.started_at is null and e.meta->>'estado' in ('en_curso', 'hecho');

update public.admin_events e
set completed_at = coalesce(public.admin_events_hist_at(e.meta, array['hecho'], true), e.ended_at, e.updated_at)
where e.completed_at is null and e.meta->>'estado' = 'hecho';

alter table public.admin_events enable trigger admin_events_touch;
alter table public.admin_events enable trigger admin_events_agenda_sync;

-- Realtime (postgres_changes respeta RLS: solo admins reciben cambios).
do $$
begin
  if exists (select 1 from pg_publication where pubname = 'supabase_realtime')
     and not exists (select 1 from pg_publication_tables
                     where pubname = 'supabase_realtime' and schemaname = 'public' and tablename = 'admin_events') then
    alter publication supabase_realtime add table public.admin_events;
  end if;
end $$;
