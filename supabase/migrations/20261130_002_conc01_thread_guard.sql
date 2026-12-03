-- 20261130_002_conc01_thread_guard — Ronda 2C (R2-C4)
-- NO APLICAR en producción sin revisión de GPT-6 y autorización expresa de Héctor.
-- Requiere 20261031_001 y 20261130_001 aplicadas (esta migración solo reemplaza
-- public.conc01_commit_message: misma firma, mismos permisos, SECURITY INVOKER,
-- search_path = pg_catalog, pg_temp). No crea índices, no toca tablas ni datos.
-- Rollback: supabase/rollbacks/20261130_002_conc01_thread_guard_rollback.sql
--   (restaura literalmente la función de 20261130_001).
--
-- Extiende insert_guarded:
--   * R2-C2 (sin cambios de semántica): event_key + ventana + seen + statuses.
--   * R2-C4 (nuevo): thread_id + account_id + seen_thread + statuses.
--     Alcance (workspace_id, account_id, thread_id). Sin ventana temporal: el
--     vinculador de hilo no usa ventana ni destinatarios (basta el mismo buzón).
-- Orden FIJO de bloqueos consultivos, para evitar interbloqueos:
--   1) conc01:thread:{workspace}:{account}:{thread_id}   (si hay hilo)
--   2) conc01:event_key:{workspace}:{event_key}          (si hay clave de evento)
-- Nunca al revés. Si solo hay una clave, solo se toma ese bloqueo.
-- Con los bloqueos ya tomados se comprueba si otro trabajador confirmó un caso
-- compatible no evaluado por este (seen / seen_thread). Conflicto -> SQLSTATE
-- 40001 y rollback completo de la transacción del mensaje.
-- Por qué NO un índice único (account, thread): un caso CERRADO del mismo hilo
-- puede coexistir con uno nuevo abierto (el vinculador solo mira estados abiertos).
-- Un índice único los rechazaría o los fusionaría indebidamente.
-- Orden de despliegue: migración ANTES que el código. El código nuevo con la
-- función anterior falla CERRADO (tipo/guarda no reconocidos -> rollback,
-- mensaje en retry_pending), nunca deja un alta a medias.
-- Lectura: READ COMMITTED. Cada sentencia PL/pgSQL toma instantánea nueva, así
-- que la comprobación posterior al bloqueo ve los casos ya confirmados.

create or replace function public.conc01_commit_message(
  p_message_id uuid,
  p_workspace_id uuid,
  p_account_id uuid,
  p_token text,
  p_ops jsonb
) returns jsonb
language plpgsql
security invoker
set search_path = pg_catalog, pg_temp
as $$
declare
  v_account uuid;
  v_processed boolean;
  v_reason text;
  v_ws uuid;
  op jsonb;
  v_table text;
  v_kind text;
  v_row jsonb;
  v_where jsonb;
  v_cols text;
  v_sets text;
  v_cond text;
  v_extra text;
  v_applied int := 0;
  v_skipped int := 0;
  v_n int;
  v_deduped uuid[] := '{}';
  v_thread uuid;
  v_key text;
  v_same boolean;
  -- 20261130_001 (R2-C1..C3)
  v_set jsonb;
  v_inc jsonb;
  v_gt jsonb;
  v_guard jsonb;
  v_gkey text;
  v_glower timestamptz;
  v_gupper timestamptz;
  v_gseen uuid[];
  v_gstatuses text[];
  v_parts text[];
  -- 20261130_002 (R2-C4)
  v_gthread uuid;
  v_gacc uuid;
  v_gseen_thread uuid[];
begin
  -- Parámetros: tipos los valida la firma; valores aquí.
  if p_message_id is null or p_workspace_id is null or p_account_id is null then
    raise exception 'conc01: parámetros incompletos' using errcode = '22023';
  end if;
  if p_token is null or p_token !~ '^classifying:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' then
    raise exception 'conc01: testigo inválido' using errcode = '22023';
  end if;
  if p_ops is null or jsonb_typeof(p_ops) <> 'array' or jsonb_array_length(p_ops) > 200 then
    raise exception 'conc01: operaciones inválidas' using errcode = '22023';
  end if;

  -- Único bloqueo explícito, siempre primero y por PK (orden de bloqueo constante).
  select m.account_id, m.case_processed, m.triage_reason, m.thread_id
    into v_account, v_processed, v_reason, v_thread
    from public.communication_messages m
   where m.id = p_message_id
   for update;

  if not found or v_account is distinct from p_account_id or v_processed
     or v_reason is distinct from p_token then
    return jsonb_build_object('status', 'claim_lost');
  end if;

  select a.workspace_id into v_ws from public.communication_accounts a where a.id = p_account_id;
  if v_ws is distinct from p_workspace_id then
    return jsonb_build_object('status', 'claim_lost');
  end if;

  for op in select value from jsonb_array_elements(p_ops) loop
    v_table := op->>'table';
    v_kind := op->>'kind';
    v_row := op->'row';
    v_where := op->'where';
    v_extra := '';

    if v_table is null or v_table not in ('intelligent_cases', 'case_events', 'case_notifications',
        'case_messages', 'case_participants', 'organizational_patterns', 'communication_messages') then
      raise exception 'conc01: tabla no permitida' using errcode = '22023';
    end if;

    -- R2-C2/R2-C4: alta con guarda. Bloqueos consultivos en orden FIJO (hilo, luego evento)
    -- para no interbloquearse. Con los bloqueos tomados se comprueba que ningún caso
    -- compatible, no evaluado por este trabajador, se haya confirmado entre tanto.
    -- Conflicto: 40001 y rollback completo; el mensaje queda en retry_pending y el
    -- reintento lo vincula al caso existente.
    if v_kind = 'insert_guarded' then
      v_guard := op->'guard';
      if v_table <> 'intelligent_cases' or jsonb_typeof(v_row) <> 'object' or jsonb_typeof(v_guard) <> 'object' then
        raise exception 'conc01: guarda inválida' using errcode = '22023';
      end if;
      v_gkey := nullif(v_guard->>'event_key', '');
      v_gthread := null;
      if v_guard ? 'thread_id' and nullif(v_guard->>'thread_id', '') is not null then
        begin
          v_gthread := (v_guard->>'thread_id')::uuid;
        exception when invalid_text_representation then
          raise exception 'conc01: guarda inválida' using errcode = '22023';
        end;
      end if;
      if v_gkey is null and v_gthread is null then
        raise exception 'conc01: guarda inválida' using errcode = '22023';
      end if;
      if jsonb_typeof(v_guard->'statuses') <> 'array' or jsonb_array_length(v_guard->'statuses') not between 1 and 20 then
        raise exception 'conc01: guarda inválida' using errcode = '22023';
      end if;
      select array_agg(value) into v_gstatuses from jsonb_array_elements_text(v_guard->'statuses');

      -- R2-C4: hilo del MISMO buzón. thread_id y account_id deben coincidir con la fila
      -- y con el mensaje reclamado (v_thread, p_account_id). Sin ventana: el vinculador
      -- de hilo no la usa. seen_thread = casos de ese hilo ya evaluados por el trabajador.
      if v_gthread is not null then
        if v_thread is distinct from v_gthread
           or (v_row->>'primary_thread_id')::uuid is distinct from v_gthread then
          raise exception 'conc01: guarda no coincide con el hilo del caso' using errcode = '22023';
        end if;
        begin
          v_gacc := (v_guard->>'account_id')::uuid;
        exception when invalid_text_representation then
          raise exception 'conc01: guarda inválida' using errcode = '22023';
        end;
        if v_gacc is distinct from p_account_id
           or (v_row->>'account_id')::uuid is distinct from p_account_id then
          raise exception 'conc01: guarda no coincide con la cuenta del caso' using errcode = '22023';
        end if;
        if jsonb_typeof(v_guard->'seen_thread') <> 'array' or jsonb_array_length(v_guard->'seen_thread') > 50 then
          raise exception 'conc01: guarda inválida' using errcode = '22023';
        end if;
        select coalesce(array_agg(value::uuid), '{}') into v_gseen_thread
          from jsonb_array_elements_text(v_guard->'seen_thread');
      end if;

      -- R2-C2: clave de evento (semántica intacta).
      if v_gkey is not null then
        if length(v_gkey) > 300 or v_gkey is distinct from (v_row->'metadata'->>'event_key') then
          raise exception 'conc01: guarda no coincide con la clave del caso' using errcode = '22023';
        end if;
        if jsonb_typeof(v_guard->'seen') <> 'array' or jsonb_array_length(v_guard->'seen') > 50 then
          raise exception 'conc01: guarda inválida' using errcode = '22023';
        end if;
        v_glower := (v_guard->>'lower')::timestamptz;
        v_gupper := (v_guard->>'upper')::timestamptz;
        if v_glower is null or v_gupper is null or v_glower > v_gupper then
          raise exception 'conc01: ventana de guarda inválida' using errcode = '22023';
        end if;
        select coalesce(array_agg(value::uuid), '{}') into v_gseen from jsonb_array_elements_text(v_guard->'seen');
      end if;

      -- Orden fijo de bloqueo: hilo y después evento. Los dos (si aplican) ANTES de comprobar.
      if v_gthread is not null then
        perform pg_catalog.pg_advisory_xact_lock(
          pg_catalog.hashtextextended(
            'conc01:thread:' || p_workspace_id::text || ':' || p_account_id::text || ':' || v_gthread::text, 0));
      end if;
      if v_gkey is not null then
        perform pg_catalog.pg_advisory_xact_lock(
          pg_catalog.hashtextextended('conc01:event_key:' || p_workspace_id::text || ':' || v_gkey, 0));
      end if;

      if v_gthread is not null then
        if exists (select 1 from public.intelligent_cases c
                    where c.workspace_id = p_workspace_id
                      and c.account_id = p_account_id
                      and c.primary_thread_id = v_gthread
                      and c.status::text = any (v_gstatuses)
                      and c.id <> all (v_gseen_thread)) then
          raise exception 'conc01: caso concurrente del mismo hilo' using errcode = '40001';
        end if;
      end if;
      if v_gkey is not null then
        if exists (select 1 from public.intelligent_cases c
                    where c.workspace_id = p_workspace_id
                      and c.metadata->>'event_key' = v_gkey
                      and c.status::text = any (v_gstatuses)
                      and c.last_activity_at >= v_glower
                      and c.opened_at <= v_gupper
                      and c.id <> all (v_gseen)) then
          raise exception 'conc01: caso concurrente con la misma clave de evento' using errcode = '40001';
        end if;
      end if;
      v_kind := 'insert';
    end if;

    -- R2-C1/R2-C3: actualización atómica del caso. increment = col + n en SQL (sin leer y
    -- reescribir); greatest = GREATEST(actual, candidato): monotónica, nunca retrocede y no
    -- depende de un compare-and-set que la concurrencia puede invalidar.
    if v_kind = 'update_atomic' then
      v_set := coalesce(op->'set', '{}'::jsonb);
      v_inc := coalesce(op->'increment', '{}'::jsonb);
      v_gt := coalesce(op->'greatest', '{}'::jsonb);
      if v_table <> 'intelligent_cases' then
        raise exception 'conc01: update atómico no permitido' using errcode = '42501';
      end if;
      if jsonb_typeof(v_where) <> 'object' or not (v_where ? 'id')
         or (select count(*) from jsonb_object_keys(v_where)) <> 1
         or jsonb_typeof(v_set) <> 'object' or jsonb_typeof(v_inc) <> 'object' or jsonb_typeof(v_gt) <> 'object' then
        raise exception 'conc01: update atómico inválido' using errcode = '22023';
      end if;
      if exists (select 1 from jsonb_object_keys(v_inc) k where k not in ('source_count', 'reminder_count'))
         or exists (select 1 from jsonb_each(v_inc) e
                     where jsonb_typeof(e.value) <> 'number' or e.value::text !~ '^[0-9]{1,4}$')
         or exists (select 1 from jsonb_object_keys(v_gt) k where k not in ('risk_score', 'last_activity_at'))
         or exists (select 1 from jsonb_object_keys(v_set) k
                     where k in ('source_count', 'reminder_count', 'risk_score', 'last_activity_at')
                        or k = any (array['id', 'workspace_id', 'account_id', 'case_id', 'message_id',
                                          'event_id', 'thread_id', 'primary_thread_id'])) then
        raise exception 'conc01: columna no permitida en update atómico' using errcode = '42501';
      end if;
      select array_agg(p) into v_parts from (
        select format('%I = r.%I', k, k) p from jsonb_object_keys(v_set) k
        union all select format('%I = coalesce(t.%I, 0) + i.%I', k, k, k) from jsonb_object_keys(v_inc) k
        union all select format('%I = greatest(t.%I, g.%I)', k, k, k) from jsonb_object_keys(v_gt) k
      ) s;
      if v_parts is null then
        continue;
      end if;
      execute format(
        'update public.intelligent_cases t set %s from jsonb_populate_record(null::public.intelligent_cases, $1) r, '
        'jsonb_populate_record(null::public.intelligent_cases, $2) i, '
        'jsonb_populate_record(null::public.intelligent_cases, $3) g '
        'where t.id = ($4)::uuid and t.workspace_id = $5',
        array_to_string(v_parts, ', ')
      ) using v_set, v_inc, v_gt, v_where->>'id', p_workspace_id;
      get diagnostics v_n = row_count;
      v_applied := v_applied + v_n;
      continue;
    end if;

    if v_kind = 'insert' then
      if jsonb_typeof(v_row) <> 'object' then
        raise exception 'conc01: fila inválida' using errcode = '22023';
      end if;
      -- Aislamiento: cada fila nueva pertenece al mismo workspace / cuenta / mensaje.
      if v_table in ('intelligent_cases', 'case_events', 'case_notifications', 'organizational_patterns')
         and (v_row->>'workspace_id')::uuid is distinct from p_workspace_id then
        raise exception 'conc01: workspace no coincide' using errcode = '42501';
      end if;
      if v_table = 'intelligent_cases' and (v_row->>'account_id')::uuid is distinct from p_account_id then
        raise exception 'conc01: cuenta no coincide' using errcode = '42501';
      end if;
      if v_table = 'intelligent_cases' and (v_row->>'primary_thread_id') is not null
         and (v_row->>'primary_thread_id')::uuid is distinct from v_thread then
        raise exception 'conc01: hilo no coincide' using errcode = '42501';
      end if;
      -- Vínculos y eventos: message_id obligatorio y exactamente p_message_id.
      if v_table in ('case_messages', 'case_events')
         and ((v_row->>'message_id') is null
              or (v_row->>'message_id')::uuid is distinct from p_message_id) then
        raise exception 'conc01: mensaje no coincide' using errcode = '42501';
      end if;
      if v_table = 'case_events' and (v_row->>'id') is null then
        raise exception 'conc01: evento sin id' using errcode = '22023';
      end if;
      if v_table in ('case_messages', 'case_participants', 'case_events', 'case_notifications')
         and not exists (select 1 from public.intelligent_cases c
                          where c.id = (v_row->>'case_id')::uuid and c.workspace_id = p_workspace_id) then
        raise exception 'conc01: caso de otro workspace' using errcode = '42501';
      end if;
      if v_table = 'communication_messages' then
        raise exception 'conc01: insert de mensaje no permitido' using errcode = '42501';
      end if;
      if v_table = 'case_notifications' then
        if (v_row->>'event_id') is null then
          raise exception 'conc01: notificación sin evento' using errcode = '42501';
        end if;
        if (v_row->>'event_id')::uuid = any (v_deduped) then
          -- Dedupe válido: el evento de este mismo lote ya existía (ON CONFLICT); no se notifica dos veces.
          v_skipped := v_skipped + 1;
          continue;
        end if;
        if not exists (select 1 from public.case_events e
                        where e.id = (v_row->>'event_id')::uuid
                          and e.message_id = p_message_id
                          and e.case_id = (v_row->>'case_id')::uuid
                          and e.workspace_id = p_workspace_id) then
          raise exception 'conc01: evento de la notificación no corresponde' using errcode = '42501';
        end if;
      end if;
      select string_agg(format('%I', k), ', ') into v_cols from jsonb_object_keys(v_row) as k;
      execute format(
        'insert into public.%I (%s) select %s from jsonb_populate_record(null::public.%I, $1) %s',
        v_table, v_cols, v_cols, v_table,
        case when op->>'on_conflict' = 'nothing' and v_table = 'case_events' then 'on conflict do nothing' else '' end
      ) using v_row;
      get diagnostics v_n = row_count;
      if v_table = 'case_events' and v_n = 0 then
        v_deduped := v_deduped || (v_row->>'id')::uuid;
      end if;
      v_applied := v_applied + v_n;
      continue;

    elsif v_kind = 'update' then
      if jsonb_typeof(v_where) <> 'object' or not (v_where ? 'id') or jsonb_typeof(op->'set') <> 'object' then
        raise exception 'conc01: update sin filtro por id' using errcode = '22023';
      end if;
      -- Aislamiento de filas existentes.
      if v_table = 'communication_messages' then
        if (v_where->>'id')::uuid is distinct from p_message_id then
          raise exception 'conc01: update de otro mensaje' using errcode = '42501';
        end if;
      elsif v_table in ('intelligent_cases', 'organizational_patterns') then
        v_extra := format(' and t.workspace_id = %L::uuid', p_workspace_id);
      elsif v_table = 'case_participants' then
        v_extra := format(' and exists (select 1 from public.intelligent_cases c where c.id = t.case_id and c.workspace_id = %L::uuid)', p_workspace_id);
      else
        raise exception 'conc01: update no permitido' using errcode = '42501';
      end if;
      -- Columnas de propiedad / claves foráneas inmutables en TODAS las tablas de la lista:
      -- se rechaza cualquier valor distinto del actual (p. ej. case_id de case_participants, H1).
      foreach v_key in array array['id', 'workspace_id', 'account_id', 'case_id', 'message_id',
                                     'event_id', 'thread_id', 'primary_thread_id'] loop
        if (op->'set') ? v_key then
          execute format('select exists (select 1 from public.%I t where t.id = $1 and t.%I::text is not distinct from $2)',
                         v_table, v_key)
            into v_same using (v_where->>'id')::uuid, op->'set'->>v_key;
          if not v_same then
            raise exception 'conc01: columna % inmutable', v_key using errcode = '42501';
          end if;
        end if;
      end loop;
      select string_agg(format('%I = r.%I', k, k), ', ') into v_sets from jsonb_object_keys(op->'set') as k;
      -- id con '=' para usar la PK (IS NOT DISTINCT FROM no usa índice); el resto, null-seguro.
      select string_agg(case when k = 'id' then 't.id = w.id'
                             else format('t.%I is not distinct from w.%I', k, k) end, ' and ') into v_cond
        from jsonb_object_keys(v_where) as k;
      execute format(
        'update public.%I t set %s from jsonb_populate_record(null::public.%I, $1) r, '
        'jsonb_populate_record(null::public.%I, $2) w where %s%s',
        v_table, v_sets, v_table, v_table, v_cond, v_extra
      ) using op->'set', v_where;
    else
      raise exception 'conc01: operación no permitida' using errcode = '22023';
    end if;
    get diagnostics v_n = row_count;
    v_applied := v_applied + v_n;
  end loop;

  return jsonb_build_object('status', 'ok', 'applied', v_applied, 'skipped', v_skipped);
end;
$$;

comment on function public.conc01_commit_message(uuid, uuid, uuid, text, jsonb) is
  'CONC-01 R2 + Ronda 2C (20261130_002): FOR UPDATE + testigo; update_atomic; insert_guarded (event_key y/o hilo).';

revoke all on function public.conc01_commit_message(uuid, uuid, uuid, text, jsonb) from public;
do $$
begin
  if exists (select 1 from pg_catalog.pg_roles where rolname = 'anon') then
    revoke all on function public.conc01_commit_message(uuid, uuid, uuid, text, jsonb) from anon;
  end if;
  if exists (select 1 from pg_catalog.pg_roles where rolname = 'authenticated') then
    revoke all on function public.conc01_commit_message(uuid, uuid, uuid, text, jsonb) from authenticated;
  end if;
  if exists (select 1 from pg_catalog.pg_roles where rolname = 'service_role') then
    grant execute on function public.conc01_commit_message(uuid, uuid, uuid, text, jsonb) to service_role;
  end if;
end $$;
