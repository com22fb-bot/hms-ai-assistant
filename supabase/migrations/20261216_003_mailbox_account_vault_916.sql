-- 9.16 Historial de cuentas y bóveda cifrada para usuarios que regresan.
-- Aditiva: crea dos tablas nuevas y no toca ninguna existente.
--
-- public.mailbox_account_vault
--   Guarda, cifrados con AES-256-GCM en el backend, el correo del buzón y su
--   credencial (contraseña de aplicación o tokens), más la fecha del primer
--   registro. La búsqueda es por HMAC-SHA-256 del correo normalizado: la base
--   nunca ve el correo ni la credencial en claro. No tiene user_id a propósito:
--   sobrevive a pausar, cancelar o vencer la suscripción (y al borrado de la
--   cuenta por limpieza o por el admin) para que el usuario que regresa
--   recupere su conexión sin crear otra contraseña de aplicación.
--   Solo se borra cuando el usuario confirma «Eliminar cuenta» (Apple 5.1.1(v),
--   Google Play, LFPDPPP): el backend borra la fila y deja un registro anónimo.
--
-- public.account_deletion_audit
--   Registro anónimo de cada purga de la bóveda: acción, proveedor y fecha.
--   Sin correo, sin user id, sin credencial.
--
-- Ambas: RLS activo y forzado; anon y authenticated sin acceso; solo el
-- backend (service_role) las usa.
-- Reversión: supabase/rollbacks/20261216_003_mailbox_account_vault_916_rollback.sql

create table if not exists public.mailbox_account_vault (
  id uuid primary key default gen_random_uuid(),
  email_ciphertext bytea not null,
  email_lookup_hmac bytea not null,
  provider text not null
    check (provider in ('yahoo','google','microsoft','other')),
  credential_ciphertext bytea not null,
  credential_version smallint not null default 1,
  first_registered_at timestamptz not null default now(),
  last_subscription_status text not null
    check (last_subscription_status in ('active','paused','cancelled','expired')),
  last_subscription_at timestamptz,
  reactivated_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint mailbox_account_vault_email_lookup_hmac_key unique (email_lookup_hmac),
  constraint mailbox_account_vault_hmac_len check (octet_length(email_lookup_hmac) = 32)
);

comment on table public.mailbox_account_vault is
  '9.16: bóveda cifrada (AES-256-GCM en backend) de buzones para usuarios que regresan. Búsqueda por HMAC. Solo service_role. Se purga solo al confirmar «Eliminar cuenta».';

create index if not exists mailbox_account_vault_provider_idx
  on public.mailbox_account_vault (provider);

-- updated_at automático (función propia para no depender de otras migraciones).
create or replace function public.mailbox_account_vault_touch()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at := now();
  return new;
end;
$$;

drop trigger if exists mailbox_account_vault_touch on public.mailbox_account_vault;
create trigger mailbox_account_vault_touch
  before update on public.mailbox_account_vault
  for each row execute function public.mailbox_account_vault_touch();

revoke all on function public.mailbox_account_vault_touch() from public, anon, authenticated;

alter table public.mailbox_account_vault enable row level security;
alter table public.mailbox_account_vault force row level security;
revoke all on public.mailbox_account_vault from anon, authenticated;
grant select, insert, update, delete on public.mailbox_account_vault to service_role;

drop policy if exists vault_no_client_access on public.mailbox_account_vault;
create policy vault_no_client_access on public.mailbox_account_vault
  as restrictive
  for all
  to anon, authenticated
  using (false)
  with check (false);

create table if not exists public.account_deletion_audit (
  id uuid primary key default gen_random_uuid(),
  action text not null check (action = 'vault_purged'),
  provider text,
  occurred_at timestamptz not null default now()
);

comment on table public.account_deletion_audit is
  '9.16: registro anónimo de purgas de la bóveda al eliminar cuenta. Sin PII, sin correo, sin user id, sin credencial.';

alter table public.account_deletion_audit enable row level security;
alter table public.account_deletion_audit force row level security;
revoke all on public.account_deletion_audit from anon, authenticated;
revoke all on public.account_deletion_audit from service_role;
grant insert on public.account_deletion_audit to service_role;

drop policy if exists deletion_audit_no_client_access on public.account_deletion_audit;
create policy deletion_audit_no_client_access on public.account_deletion_audit
  as restrictive
  for all
  to anon, authenticated
  using (false)
  with check (false);
