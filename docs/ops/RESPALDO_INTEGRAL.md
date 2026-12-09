# Respaldo integral (BD + Storage + Auth + Git + infraestructura)

Actualizado: 9-dic-2026, 21:20 UTC. Horarios sin cambios: diario y semanal (domingo) a las 03:00 CDMX

Punto de restauración vigente: `weekly/donexto-weekly-20261209T211147Z-r48406223052-a1.tar.gpg` (corrida [48406223052](https://github.com/com22fb-bot/hms-ai-assistant/actions/runs/48406223052), sha256 `c700c8345cc437231d76729c6d2aacbcf627e25a6642e37752ec247896186d0a`, 35 535 521 bytes, `main` `5f3b7bd`). Trae `management_config=sí`. Evidencia: `docs/auditorias/respaldo_punto_2026-12-09.md`.

La foto de las 20:37 UTC (`weekly/donexto-weekly-20261209T203737Z-r48399751363-a1.tar.gpg`) sigue en el bucket. No trae la configuración administrativa de Auth.
(Worker `donexto-backup-cron`, 09:00 UTC) con red de seguridad de GitHub a las 06:00 CDMX.

## Qué se respalda y dónde (bucket privado R2 `donexto-backups`, AES256 con `BACKUP_PASSPHRASE`)

| Componente | Frecuencia | Objeto R2 | Verificación al subir |
|---|---|---|---|
| Base de datos (pg_dump -Fc) | diario | `db/donexto-db-<TS>-r<run>-a<n>.dump.gpg` | sha256 en metadata |
| Storage: archivos reales + `manifest.json` (bucket, path, tamaño, sha256, content-type, metadatos) | diario | `storage/donexto-storage-<TS>-r<run>-a<n>.tar.gpg` | baja, sha256, descifra y recalcula el sha256 de cada objeto |
| Semanal: `db.dump`, `auth_data.dump`, `roles.sql`, `repo.bundle` (+ `repo_main_sha.txt`), `storage.tar`, `auth_config.json`, worker, rulesets, zona, DNS | domingo | `weekly/donexto-weekly-<TS>-r<run>-a<n>.tar.gpg` | baja, sha256, descifra, `SHA256SUMS`, valida Storage/Auth/bundle |

Nombres únicos por corrida: nunca se sobrescribe un respaldo.

**Retención R2 (actualizada el 30-nov-2026).** Hasta esa fecha había una sola regla, `delete-30d` sobre todo el bucket (`prefix=""`). Ahora hay una regla por prefijo:

| Prefijo | Regla | Retención |
|---|---|---|
| `db/` | `delete-30d-db` | 30 días |
| `logs/` | `delete-30d-logs` | 30 días |
| `storage/` | `delete-30d-storage` | 30 días |
| `weekly/` | `delete-90d-weekly` | **90 días** |

- La regla global se reemplazó por reglas por prefijo para que `weekly/` no caducara a los 30 días. Se aplicó con la API de Cloudflare, porque la API S3 devolvió Access Denied.
- La configuración se confirmó con el GET posterior reportado el 30-nov-2026, y otra vez el 9-dic-2026 (GET de las cuatro reglas, todas `enabled`). `maxAge` 2 592 000 s en `db/`, `logs/` y `storage/`; 7 776 000 s en `weekly/`. No hay regla global.
- El 30-nov no se modificaron ni borraron objetos: 69 antes y 69 después. El 9-dic el bucket tenía 82 objetos y ninguno fuera de esos cuatro prefijos. El `db/` más viejo es del 10-nov y el `logs/` más viejo ya cumplió 30 días: la regla puede borrarlos en la siguiente pasada.
- Evidencia del 30-nov, fuera del repo: `/workspace/auditorias/evidencia/retencion_90d_2026-11-30/` en la máquina de trabajo del ejecutor.
- Los objetos de un prefijo nuevo, o sin prefijo, no tendrían regla de caducidad hasta añadirla. El 9-dic no había ninguno.
- **Auth administrativo: cerrado el 9-dic-2026.** `SUPABASE_ACCESS_TOKEN` está en el secreto de Actions. La corrida 48406223052 escribió `management_config=sí` y tachó 8 campos. La corrida de las 21:07 (48405549883) falló en Cloudflare antes de subir; no dejó objeto.
Storage funciona con 0 buckets/objetos (manifiesto vacío y válido). `content_sha256` del manifiesto es igual
entre corridas si Storage no cambió (idempotente).

## Configuración de Auth (`auth_config.json`)
- `public_settings`: `GET /auth/v1/settings` (proveedores habilitados, registro, autoconfirmación, SAML, passkeys).
- `management_config`: `GET https://api.supabase.com/v1/projects/{ref}/config/auth` con el
  secreto `SUPABASE_ACCESS_TOKEN`. Desde el 9-dic-2026 el secreto está configurado y el paquete vigente lo incluye. Si faltara, el campo quedaría `null` con el motivo.
- Todo campo secreto (SMTP, secretos OAuth, hooks, captcha, SMS, claves) se reemplaza por `[REDACTED]`;
  `validate` falla si queda alguno.

## No se respalda automáticamente (procedimiento separado)
- Secretos de clientes OAuth, SMTP, hooks y firma JWT → Doppler `donexto/prd` / panel de Supabase.
- `supabase_vault` (vault.secrets) → cifrado con la clave raíz del proyecto; no portable.
- Claves API del proyecto → un proyecto nuevo emite las suyas.
- La configuración administrativa de Auth (site URL, redirects, plantillas, límites) sí entra en el semanal, con los secretos tachados. Los valores secretos en claro no viajan en el paquete.

## Restauración aislada (nunca en producción)
```bash
gpg -d donexto-storage-<TS>.tar.gpg | tar -xf -           # → storage/
python3 scripts/backup_storage.py verify storage
python3 scripts/backup_storage.py restore storage --to-dir /tmp/storage_restaurado
RESTORE_STORAGE_KEY=... python3 scripts/backup_storage.py restore storage --to-url https://<proyecto-aislado>.supabase.co
#   (se niega si el destino es el proyecto de producción)
python3 scripts/backup_auth_config.py validate auth_config.json
git clone repo.bundle repo && git -C repo rev-parse origin/main   # = repo_main_sha.txt
```
BD: ver `docs/ops/RECUPERACION_BD.md` (PG17 efímero, `pg_restore --no-owner --no-privileges`;
los únicos errores esperados son de `supabase_vault`).
