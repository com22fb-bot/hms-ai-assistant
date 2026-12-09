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

revoke all on table
  public.alerts,
  public.audit_log,
  public.case_triage_backups,
  public.communication_accounts,
  public.emails,
  public.mail_accounts,
  public.notifications,
  public.profiles,
  public.reminders,
  public.tasks,
  public.user_workspaces,
  public.users,
  public.workspace_members,
  public.workspaces
from anon;

revoke truncate on table
  public.admin_events,
  public.alerts,
  public.audit_log,
  public.case_triage_backups,
  public.communication_accounts,
  public.donexto_alert_rules,
  public.donexto_preferences,
  public.emails,
  public.mail_accounts,
  public.notifications,
  public.profiles,
  public.reminders,
  public.tasks,
  public.user_workspaces,
  public.users,
  public.workspace_members,
  public.workspaces
from authenticated;

revoke all on table
  public.audit_log,
  public.case_triage_backups,
  public.notifications,
  public.reminders,
  public.user_workspaces,
  public.users
from authenticated;

alter default privileges for role postgres in schema public
  revoke truncate on tables from anon, authenticated;
