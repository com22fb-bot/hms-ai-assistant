-- 20261226_002_guided_import_status_light
-- NO aplicar a producción sin autorización explícita de Héctor.
-- No destructiva: crea una función de LECTURA. No modifica tablas ni datos.
-- Devuelve los trabajos de importación de una cuenta sin las listas internas
-- de referencias (yahoo_refs, icloud_refs, microsoft_refs y similares), que en
-- buzones grandes pesan cientos de KB. Si una lista existía, deja una lista
-- vacía con la misma clave para conservar las comprobaciones de presencia.
--
-- Rollback: DROP FUNCTION IF EXISTS public.guided_import_status_light(uuid);

create or replace function public.guided_import_light_metadata(p_metadata jsonb)
returns jsonb
language sql
immutable
security invoker
set search_path = pg_catalog, pg_temp
as $$
  select coalesce(
    (
      select jsonb_object_agg(
        e.key,
        case
          when e.key = 'refs'
            or e.key like '%\_refs' escape '\'
            or e.key like '%\_message_refs' escape '\'
          then '[]'::jsonb
          else e.value
        end
      )
      from jsonb_each(coalesce(p_metadata, '{}'::jsonb)) as e
    ),
    '{}'::jsonb
  );
$$;

create or replace function public.guided_import_status_light(p_account_id uuid)
returns jsonb
language sql
stable
security invoker
set search_path = pg_catalog, public
as $$
  select jsonb_build_object(
    'jobs', coalesce((
      select jsonb_agg(item order by created_at desc)
      from (
        select
          j.created_at,
          (to_jsonb(j) - 'metadata')
            || jsonb_build_object('metadata', public.guided_import_light_metadata(j.metadata)) as item
        from public.gmail_sync_jobs j
        where j.account_id = p_account_id
        order by j.created_at desc
        limit 30
      ) recent
    ), '[]'::jsonb),
    'completed_historical', coalesce((
      select jsonb_agg(item order by created_at desc)
      from (
        select
          j.created_at,
          (to_jsonb(j) - 'metadata')
            || jsonb_build_object('metadata', public.guided_import_light_metadata(j.metadata)) as item
        from public.gmail_sync_jobs j
        where j.account_id = p_account_id
          and j.mode = 'historical'
          and j.status = 'completed'
        order by j.created_at desc
        limit 50
      ) done
    ), '[]'::jsonb)
  );
$$;

revoke all on function public.guided_import_light_metadata(jsonb) from public;
revoke all on function public.guided_import_status_light(uuid) from public;

do $$
begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    revoke all on function public.guided_import_light_metadata(jsonb) from anon;
    revoke all on function public.guided_import_status_light(uuid) from anon;
  end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    revoke all on function public.guided_import_light_metadata(jsonb) from authenticated;
    revoke all on function public.guided_import_status_light(uuid) from authenticated;
  end if;
  if exists (select 1 from pg_roles where rolname = 'service_role') then
    grant execute on function public.guided_import_light_metadata(jsonb) to service_role;
    grant execute on function public.guided_import_status_light(uuid) to service_role;
  end if;
end $$;
