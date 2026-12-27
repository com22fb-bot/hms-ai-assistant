-- Ahorro de almacenamiento: estado del cuerpo (ruido recortado o descargado a R2).
-- Aditiva y reversible. NO aplicada a producción: requiere confirmación de Héctor.
-- Con las banderas INGEST_DROP_NOISE_BODIES y BODY_OFFLOAD_R2_ENABLED apagadas
-- (valor por defecto) el código no lee ni escribe estas columnas.

alter table public.communication_messages
  add column if not exists body_storage text,
  add column if not exists body_r2_key text,
  add column if not exists body_sha256 text;

comment on column public.communication_messages.body_storage is
  'NULL = cuerpo en la base; noise_trimmed = ruido/promoción guardado solo con resumen; r2 = cuerpo gzip en Cloudflare R2 (body_r2_key).';

-- Reversa (manual, solo si se decide):
-- alter table public.communication_messages
--   drop column if exists body_storage,
--   drop column if exists body_r2_key,
--   drop column if exists body_sha256;
