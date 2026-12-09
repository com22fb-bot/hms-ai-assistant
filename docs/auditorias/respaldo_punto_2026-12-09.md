# Punto de restauración — 9 dic 2026

## Paquete vigente (21:11 UTC) — usar este

Cierra R1, R2 y R3. No se escribió en la base, no se cambió ninguna bandera y no se redesplegó la app.

| Qué | Valor |
|---|---|
| Objeto | `weekly/donexto-weekly-20261209T211147Z-r48406223052-a1.tar.gpg` |
| Corrida | [48406223052](https://github.com/com22fb-bot/hms-ai-assistant/actions/runs/48406223052), success a las 21:12:33 UTC |
| sha256 del archivo cifrado | `c700c8345cc437231d76729c6d2aacbcf627e25a6642e37752ec247896186d0a` |
| Tamaño | 35 535 521 bytes |
| Código | `main` = `5f3b7bd5dbdfb17601538f49272d00e434d03598` |
| Auth | `management_config=sí`, 8 campos tachados, 26 proveedores externos, `validate` sin errores |
| Bitácora | `gh-run-48406223052`, «Respaldo semanal: ok», verificado |

`db.dump` de este paquete pasó `pg_restore -l` y el `SHA256SUMS` al volver a bajar el archivo. Es el volcado fresco anterior a cualquier migración (R3).

Volcado suelto del mismo día, para restaurar sin abrir el semanal: `db/donexto-db-20261209T090045Z-r48266274726-a1.dump.gpg`, 6 170 347 bytes, sha256 `e9643d3dff314c88ed67d62a5b8aa1633fea45a46ec9cc3fb7cb9aaba14b51f6`. Corrida [48266274726](https://github.com/com22fb-bot/hms-ai-assistant/actions/runs/48266274726). El hash en R2, releído a las 21:16 UTC, coincide con el del log. La corrida de las 12:11 se saltó el volcado porque el cron de las 09:00 ya había corrido.

Retención, releída el 9-dic en el bucket `donexto-backups`: `delete-30d-db`, `delete-30d-logs` y `delete-30d-storage` a 30 días; `delete-90d-weekly` a 90 días. Las cuatro activas. 82 objetos, ninguno fuera de esos prefijos.

La corrida 48405549883 (21:07 UTC) falló al bajar el Worker (HTTP 500 de Cloudflare) y no subió objeto. El reintento de las 21:11 es el que vale.

## Foto de las 20:37 UTC — no es el paquete vigente

Foto tomada antes de configurar `SUPABASE_ACCESS_TOKEN`. Sigue en el bucket. No trae `management_config`.

Hora del objeto: **2026-12-09 20:37:37 UTC** (14:37, hora del centro de México).
Corrida: [Donexto backup weekly, origen manual](https://github.com/com22fb-bot/hms-ai-assistant/actions/runs/48399751363) (`48399751363`), conclusión **success** a las 20:38:37 UTC.
Bitácora de admin: evento `gh-run-48399751363`, título «Respaldo semanal: ok», estado resuelto, verificado.

## Dónde está

| Qué | Valor |
|---|---|
| Objeto | `weekly/donexto-weekly-20261209T203737Z-r48399751363-a1.tar.gpg` |
| Bucket | `donexto-backups` (privado, AES256) |
| sha256 del archivo cifrado | `1bfb2c8dbc740a0a10843bc552fa7286f124018245699ed12a850680932ed21c` |
| Tamaño | 35 532 605 bytes (33.9 MB) |
| Retención | prefijo `weekly/`, 90 días |
| Código empaquetado | `main` = `5f3b7bd5dbdfb17601538f49272d00e434d03598` |

## Qué incluye el paquete

El flujo semanal lo armó y, al terminar, lo volvió a bajar, comprobó el sha256, lo descifró y validó las sumas internas.

- `db.dump`: `pg_dump -Fc` de Postgres 17. `pg_restore -l` terminó sin error (el archivo es un dump válido; no se restauró sobre otra base).
- `auth_data.dump`: datos del esquema `auth` (usuarios). Sin contraseñas de roles.
- `roles.sql`: roles, sin contraseñas. Si `pg_dumpall` no puede, el archivo dice «roles: no disponible».
- `repo.bundle`: todas las ramas y tags. `git bundle verify` en orden. `repo main OK 5f3b7bd5dbdfb17601538f49272d00e434d03598`.
- `storage.tar`: 0 objetos. Verificación en origen y otra vez tras descifrar.
- `auth_config.json`: ajustes públicos de Auth (26 proveedores externos). **`management_config=no` en este paquete**: a las 20:37 el secreto `SUPABASE_ACCESS_TOKEN` todavía no estaba. La configuración administrativa no está aquí. El paquete de las 21:11, arriba, sí la trae.
- `worker.multipart` y `worker_settings.json`: el Worker `donexto-app` que sirve `app.donexto.com`. El flujo aborta si el archivo del Worker llega vacío; llegó y el job cerró en verde.
- `rulesets.json`, `zone_settings.json`, `dns.bind`: zona `donexto.com` (ahí están `www` y `/admin`).
- `env_names_inventory.txt`: solo dice que los secretos viven en GitHub Actions (sincronizados desde Doppler `donexto/prd`). No hay valores.

## Qué estaba publicado en ese minuto

| Superficie | Evidencia a las 20:40 UTC |
|---|---|
| API `https://api.donexto.com/health` | HTTP 200, `commit` `5f3b7bd`, `version` `0.4.6`, `data_mutations_enabled` false, `data_mode` `inventory_read_only` |
| Railway | proyecto `grand-nourishment`, servicio `hms-ai-assistant`, deployment `c7eecd0f-8352-4867-84e3-57cc0d0d7c8f`, SUCCESS, commit `5f3b7bd`, creado 2026-12-09 03:38:53 UTC |
| `www.donexto.com`, `www.donexto.com/admin`, `app.donexto.com` | Desde esta revisión, Cloudflare responde 403 `cf-mitigated: challenge` (Bot Fight, el mismo caso ya anotado en P6). `donexto.com` responde 301 hacia `www`. El HTML publicado va dentro de `worker.multipart` y del DNS del paquete, no en este archivo. |

## Qué no es este punto

- No es una restauración ensayada sobre un Postgres aparte. El ensayo mensual descrito al final de `backup-weekly.yml` (`restore-test.yml`) no forma parte de esta corrida.
- No se volvió a publicar el Worker ni el backend a partir del paquete.
- No incluye secretos de OAuth, SMTP, JWT ni el vault de Supabase. Esos siguen en Doppler y en el panel.
- No incluye la configuración administrativa de Auth. Ese hueco se cerró en el paquete de las 21:11.

## Cómo volver a las 20:37

Para volver al minuto con Auth administrativo incluido, usa el paquete de las 21:11 (tabla de arriba) y los mismos pasos, cambiando el nombre y el sha256. Los pasos de abajo son solo para la foto de las 20:37.

No se ejecuta sobre producción. La frase de paso es `BACKUP_PASSPHRASE` en Doppler `donexto/prd` / secreto de Actions. Procedimiento: `docs/ops/RESPALDO_INTEGRAL.md` y `docs/ops/RECUPERACION_BD.md`.

1. Bajar `weekly/donexto-weekly-20261209T203737Z-r48399751363-a1.tar.gpg` y comprobar el sha256 de arriba.
2. Descifrar y comprobar `SHA256SUMS`.
3. Código: `git clone repo.bundle` y confirmar que `refs/remotes/origin/main` es `5f3b7bd5dbdfb17601538f49272d00e434d03598`.
4. App y DNS: el Worker y `dns.bind` de este paquete son la copia de `app.donexto.com` y de la zona. Publicarlos otra vez requiere autorización aparte.
5. Base: `pg_restore` en un Postgres 17 que no sea el proyecto `tgirnpystoydvbxlvlzz`. Los errores esperados son los de `supabase_vault`.
6. Backend en Railway: el deployment de ese minuto es `c7eecd0f-8352-4867-84e3-57cc0d0d7c8f`. Railway permite volver a desplegarlo. También requiere autorización.

Este documento es posterior al paquete. El paquete congela `5f3b7bd`. Un commit solo de documentación no redespliega el Worker (`deploy-donexto.yml` mira `frontend/**`). Railway sí puede reconstruir el backend si está enganchado a cada push de `main`; el código de la app no cambia.
