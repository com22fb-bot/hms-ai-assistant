# Auditoría — Entrar a Donexto con un código de 6 dígitos por correo (agenda 9.13)

**Para:** LSCA Héctor M. Salcido Roacho
**Fecha y hora:** 15-dic-2026, 4:00 p. m. (hora CDMX)
**Base:** `main` @ `e25b513` · **Rama:** `feat/login-codigo-correo`
**Estado:** LISTO PARA REVISIÓN — **NO fusionado, NO migrado, NO desplegado.** Héctor debe confirmar una sola vez, con botones, antes de publicar.

## 1. Alcance

Que una persona con cuenta Donexto ya existente y un buzón activo conectado pueda entrar pidiendo un código de 6 dígitos enviado a su correo, sin la contraseña de aplicación de 16 caracteres (caso real: Yahoo no la ofrece sin verificación en 2 pasos).

- Backend: `backend/app/services/login_email_code.py`, endpoints `POST /auth/login/code/request` y `POST /auth/login/code/verify`, y el campo `email_code_available` en `/auth/login/resolve`.
- Frontend: pantalla «Enviarme un código» (`EmailCodeLoginForm.tsx`, `lib/emailCodeLogin.ts`) en `LoginScreen.tsx`.
- Base de datos: tabla nueva `login_email_codes` (migración aditiva + reversión).
- **No se toca:** buzones ni sus llaves guardadas, motor de casos, R1, EVAL-01, BRAIN_V1, `_recover_recent_unprocessed`, buzones originales. Entrar y conectar el buzón siguen siendo cosas separadas: el código abre la misma sesión que abre hoy la conexión del buzón, pero no lee ni reconecta nada.

## 2. Seguridad (cada punto tiene prueba)

| Requisito | Cómo se cumple | Prueba |
|---|---|---|
| Código con hash en la base | HMAC-SHA256 del código (ligado al id de fila y al correo); nunca el código en claro. Correo e IP también como HMAC. | `test_only_hashes_stored_and_nothing_logged`, `test_supabase_store_queries` |
| Caduca en 10 minutos | `expires_at = creado + 10 min` | `test_expired_code`, `test_valid_just_before_ten_minutes` |
| Un solo uso | Cambio atómico `pending → used` (solo gana quien lo cambia); un código nuevo deja el anterior como `superseded`. | `test_correct_code_opens_once`, `test_new_code_supersedes_previous` |
| Límite por correo y por IP | 3 envíos cada 15 min por correo y por IP en base (cuentan también los correos sin cuenta), más límites HTTP: 10 solicitudes / 20 verificaciones por IP cada 15 min. | `test_send_limit_per_email`, `test_send_limit_per_ip_counts_unknown_emails`, `test_rate_limit_http_429` |
| Intentos limitados | 5 intentos por código; luego queda bloqueado (`locked`, HTTP 429). | `test_five_wrong_attempts_lock_code`, `test_bad_code_http_400_and_lock_429` |
| Respuesta genérica | La solicitud siempre responde el mismo mensaje exista o no el correo; el código incorrecto/caducado/inexistente responde el mismo mensaje. | `test_unknown_email_gets_same_generic_answer_and_no_mail`, `test_unknown_email_generic_http_answer` |
| Solo cuentas confirmadas y conectadas | Elegibilidad: usuario existente + miembro activo de un workspace con `communication_accounts` activa. Se vuelve a comprobar al validar. | `test_needs_active_mailbox`, `test_existing_with_mailbox_offers_code`, `test_new_email_keeps_current_flow` |
| Sin códigos ni secretos en logs | Los logs solo llevan una referencia corta del hash; el código y el correo nunca se escriben. | `test_only_hashes_stored_and_nothing_logged` |
| Correo | El código no va en el asunto; 5 idiomas. Falla de envío: código inutilizable, misma respuesta genérica. | `test_email_templates_have_all_languages_and_no_code_in_subject`, `test_delivery_failure_still_generic_and_code_unusable` |

Todas las pruebas usan envío simulado (mock): no se manda ningún correo real.

## 3. Evidencia de pruebas (15-dic-2026, sobre `e25b513`)

- Backend completo: **1521 pasaron**, 50 omitidas, 7 xfail, 0 fallos (24 son las nuevas de este cambio).
- Frontend: `npx tsc --noEmit` sin errores; `npm run build` correcto; `lib/emailCodeLogin.test.ts` 6/6 (agregado a la lista de pruebas de `deploy-donexto.yml`).

## 4. Recuperación

- **Interruptor:** `LOGIN_EMAIL_CODE_ENABLED=false` en Railway apaga el flujo sin desplegar código (la opción deja de ofrecerse y los endpoints responden 503).
- **Sin migración, el flujo queda apagado solo:** si la tabla no existe, `store_ready()` da falso y la app sigue como hoy (conexión del buzón).
- **Revertir código:** revertir el PR (cambio solo aditivo).
- **Revertir base:** `supabase/rollbacks/20261215_001_login_email_codes_rollback.sql` (`drop table`; solo hashes temporales, no toca cuentas ni buzones).

## 5. Pasos para salir a producción (requieren confirmación de Héctor)

1. Aplicar la migración `supabase/migrations/20261215_001_login_email_codes.sql` en Supabase producción.
2. Fusionar el PR (Railway y Cloudflare publican solos).
3. Variables en Railway: **no hace falta ninguna nueva.** Ya existen `RESEND_API_KEY`, `SUPPORT_SMTP_FROM` y `OAUTH_ENCRYPTION_KEY` (la llave de hash se deriva de esta última; opcional `LOGIN_CODE_SECRET` de 32+ caracteres). El remitente es `SUPPORT_SMTP_FROM` (por omisión `support@donexto.com`); su dominio debe estar verificado en Resend.
4. Verificar en producción con la cuenta de Héctor (solicitar y validar un código) y anotarlo en la Bitácora.
