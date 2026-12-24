-- Rollback Paquete F (2026-12-23): revierte 9.15 inbound_forwarding_addresses
-- y columnas de licencias de cortesia en account_plans.

drop table if exists public.inbound_forwarding_addresses cascade;

update public.account_plans
set plan_code = 'trial'
where plan_code = 'complimentary';

alter table public.account_plans
    drop constraint if exists account_plans_plan_code_check;

alter table public.account_plans
    add constraint account_plans_plan_code_check
    check (plan_code in ('trial', 'monthly', 'annual'));

alter table public.account_plans
    drop column if exists complimentary_note,
    drop column if exists complimentary_expires_at,
    drop column if exists complimentary_granted_by,
    drop column if exists complimentary_granted_at;
