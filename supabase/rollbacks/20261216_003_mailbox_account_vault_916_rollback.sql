-- Reversión de 20261216_003_mailbox_account_vault_916.sql (9.16).
-- Borra solo las dos tablas nuevas y su función de updated_at.
-- No toca cuentas, buzones (communication_accounts / oauth_credentials),
-- sesiones ni datos de correo.
-- ATENCIÓN: borra las credenciales guardadas en la bóveda. Antes de correrla
-- en producción, confirma que exista un respaldo reciente.
drop table if exists public.mailbox_account_vault;
drop function if exists public.mailbox_account_vault_touch();
drop table if exists public.account_deletion_audit;
