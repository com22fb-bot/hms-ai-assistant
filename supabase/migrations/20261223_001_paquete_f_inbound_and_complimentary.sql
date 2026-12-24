-- Paquete F (2026-12-23): 9.15 reenvio inbound + licencias de cortesia (lic).
-- 100% reversible via supabase/rollbacks/20261223_001_paquete_f_inbound_and_complimentary_rollback.sql
-- NO aplicar a produccion sin autorizacion explicita.

create table if not exists public.inbound_forwarding_addresses (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users(id) on delete cascade,
    workspace_id uuid not null references public.workspaces(id) on delete cascade,
    token text not null unique,
    address text not null unique,
    is_active boolean not null default true,
    created_at timestamptz not null default timezone('utc', now()),
    updated_at timestamptz not null default timezone('utc', now()),
    unique (user_id, workspace_id)
);

alter table public.inbound_forwarding_addresses enable row level security;
revoke all on public.inbound_forwarding_addresses from anon, authenticated;

create index if not exists idx_inbound_forwarding_user
    on public.inbound_forwarding_addresses (user_id);

-- Licencias de cortesia (familiares / conocidos) sobre account_plans sin tocar Stripe.
alter table public.account_plans
    drop constraint if exists account_plans_plan_code_check;

alter table public.account_plans
    add constraint account_plans_plan_code_check
    check (plan_code in ('trial', 'monthly', 'annual', 'complimentary'));

alter table public.account_plans
    add column if not exists complimentary_note text,
    add column if not exists complimentary_expires_at timestamptz,
    add column if not exists complimentary_granted_by text,
    add column if not exists complimentary_granted_at timestamptz;
