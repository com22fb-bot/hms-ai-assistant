-- Rollback reversible de 20261218_002_paquete_d_rfc_and_k5_learning.sql
-- No elimina mensajes, casos ni las columnas originales internet_message_id/in_reply_to/references_header.

drop index if exists public.idx_motor_learning_feedback_ws_subject;
drop index if exists public.idx_motor_learning_feedback_ws_sender;
drop table if exists public.motor_learning_feedback;

drop index if exists public.idx_comm_messages_account_rfc_in_reply_to;
drop index if exists public.idx_comm_messages_account_rfc_message_id;

alter table public.communication_messages
  drop column if exists rfc_references,
  drop column if exists rfc_in_reply_to,
  drop column if exists rfc_message_id;
