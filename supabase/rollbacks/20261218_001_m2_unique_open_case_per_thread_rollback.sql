-- Rollback de 20261218_001_m2_unique_open_case_per_thread.sql
-- Seguro y reversible: solo elimina el índice único parcial sin borrar datos.

drop index if exists public.uq_intelligent_cases_open_account_thread;
