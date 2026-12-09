# Seguridad de la superficie — 9 dic 2026, 21:31 UTC

Revisión de `donexto.com`, `www.donexto.com`, `www.donexto.com/admin`, `app.donexto.com` y de la base `tgirnpystoydvbxlvlzz`. No se probaron ataques. Se leyeron permisos, reglas de fila, el HTML público y las cabeceras.

## S1 aplicado

En la lista vigente, S1 junta este cierre y el que antes se llamó S1b.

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

## S1, segunda parte (antes S1b)

Migración `revoke_truncate_remaining_public_tables`, versión `20261209213747`. El SQL está en `supabase/migrations/20261209_002_revoke_truncate_remaining_public_tables.sql`.

- `anon` ya no tiene permiso en las 14 tablas que faltaban.
- `authenticated` ya no puede vaciar ninguna tabla de `public`. En `audit_log`, `case_triage_backups`, `notifications`, `reminders`, `user_workspaces` y `users` tampoco le queda leer ni escribir: no hay reglas de fila y el sitio no las usa.
- Siguen para un usuario entrado las lecturas y escrituras que ya tenían regla: `profiles`, `admin_events`, `alerts`, `emails`, `mail_accounts`, `tasks`, `communication_accounts`, `workspaces`, `workspace_members`, `donexto_alert_rules`, `donexto_preferences`. El panel sigue pudiendo leer, crear y editar `admin_events`.
- `service_role` conserva todo, incluido vaciar.
- Comprobado: ninguna tabla de `public` deja `TRUNCATE` a `anon` ni a `authenticated`.
- Una tabla nueva creada por `postgres` ya no hereda ese vaciado. El rol interno `supabase_admin` sí lo sigue heredando: el cambio de su default respondió `permission denied` y no se forzó.

No se borró ningún dato.

## S2 aplicado

Migración `case_messages_same_workspace`, versión `20261209215043`. El SQL está en `supabase/migrations/20261209_003_case_messages_same_workspace.sql`.

El disparador `trg_case_messages_same_workspace` corre antes de insertar un vínculo o de cambiar su caso o su mensaje. Rechaza la escritura si el buzón del mensaje y el caso no están en el mismo espacio, o si no se puede saber el espacio. Dos buzones del mismo espacio sí pasan. `anon` y `authenticated` no pueden llamar la función. `service_role` sí, porque el motor escribe por ahí.

Ensayo en la misma base, con filas desechables ya borradas: un vínculo entre dos buzones del mismo espacio se guardó; un vínculo hacia otro espacio se rechazó; reasignar el caso también se rechazó. Después del ensayo siguen 8 vínculos reales, 0 cruces y 0 espacios de ensayo.

## Lista vigente

Los números vuelven a ir seguidos. El cerebro salió de esta lista. OBS-05 se fue con el motor. Lo que se llamaba S6 es S3.

| Vigente | Antes | Estado |
|---|---|---|
| S1 | S1 y S1b | Cerrado. Las dos migraciones de permisos. |
| S2 | S2 | Cerrado. Vínculo de caso en el mismo espacio. |
| S3 | S6 | Abierto. Confirmar que el modo solo lectura es intencional. `/health` lo sigue reportando apagado. |
| S4 | S7 | Abierto. El dashboard no abre sin verificar el correo del buzón. |
| S5 | OBS-06 | Abierto. Cinco migraciones fallan desde cero en local. |
| S6 | S8 | Abierto. Rol de lectura en Railway. |
| S7 | S9 | Abierto. Límite al descargar adjuntos. |
| S8 | S10 | Abierto. Contraseñas ya filtradas, apagadas en Auth. |
| S9 | sin número | Abierto. Falta CSP en los tres sitios. |

## Lo que sigue, en orden

1. **S3.** Confirmar que el modo solo lectura de inventario es intencional. Sigue apagado.
2. **S4.** El dashboard no debe abrirse sin verificar el correo del buzón.
3. **S5.** OBS-06: cinco migraciones fallan desde cero en local. Es deriva del esquema.
4. **S6.** Rol de lectura en el panel de Railway. No cambiar valores en esa pasada.
5. **S7.** Límite de frecuencia al descargar adjuntos. El botón del frontend sigue pendiente.
6. **S8.** Encender en Auth la revisión de contraseñas ya filtradas. No se cambió el ajuste.
7. **S9.** CSP en los tres sitios. Es endurecimiento, no el hueco de las tablas.

Hay 41 tablas con seguridad por fila y cero reglas. La llave pública y un usuario entrado ya no pueden vaciarlas. En las seis sin regla, un usuario entrado tampoco puede leerlas ni escribirlas.
