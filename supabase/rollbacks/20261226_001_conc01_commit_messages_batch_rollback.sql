-- Rollback de 20261226_001_conc01_commit_messages_batch.
-- Antes: establecer BATCH_COMMIT_RPC_ENABLED=false (o desplegar el código anterior).
-- Solo retira la función por lote; conserva conc01_commit_message y todos los datos.
DROP FUNCTION IF EXISTS public.conc01_commit_messages_batch(jsonb);
notify pgrst, 'reload schema';
