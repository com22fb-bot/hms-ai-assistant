-- Paquete D (puntos 22 / 9.5 y 23 / K5):
-- 1) Estandarizacion aditiva de cabeceras RFC 5322 en public.communication_messages
--    (conserva internet_message_id, in_reply_to y references_header intactos).
-- 2) Tabla reversible public.motor_learning_feedback para aprendizaje al
--    cancelar/descartar sugerencias o casos (K5).
-- 100% aditiva, idempotente y reversible con
-- supabase/rollbacks/20261218_002_paquete_d_rfc_and_k5_learning_rollback.sql

alter table public.communication_messages
  add column if not exists rfc_message_id text,
  add column if not exists rfc_in_reply_to text,
  add column if not exists rfc_references text[] not null default '{}'::text[];

-- Backfill no destructivo desde columnas existentes cuando aun no estan normalizadas.
update public.communication_messages
set rfc_message_id = lower(btrim(internet_message_id))
where rfc_message_id is null
  and internet_message_id is not null
  and btrim(internet_message_id) <> '';

update public.communication_messages
set rfc_in_reply_to = lower(btrim(in_reply_to))
where rfc_in_reply_to is null
  and in_reply_to is not null
  and btrim(in_reply_to) <> '';

create index if not exists idx_comm_messages_account_rfc_message_id
  on public.communication_messages (account_id, rfc_message_id)
  where rfc_message_id is not null;

create index if not exists idx_comm_messages_account_rfc_in_reply_to
  on public.communication_messages (account_id, rfc_in_reply_to)
  where rfc_in_reply_to is not null;

create table if not exists public.motor_learning_feedback (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null references public.workspaces(id) on delete cascade,
  account_id uuid references public.communication_accounts(id) on delete set null,
  case_id uuid references public.intelligent_cases(id) on delete set null,
  message_id uuid references public.communication_messages(id) on delete set null,
  feedback_type text not null
    check (feedback_type in ('dismiss', 'cancel', 'reject_suggestion')),
  sender_email text,
  sender_domain text,
  normalized_subject text,
  reason text,
  is_active boolean not null default true,
  reverted_at timestamptz,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_motor_learning_feedback_ws_sender
  on public.motor_learning_feedback (workspace_id, sender_email)
  where is_active = true;

create index if not exists idx_motor_learning_feedback_ws_subject
  on public.motor_learning_feedback (workspace_id, normalized_subject)
  where is_active = true;

alter table public.motor_learning_feedback enable row level security;

revoke truncate on table public.motor_learning_feedback from anon, authenticated, public;
