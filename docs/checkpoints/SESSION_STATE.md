# ESTADO DE LA SESIÓN

## Checkpoint

CP-2026-12-09-002

---

## Fecha

9 de diciembre de 2026, 21:45 UTC (15:45, hora del centro de México).

---

## Para la siguiente sesión

Este archivo es el punto de entrada. Léelo junto con `docs/auditorias/INDICE.md` y `docs/auditorias/seguridad_superficie_2026-12-09.md`. El chat no se hereda. Cada paso cerrado de esta noche está en `main`.

## 15 de diciembre de 2026

Se registró en el repositorio la migración `20261210145748_admin_purge_keeps_admin_email`, aplicada directamente en producción el 10 de diciembre. Detalle en `docs/auditorias/migracion_admin_purge_2026-12-15.md`. No cambia la app ni la base.

---

## Rama de trabajo

`main`. El código de la app sigue en `5f3b7bd5dbdfb17601538f49272d00e434d03598`. Los commits de esta noche solo documentan y registran el SQL ya aplicado en la base. No cambian el comportamiento de la app.

---

## Estado del repositorio

- Producción: API `https://api.donexto.com/health` en `0.4.6`, commit `923c9fa`, `data_mutations_enabled` false, `data_mode` `inventory_read_only` (lectura de las 21:45 UTC).
- Railway vuelve a publicar cuando entra un commit a `main`, aunque sea de documentación.
- App: Worker `donexto-app` (`app.donexto.com`). Zona `donexto.com` (`www` y `/admin`).
- Base: Supabase `tgirnpystoydvbxlvlzz`. Mutaciones de datos apagadas. `BRAIN_V1` no se enciende. `YAHOO_MAIL_READ_ENABLED` no se activa.

---

## Qué se cerró hoy (respaldos)

Detalle y hashes: `docs/auditorias/respaldo_punto_2026-12-09.md` y `docs/ops/RESPALDO_INTEGRAL.md`.

1. **R1.** El secreto `SUPABASE_ACCESS_TOKEN` ya está en Actions. La corrida [48406223052](https://github.com/com22fb-bot/hms-ai-assistant/actions/runs/48406223052) guardó `management_config=sí` (8 campos secretos tachados). Objeto `weekly/donexto-weekly-20261209T211147Z-r48406223052-a1.tar.gpg`, sha256 `c700c8345cc437231d76729c6d2aacbcf627e25a6642e37752ec247896186d0a`, 35 535 521 bytes. Es el paquete vigente para restaurar.
2. **R2.** Reglas vivas de `donexto-backups`, leídas el 9-dic-2026: `db/`, `logs/` y `storage/` a 30 días; `weekly/` a 90 días. Las cuatro activas. 82 objetos, todos dentro de esos prefijos.
3. **R3.** Volcado suelto de hoy: `db/donexto-db-20261209T090045Z-r48266274726-a1.dump.gpg`, 6 170 347 bytes, sha256 `e9643d3dff314c88ed67d62a5b8aa1633fea45a46ec9cc3fb7cb9aaba14b51f6` (el de R2 coincide con el del log). El `db.dump` más reciente, con `pg_restore -l`, va dentro del paquete de las 21:11. Ese volcado es anterior a S1 y S1b.
4. **R4.** `SESSION_STATE`, `INDICE` y `RESPALDO_INTEGRAL` alineados en `5b4b03a`. P1 (#227, `4d8baa83`) y P2 (#228, `b4a72706`) figuran fusionados. La migración de contactos `20261127_001` está aplicada (`20261208014936`). `CONTACTS_V1_ENABLED` sigue en su defecto `false`.

La foto de las 20:37 (`48399751363`) sigue en el bucket. No trae la configuración administrativa de Auth. No es el paquete vigente.

---

## Índice

`docs/auditorias/INDICE.md` quedó alineado con GitHub y con la base:

- PR #227 (compuerta de exclusiones) fusionado el 8-dic-2026, merge `4d8baa83`.
- PR #228 (contactos P2) fusionado el 8-dic-2026, merge `b4a72706`.
- Migración `20261127_001_contacts_v1_identity` aplicada (versión `20261208014936`). `CONTACTS_V1_ENABLED` sigue en su defecto `false`; el valor de producción no se releyó.

---

## Qué se cerró hoy (seguridad)

Informe: `docs/auditorias/seguridad_superficie_2026-12-09.md`.

1. **S1.** Migración `revoke_anon_authenticated_motor_tables` (`20261209213131`), 21:31 UTC. Nota en `e9e4af0`. `anon` y `authenticated` ya no tienen permiso sobre las 8 tablas del motor. `service_role` sí. No se borró ningún dato. La segunda parte, antes llamada S1b, es la migración `revoke_truncate_remaining_public_tables` (`20261209213747`), 21:37 UTC. SQL en `supabase/migrations/20261209_002_revoke_truncate_remaining_public_tables.sql`. Nota en `923c9fa`. `anon` perdió las otras 14 tablas. `authenticated` ya no puede vaciar ninguna tabla de `public`. Conserva leer y escribir donde ya había regla, incluido `profiles` y `admin_events`. Una tabla nueva creada por `postgres` ya no hereda ese vaciado. El rol `supabase_admin` sí lo sigue heredando: el cambio respondió `permission denied`.
3. **PR #193.** Cerrado el 9-dic-2026 a las 21:43 UTC, sin fusionar. El `down.sql` de la rama `db/revoke-urgente` devolvería los permisos. No se ejecuta. La rama puede seguir existiendo.

## S2 aplicado

Migración `case_messages_same_workspace` (`20261209215043`). Un vínculo nuevo o reasignado se rechaza si el buzón y el caso no comparten espacio. Dos buzones del mismo espacio sí. Ensayo borrado al terminar. Siguen 8 vínculos y 0 cruces.

## Un solo cerebro

Decisión del 9-dic-2026, 22:10 UTC. Informe: `docs/auditorias/un_cerebro_2026-12-09.md`.

El cerebro de producción es el motor legacy. `BRAIN_V1_ENABLED` sigue en su defecto `false`. El v1 gana el corpus sintético del CI (precisión 0.967, recall 0.983) y pierde el lote ciego 4 (44 % contra un umbral de 85 %). El seco del 7-dic, con el legacy y 1 633 correos reales, abrió 5 casos. Outlook guarda `In-Reply-To` y `References` vacíos.

## Próximo paso

C1. Pedir en Microsoft Graph las cabeceras `In-Reply-To` y `References` y guardarlas. No enciende `BRAIN_V1`. Después, una familia a la vez en el motor actual: seguridad, facturas, eventos, renovaciones, medida con el mismo seco.

Lista de seguridad, seguida: S1 (los dos revoke, incluido el que se llamó S1b) y S2 cerrados. S3 es confirmar que el modo solo lectura es intencional (antes S6; `/health` lo reporta apagado). S4 es verificar el correo del buzón (antes S7). S5 es OBS-06. Siguen S6 Railway, S7 adjuntos, S8 contraseñas filtradas y S9 CSP.

En el motor, no en la lista S: OBS-05 (una regla marca el mensaje como procesado aunque la escritura falle) y el hueco de `find_case_v1`, que queda archivado mientras v1 esté apagado.

---

## Observaciones

La documentación forma parte del producto. Este archivo es el punto de restauración de la sesión. El checkpoint del 22-jul-2026 queda abajo como historial; ya no describe la rama ni el producto en producción.

---

# Historial de checkpoints

## CP-2026-07-22-001 — 22 de julio de 2026

Rama de trabajo de ese día: `architecture-v1`. Checkpoint activo entonces: CP-2026-07-22-001.

Ese día el objetivo era la primera demostración para Josué: Gmail, Microsoft / Hotmail, lectura real, análisis y tareas. Reglas que siguen vigentes: no rediseñar lo ya implementado, un cambio a la vez, documentar las decisiones y commitear los cambios importantes.

Archivos de esa sesión: `docs/checkpoints/ESTADO_DE_LA_SESION.md`, `docs/MEMORIA_DEL_PROYECTO.md`.

El archivo original cerraba con esta línea suelta, conservada tal cual: `git rm -r --cached node_modules`.
