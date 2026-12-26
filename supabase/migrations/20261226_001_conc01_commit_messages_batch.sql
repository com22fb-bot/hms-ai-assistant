-- 20261226_001_conc01_commit_messages_batch
-- NO aplicar a producción sin autorización explícita de Héctor.
-- No destructiva: crea UNA función y sus permisos. No modifica tablas ni datos al aplicarse.
-- Confirma en una sola transacción los mensajes sin caso (without_case) de un lote.
-- Cada elemento reutiliza public.conc01_commit_message, con exactamente el mismo fencing
-- CONC-01 (id, cuenta, workspace, testigo triage_reason y case_processed = false) y las
-- mismas columnas preparadas por el clasificador.
--
-- p_items: [{"p_message_id": uuid, "p_workspace_id": uuid, "p_account_id": uuid,
--            "p_token": "classifying:<uuid>", "p_ops": [ {...} ]}, ...]
-- Resultado por mensaje: committed | already_committed | claim_lost.
-- Cualquier error revierte todo el lote.
--
-- Rollback (antes, desactivar BATCH_COMMIT_RPC_ENABLED=false en el backend):
-- DROP FUNCTION IF EXISTS public.conc01_commit_messages_batch(jsonb);

create or replace function public.conc01_commit_messages_batch(p_items jsonb)
returns jsonb
language plpgsql
security invoker
set search_path = pg_catalog, pg_temp
as $$
declare
  v_item jsonb;
  v_op jsonb;
  v_set jsonb;
  v_id uuid;
  v_ws uuid;
  v_acc uuid;
  v_token text;
  v_result jsonb;
  v_status text;
  v_results jsonb := '[]'::jsonb;
  v_ids uuid[] := '{}';
  v_cond text;
  v_same boolean;
  v_committed int := 0;
  v_already int := 0;
  v_lost int := 0;
begin
  if p_items is null or jsonb_typeof(p_items) <> 'array' then
    raise exception 'conc01: lote inválido' using errcode = '22023';
  end if;
  if jsonb_array_length(p_items) > 5000 then
    raise exception 'conc01: lote demasiado grande' using errcode = '22023';
  end if;

  -- Validar todo el lote antes de escribir. Solo mensajes sin caso.
  for v_item in select value from jsonb_array_elements(p_items) loop
    if jsonb_typeof(v_item) <> 'object' then
      raise exception 'conc01: elemento inválido' using errcode = '22023';
    end if;
    v_id := (v_item->>'p_message_id')::uuid;
    v_ws := (v_item->>'p_workspace_id')::uuid;
    v_acc := (v_item->>'p_account_id')::uuid;
    v_token := v_item->>'p_token';
    if v_id is null or v_ws is null or v_acc is null then
      raise exception 'conc01: parámetros incompletos' using errcode = '22023';
    end if;
    if v_token is null or v_token !~ '^classifying:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' then
      raise exception 'conc01: testigo inválido' using errcode = '22023';
    end if;
    if v_id = any(v_ids) then
      raise exception 'conc01: mensaje repetido en el lote' using errcode = '22023';
    end if;
    v_ids := array_append(v_ids, v_id);

    if jsonb_typeof(v_item->'p_ops') is distinct from 'array' then
      raise exception 'conc01: operaciones inválidas' using errcode = '22023';
    end if;
    if jsonb_array_length(v_item->'p_ops') <> 1 then
      raise exception 'conc01: el lote solo admite mensajes sin caso' using errcode = '22023';
    end if;
    v_op := v_item->'p_ops'->0;
    v_set := v_op->'set';
    if v_op->>'table' is distinct from 'communication_messages'
       or v_op->>'kind' is distinct from 'update'
       or jsonb_typeof(v_op->'where') is distinct from 'object'
       or jsonb_typeof(v_set) is distinct from 'object'
       or (v_set->'case_processed') is distinct from 'true'::jsonb then
      raise exception 'conc01: el lote solo admite mensajes sin caso' using errcode = '22023';
    end if;
    if (v_op->'where'->>'id')::uuid is distinct from v_id then
      raise exception 'conc01: update de otro mensaje' using errcode = '42501';
    end if;
    if exists (
      select 1 from jsonb_object_keys(v_set) as k
       where not exists (
         select 1 from pg_catalog.pg_attribute a
          where a.attrelid = 'public.communication_messages'::regclass
            and a.attname = k and a.attnum > 0 and not a.attisdropped
       )
    ) then
      raise exception 'conc01: columna desconocida' using errcode = '42703';
    end if;
  end loop;

  -- Bloqueo en orden constante para evitar interbloqueos entre lotes concurrentes.
  perform 1
     from public.communication_messages m
    where m.id = any(v_ids)
    order by m.id
      for update;

  for v_item in select e.value from jsonb_array_elements(p_items) with ordinality as e(value, ord) order by e.ord loop
    v_id := (v_item->>'p_message_id')::uuid;
    v_ws := (v_item->>'p_workspace_id')::uuid;
    v_acc := (v_item->>'p_account_id')::uuid;
    v_token := v_item->>'p_token';
    v_op := v_item->'p_ops'->0;
    v_set := v_op->'set';

    v_result := public.conc01_commit_message(v_id, v_ws, v_acc, v_token, v_item->'p_ops');
    if v_result->>'status' = 'ok' then
      v_status := 'committed';
      v_committed := v_committed + 1;
    else
      -- La respuesta pudo perderse después de confirmar. Solo es idempotente si la fila
      -- pertenece a la misma cuenta/workspace y ya contiene exactamente lo que se envió.
      select string_agg(format('m.%I is not distinct from r.%I', k, k), ' and ')
        into v_cond
        from jsonb_object_keys(v_set) as k;
      execute format(
        'select exists (select 1 from public.communication_messages m '
        'join public.communication_accounts a on a.id = m.account_id '
        'cross join jsonb_populate_record(null::public.communication_messages, $1) r '
        'where m.id = $2 and m.account_id = $3 and a.workspace_id = $4 '
        'and m.case_processed = true and %s)',
        v_cond
      ) using v_set, v_id, v_acc, v_ws into v_same;
      if coalesce(v_same, false) then
        v_status := 'already_committed';
        v_already := v_already + 1;
      else
        v_status := 'claim_lost';
        v_lost := v_lost + 1;
      end if;
    end if;
    v_results := v_results || jsonb_build_array(jsonb_build_object('id', v_id, 'status', v_status));
  end loop;

  return jsonb_build_object(
    'status', 'ok',
    'committed', v_committed,
    'already_committed', v_already,
    'claim_lost', v_lost,
    'results', v_results
  );
end;
$$;

comment on function public.conc01_commit_messages_batch(jsonb) is
  'CONC-01: confirmación atómica por lote de mensajes sin caso, con el mismo fencing de conc01_commit_message.';

revoke all on function public.conc01_commit_messages_batch(jsonb) from public;
do $$
begin
  if exists (select 1 from pg_catalog.pg_roles where rolname = 'anon') then
    revoke all on function public.conc01_commit_messages_batch(jsonb) from anon;
  end if;
  if exists (select 1 from pg_catalog.pg_roles where rolname = 'authenticated') then
    revoke all on function public.conc01_commit_messages_batch(jsonb) from authenticated;
  end if;
  if exists (select 1 from pg_catalog.pg_roles where rolname = 'service_role') then
    grant execute on function public.conc01_commit_messages_batch(jsonb) to service_role;
  end if;
end $$;

notify pgrst, 'reload schema';

-- Rollback:
-- DROP FUNCTION IF EXISTS public.conc01_commit_messages_batch(jsonb);
