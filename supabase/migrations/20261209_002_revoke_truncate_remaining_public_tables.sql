-- S1b. Ya aplicado en producción como migración
-- revoke_truncate_remaining_public_tables, versión 20261209213747.
--
-- La llave pública (anon) pierde todo permiso sobre las tablas que todavía
-- lo tenían. Un usuario entrado pierde TRUNCATE en todas ellas: vaciar una
-- tabla ignora las reglas de fila. En las seis sin ninguna regla de fila
-- también pierde el resto, porque el sitio no las consulta.
--
-- Se conservan SELECT, INSERT, UPDATE y DELETE de authenticated donde ya
-- había reglas: profiles, admin_events, alerts, emails, mail_accounts,
-- tasks, communication_accounts, workspaces, workspace_members,
-- donexto_alert_rules, donexto_preferences.
-- service_role no se toca.
--
-- Las tablas nuevas creadas por postgres ya no heredan TRUNCATE para anon
-- ni authenticated. El rol supabase_admin sigue con ese default: cambiarlo
-- devolvió permission denied.
--
-- Nota S5 (OBS-06): varias tablas legacy (alerts, emails, mail_accounts,
-- case_triage_backups) existían en producción sin migración de creación en
-- este repositorio. Se verifica existencia con to_regclass() para que la
-- migración sea idempotente tanto en producción como en bases desde cero.

do $$
declare
  tbl text;
begin
  foreach tbl in array array[
    'alerts',
    'audit_log',
    'case_triage_backups',
    'communication_accounts',
    'emails',
    'mail_accounts',
    'notifications',
    'profiles',
    'reminders',
    'tasks',
    'user_workspaces',
    'users',
    'workspace_members',
    'workspaces'
  ] loop
    if to_regclass(format('public.%I', tbl)) is not null then
      execute format('revoke all on table public.%I from anon', tbl);
    end if;
  end loop;

  foreach tbl in array array[
    'admin_events',
    'alerts',
    'audit_log',
    'case_triage_backups',
    'communication_accounts',
    'donexto_alert_rules',
    'donexto_preferences',
    'emails',
    'mail_accounts',
    'notifications',
    'profiles',
    'reminders',
    'tasks',
    'user_workspaces',
    'users',
    'workspace_members',
    'workspaces'
  ] loop
    if to_regclass(format('public.%I', tbl)) is not null then
      execute format('revoke truncate on table public.%I from authenticated', tbl);
    end if;
  end loop;

  foreach tbl in array array[
    'audit_log',
    'case_triage_backups',
    'notifications',
    'reminders',
    'user_workspaces',
    'users'
  ] loop
    if to_regclass(format('public.%I', tbl)) is not null then
      execute format('revoke all on table public.%I from authenticated', tbl);
    end if;
  end loop;
end $$;

alter default privileges for role postgres in schema public
  revoke truncate on tables from anon, authenticated;
