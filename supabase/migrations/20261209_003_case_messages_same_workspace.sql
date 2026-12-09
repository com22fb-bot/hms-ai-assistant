-- S2. Ya aplicado en producción como migración
-- case_messages_same_workspace, versión 20261209215043.
--
-- Un vínculo nuevo o reasignado se rechaza si el buzón del mensaje y el caso
-- están en espacios distintos. Dos buzones del mismo espacio sí pueden
-- vincularse. No revisa las filas que ya existían: esa noche eran 8 y ninguna
-- cruzaba. No borra mensajes ni casos.

create or replace function public.case_messages_same_workspace()
returns trigger
language plpgsql
set search_path = public, pg_catalog
as $$
declare
  message_workspace uuid;
  case_workspace uuid;
begin
  select a.workspace_id
    into message_workspace
  from public.communication_messages m
  join public.communication_accounts a on a.id = m.account_id
  where m.id = new.message_id;

  select c.workspace_id
    into case_workspace
  from public.intelligent_cases c
  where c.id = new.case_id;

  if message_workspace is null
     or case_workspace is null
     or message_workspace is distinct from case_workspace then
    raise exception 'case_messages: el buzón del mensaje y el caso no comparten espacio'
      using errcode = '23514';
  end if;
  return new;
end;
$$;

revoke all on function public.case_messages_same_workspace() from public, anon, authenticated;
grant execute on function public.case_messages_same_workspace() to service_role;

drop trigger if exists trg_case_messages_same_workspace on public.case_messages;
create trigger trg_case_messages_same_workspace
before insert or update of case_id, message_id
on public.case_messages
for each row
execute function public.case_messages_same_workspace();
