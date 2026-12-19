-- 20261218_001_m2_unique_open_case_per_thread — Paquete C · M2 (CONC-01)
-- NO APLICAR en producción sin confirmación de Héctor.
-- Garantiza a nivel de base de datos que un mismo hilo (account_id, primary_thread_id)
-- no pueda tener más de un caso abierto simultáneamente, cerrando la carrera entre
-- trabajadores concurrentes que procesan dos mensajes distintos del mismo hilo sin caso.
--
-- Requisito previo en producción: verificar 0 duplicados abiertos previos con:
--   SELECT account_id, primary_thread_id, count(*)
--   FROM public.intelligent_cases
--   WHERE primary_thread_id IS NOT NULL
--     AND status IN ('new','analyzing','in_progress','delegated','waiting_internal','waiting_external')
--   GROUP BY 1, 2 HAVING count(*) > 1;
--
-- Rollback: supabase/rollbacks/20261218_001_m2_unique_open_case_per_thread_rollback.sql

create unique index if not exists uq_intelligent_cases_open_account_thread
  on public.intelligent_cases (account_id, primary_thread_id)
  where primary_thread_id is not null
    and status in (
      'new',
      'analyzing',
      'in_progress',
      'delegated',
      'waiting_internal',
      'waiting_external'
    );
