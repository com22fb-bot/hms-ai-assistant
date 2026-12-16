# Auditoría — Correo automático (al abrir y cada N minutos)

Para: LSCA Héctor M. Salcido Roacho · 15-dic-2026 (hora CDMX)
Rama: `feat/auto-mail-refresh` · Estado: PR abierto, **sin fusionar ni desplegar**.

## Alcance (especificación aprobada 15-dic)
- Al abrir la app (web y PWA instalada) se trae correo nuevo (incremental) del buzón conectado.
- Con la app abierta se repite cada N minutos: 1, 5, 15 o 30 (estándar 5), en Configuración › Correo.
- Reutiliza la importación guiada incremental existente (`start_guided_import`, solo lectura IMAP/API) y su regla de "ya hay un trabajo activo".
- Límite en backend: máximo 1 incremental por cuenta por minuto (memoria del proceso + `created_at` del último trabajo).
- Cuenta `needs_reauth` o `yahoo_required`: no se reintenta; se muestra una sola vez el aviso real de reconexión y el ciclo se detiene.
- Interruptor: `AUTO_MAIL_REFRESH_ENABLED` (apagado por defecto; sin él el endpoint responde `disabled` y el front detiene el ciclo).

## Cambios
- Backend: `backend/app/services/auto_mail_refresh.py` (decisión pura), `POST /gmail/import/auto` en `backend/app/api/guided_import.py`, preferencia `autoRefreshMinutes` en `nucleo_prefs.py` (se guarda en la tabla de preferencias existente; **sin migración**).
- Frontend: `lib/nucleo/autoMailRefresh.ts` (ciclo y bucle puros), selector en `SettingsView` (pestaña Correo), conexión en `app/page.tsx`, textos en 5 idiomas.
- Se omite el ciclo con la app en segundo plano; al volver a primer plano se intenta de nuevo (el límite de 1/min del backend lo protege).

## Límites respetados
- **No** se enciende `automatic_mail_scheduler` (`HMS_AUTO_SYNC_ENABLED` sin cambios) y **no** se llama ni reutiliza `_recover_recent_unprocessed`.
- No se toca R1, EVAL-01 ni BRAIN_V1/push; no se modifican buzones; no se procesaron correos reales; no hay datos personales ni secretos.

## Pruebas (reproducibles)
- `backend/tests/test_auto_mail_refresh.py` (9): interruptor apagado, inicio + límite 1/min, expiración del límite por `created_at`, reutiliza trabajo activo, `needs_reauth` sin reintento, `yahoo_required` → reconectar, inicial pendiente → omitido, valores permitidos de la preferencia, y **prueba estática (AST) + trampa en tiempo de ejecución** de que el camino nuevo nunca usa `_recover_recent_unprocessed` ni el programador antiguo.
- `frontend/lib/nucleo/autoMailRefresh.test.ts` (11): intervalos, ciclo (apagado, reconectar sin sondeo, límite, éxito, fallo por permiso) y bucle (al abrir + cada N, cambio de intervalo, aviso único, segundo plano).
- Local: backend 1557 ok (2 fallos previos en `test_microsoft_oauth.py`, también en `main` sin este cambio, por entorno local); frontend `tsc` ok y 250/250 pruebas de la lista de CI.

## Riesgos y pendientes
- Solo cubre el buzón principal que la app ya usa (`_mailbox_account`); varios buzones por usuario quedarían para otra fase.
- Errores 400 que no son de permiso (p. ej. iCloud/Microsoft) se reintentan en el siguiente turno, limitados a 1/min por cuenta.
- Para activar: poner `AUTO_MAIL_REFRESH_ENABLED=true` en Railway (cambio de configuración de producción → requiere confirmación de Héctor).
