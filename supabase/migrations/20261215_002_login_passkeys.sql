-- Entrar con huella o cara (passkeys / WebAuthn). Aditiva: crea dos tablas
-- nuevas y no toca ninguna existente.
-- login_passkeys: solo la llave PÚBLICA de cada passkey (la huella o la cara
-- nunca salen del teléfono). login_passkey_challenges: retos de un solo uso,
-- solo su SHA-256, caducan en 5 minutos y el backend purga lo de más de 1 día.
-- Solo las usa el backend con service role; anon y authenticated no tienen
-- acceso. Son datos de autenticación, no datos de correo, así que no dependen
-- de HMS_DATA_MUTATIONS_ENABLED (igual que login_email_codes y oauth_states).
-- Reversión: supabase/rollbacks/20261215_002_login_passkeys_rollback.sql

create table if not exists public.login_passkeys (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  credential_id text not null unique check (length(credential_id) between 16 and 1400),
  public_key text not null check (length(public_key) between 16 and 4000),
  sign_count bigint not null default 0 check (sign_count >= 0),
  transports text[] not null default '{}',
  device_type text,
  backed_up boolean not null default false,
  label text check (label is null or length(label) <= 60),
  created_at timestamptz not null default now(),
  last_used_at timestamptz,
  revoked_at timestamptz
);

comment on table public.login_passkeys is
  'Passkeys (huella o cara) para entrar a Donexto. Solo llave pública; revocar = revoked_at.';

create index if not exists login_passkeys_user_idx
  on public.login_passkeys (user_id) where revoked_at is null;

create table if not exists public.login_passkey_challenges (
  id uuid primary key default gen_random_uuid(),
  purpose text not null check (purpose in ('register','login')),
  user_id uuid references auth.users (id) on delete cascade,
  challenge_hash text not null check (length(challenge_hash) = 64),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  used_at timestamptz
);

comment on table public.login_passkey_challenges is
  'Retos WebAuthn de un solo uso (solo SHA-256). Retención: 1 día; el backend purga lo viejo.';

create index if not exists login_passkey_challenges_created_idx
  on public.login_passkey_challenges (created_at);

alter table public.login_passkeys enable row level security;
alter table public.login_passkey_challenges enable row level security;
revoke all on public.login_passkeys from anon, authenticated;
revoke all on public.login_passkey_challenges from anon, authenticated;
-- Sin políticas: solo service role (que omite RLS) lee y escribe.
