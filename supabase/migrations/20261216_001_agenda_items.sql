-- Agenda del tablero (AGEN-01). Aditiva: crea una tabla nueva y no toca
-- ninguna existente. Guarda SOLO fechas derivadas de correos y casos ya
-- almacenados: tipo (vencimiento, entrega, renovación, fin de prueba, cita,
-- reservación, evento), estado (activa, cambiada, cancelada), fecha con zona
-- horaria y el asunto recortado como título. No guarda cuerpo ni remitente.
-- La escribe solo el backend (service role) y solo con
-- AGENDA_EXTRACTION_ENABLED=true. Sin relleno en esta migración: el relleno
-- de producción se hace al publicar, con confirmación.
-- Reversión: supabase/rollbacks/20261216_001_agenda_items_rollback.sql

create table if not exists public.agenda_items (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid,
  account_id uuid not null,
  source_type text not null check (source_type in ('message','case')),
  source_id uuid not null,
  kind text not null check (kind in ('due','delivery','renewal','trial_end','appointment','reservation','event')),
  status text not null default 'active' check (status in ('active','changed','cancelled')),
  starts_at timestamptz not null,
  time_known boolean not null default false,
  tz text not null default 'America/Mexico_City',
  title text not null check (length(title) <= 160),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (account_id, source_type, source_id, kind)
);

comment on table public.agenda_items is
  'Agenda AGEN-01: fechas derivadas (solo lectura) de correos y casos guardados. Reconstruible; se puede borrar sin perder datos de origen.';

create index if not exists agenda_items_account_starts_idx
  on public.agenda_items (account_id, starts_at);

alter table public.agenda_items enable row level security;
revoke all on public.agenda_items from anon, authenticated;
revoke truncate on public.agenda_items from anon, authenticated;
-- Sin políticas: solo service role (que omite RLS) lee y escribe.
