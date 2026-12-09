# Seguridad de la superficie — 9 dic 2026, 21:31 UTC

Revisión de `donexto.com`, `www.donexto.com`, `www.donexto.com/admin`, `app.donexto.com` y de la base `tgirnpystoydvbxlvlzz`. No se probaron ataques. Se leyeron permisos, reglas de fila, el HTML público y las cabeceras.

## S1 aplicado

Migración `revoke_anon_authenticated_motor_tables`, versión `20261209213131`.

Se quitó `ALL` (incluido `TRUNCATE`) a `anon` y `authenticated` en:

`communication_messages`, `communication_threads`, `communication_tasks`, `attachments`, `ai_analysis`, `gmail_sync_jobs`, `system_incidents`, `case_reclassification_runs`.

Comprobado después: esas ocho ya no dejan seleccionar ni truncar con la llave pública ni con la de un usuario entrado. `service_role` (el servidor) sigue pudiendo leer e insertar. No se borró ningún dato. El PR #193 sigue en borrador; no se fusionó. El cambio en producción es solo esa migración.

## Lo que vi en los tres sitios

| Superficie | Qué respondió |
|---|---|
| `donexto.com` y `www.donexto.com` | 200. El apex termina en `www`. |
| `donexto.com/admin` y `www.donexto.com/admin` | 200. Es la pantalla de entrada del panel, no los datos. |
| `app.donexto.com/` | 200. La app. |
| `app.donexto.com/admin` | Termina en `https://www.donexto.com/admin`. |
| `api.donexto.com/health` | 200. `0.4.6`, commit `5b4b03a`, mutaciones apagadas, `inventory_read_only`. |

En los sitios de Cloudflare hay HSTS, `X-Frame-Options: SAMEORIGIN`, `nosniff`, `Referrer-Policy` y una `Permissions-Policy` que apaga cámara, micrófono y pagos. No hay `Content-Security-Policy`. El health de Railway no trae esas cabeceras.

El enlace de admin siempre contesta que el correo se envió, aunque el correo no esté autorizado. Hay límite de intentos. `is_donexto_admin()` solo dice sí o no para quien llama, buscando su propio id en la lista. `anon` no puede ejecutarla. Un usuario entrado sí. Eso es lo que usa la regla de `admin_events`.

El frontend, con la sesión del usuario, lee `profiles` y, en el panel, `admin_events`. No lee las ocho tablas del motor. No aparece `service_role` en el código del frontend.

## Lo que sigue, en orden

1. **S1b. El mismo hueco, en otras tablas.** `anon` todavía tiene `TRUNCATE` en 14 tablas: `alerts`, `audit_log`, `case_triage_backups`, `communication_accounts`, `emails`, `mail_accounts`, `notifications`, `profiles`, `reminders`, `tasks`, `user_workspaces`, `users`, `workspace_members`, `workspaces`. Seis de esas no tienen ninguna regla de fila: `audit_log`, `case_triage_backups`, `notifications`, `reminders`, `user_workspaces`, `users`. No se tocó esta noche: `authenticated` sí necesita leer `profiles` y `admin_events`. El siguiente corte es quitar `TRUNCATE` (y el `ALL` de `anon` donde la app no lo usa), sin quitar el `SELECT` que el sitio sí usa.
2. **S2.** `case_messages` e `intelligent_cases` ya no tienen permiso para `anon` ni `authenticated`. La API pública no las escribe. El riesgo que queda es el servidor, que usa `service_role` y no se releyó línea por línea.
3. **S3.** `find_case_v1` sin filtro de espacio. Sigue abierto. Bloquea encender `BRAIN_V1`.
4. **S4 y S5.** OBS-05 y OBS-06, como en el tablero. No se reabrieron esta noche.
5. **S6.** Confirmado otra vez: mutaciones apagadas.
6. **S7.** El dashboard no debe abrirse sin verificar el correo del buzón. Sigue pendiente.
7. **Contraseñas filtradas.** Supabase tiene apagada la revisión contra contraseñas ya publicadas. El panel permite entrar con contraseña. Conviene encenderla en Auth. No se cambió el ajuste.
8. **CSP.** Falta en los tres sitios. Es endurecimiento, no el hueco de las tablas.

Hay 41 tablas con seguridad por fila y cero reglas. En las ocho del motor eso ya no alcanza a la llave pública, porque se le quitó el permiso. En las seis sin regla y con `TRUNCATE` para `anon`, el hueco sigue.
