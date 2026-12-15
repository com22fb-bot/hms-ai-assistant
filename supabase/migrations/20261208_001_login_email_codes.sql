-- Entrar con código de 6 dígitos por correo (cuentas existentes con buzón
-- conectado). Aditiva: crea una tabla nueva y no toca ninguna existente.
-- Solo guarda hashes HMAC (correo, IP y código): ni el correo ni el código
-- en claro. Solo la usa el backend con service role; anon y authenticated
-- no tienen acceso. Son datos de autenticación, no datos de correo, así que
-- no dependen de HMS_DATA_MUTATIONS_ENABLED (igual que oauth_states).
-- Reversión: supabase/rollbacks/20261208_001_login_email_codes_rollback.sql

create table if not exists public.login_email_codes (
  id uuid primary key default gen_random_uuid(),
  email_hash text not null check (length(email_hash) = 64),
  ip_hash text not null check (length(ip_hash) = 64),
  code_hash text check (code_hash is null or length(code_hash) = 64),
  status text not null default 'pending'
    check (status in ('pending','used','expired','locked','superseded','failed','ignored')),
  attempts smallint not null default 0 check (attempts between 0 and 10),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  consumed_at timestamptz
);

comment on table public.login_email_codes is
  'Códigos de acceso por correo (solo hashes). Retención: 2 días; el backend purga lo viejo.';

create index if not exists login_email_codes_email_idx
  on public.login_email_codes (email_hash, created_at desc);
create index if not exists login_email_codes_ip_idx
  on public.login_email_codes (ip_hash, created_at desc);

alter table public.login_email_codes enable row level security;
revoke all on public.login_email_codes from anon, authenticated;
-- Sin políticas: solo service role (que omite RLS) lee y escribe.
