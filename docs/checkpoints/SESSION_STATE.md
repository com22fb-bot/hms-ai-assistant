# ESTADO DE LA SESIÓN

## Checkpoint

CP-2026-12-09-002

---

## Fecha

9 de diciembre de 2026, 21:20 UTC (15:20, hora del centro de México).

---

## Rama de trabajo

`main`, código publicado `5f3b7bd5dbdfb17601538f49272d00e434d03598`. Este archivo es posterior a ese commit: solo documenta. No cambia la app.

---

## Estado del repositorio

- Producción: API `https://api.donexto.com/health` en `0.4.6`, commit `5f3b7bd`, `data_mutations_enabled` false, `data_mode` `inventory_read_only` (lectura de las 20:40 UTC).
- Railway: proyecto `grand-nourishment`, servicio `hms-ai-assistant`, deployment `c7eecd0f-8352-4867-84e3-57cc0d0d7c8f`, SUCCESS, creado 2026-12-09 03:38:53 UTC.
- App: Worker `donexto-app` (`app.donexto.com`). Zona `donexto.com` (`www` y `/admin`).
- Base: Supabase `tgirnpystoydvbxlvlzz`. Mutaciones de datos apagadas. `BRAIN_V1` no se enciende en esta pasada.

---

## Qué se cerró hoy (respaldos)

Detalle y hashes: `docs/auditorias/respaldo_punto_2026-12-09.md` y `docs/ops/RESPALDO_INTEGRAL.md`.

1. **R1.** El secreto `SUPABASE_ACCESS_TOKEN` ya está en Actions. La corrida [48406223052](https://github.com/com22fb-bot/hms-ai-assistant/actions/runs/48406223052) guardó `management_config=sí` (8 campos secretos tachados). Objeto `weekly/donexto-weekly-20261209T211147Z-r48406223052-a1.tar.gpg`, sha256 `c700c8345cc437231d76729c6d2aacbcf627e25a6642e37752ec247896186d0a`, 35 535 521 bytes. Es el paquete vigente para restaurar.
2. **R2.** Reglas vivas de `donexto-backups`, leídas el 9-dic-2026: `db/`, `logs/` y `storage/` a 30 días; `weekly/` a 90 días. Las cuatro activas. 82 objetos, todos dentro de esos prefijos.
3. **R3.** Volcado suelto de hoy: `db/donexto-db-20261209T090045Z-r48266274726-a1.dump.gpg`, 6 170 347 bytes, sha256 `e9643d3dff314c88ed67d62a5b8aa1633fea45a46ec9cc3fb7cb9aaba14b51f6` (el de R2 coincide con el del log). El `db.dump` más reciente, con `pg_restore -l`, va dentro del paquete de las 21:11. No se aplicó ninguna migración en esta pasada.

La foto de las 20:37 (`48399751363`) sigue en el bucket. No trae la configuración administrativa de Auth. No es el paquete vigente.

---

## Índice

`docs/auditorias/INDICE.md` quedó alineado con GitHub y con la base:

- PR #227 (compuerta de exclusiones) fusionado el 8-dic-2026, merge `4d8baa83`.
- PR #228 (contactos P2) fusionado el 8-dic-2026, merge `b4a72706`.
- Migración `20261127_001_contacts_v1_identity` aplicada (versión `20261208014936`). `CONTACTS_V1_ENABLED` sigue en su defecto `false`; el valor de producción no se releyó.

---

## S1 y S1b aplicados

- S1. Migración `revoke_anon_authenticated_motor_tables` (`20261209213131`), 21:31 UTC. `anon` y `authenticated` ya no tienen permiso sobre las 8 tablas del motor.
- S1b. Migración `revoke_truncate_remaining_public_tables` (`20261209213747`), 21:37 UTC. `anon` perdió el acceso a las otras 14. `authenticated` ya no puede vaciar ninguna tabla de `public`. Conserva leer y escribir donde ya había regla, incluido `profiles` y `admin_events`. `service_role` no se tocó.

Informe: `docs/auditorias/seguridad_superficie_2026-12-09.md`.

## Próximo paso

S2. La API pública ya no escribe `case_messages` ni `intelligent_cases`. Falta leer el camino del servidor, que usa `service_role`, antes de cambiar código.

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
