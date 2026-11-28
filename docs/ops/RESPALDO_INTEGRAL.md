# Respaldo integral (BD + Storage + Auth + Git + infraestructura)

Actualizado: 28-nov-2026. Horarios sin cambios: diario y semanal (domingo) a las 03:00 CDMX
(Worker `donexto-backup-cron`, 09:00 UTC) con red de seguridad de GitHub a las 06:00 CDMX.

## Qué se respalda y dónde (bucket privado R2 `donexto-backups`, AES256 con `BACKUP_PASSPHRASE`)

| Componente | Frecuencia | Objeto R2 | Verificación al subir |
|---|---|---|---|
| Base de datos (pg_dump -Fc) | diario | `db/donexto-db-<TS>-r<run>-a<n>.dump.gpg` | sha256 en metadata |
| Storage: archivos reales + `manifest.json` (bucket, path, tamaño, sha256, content-type, metadatos) | diario | `storage/donexto-storage-<TS>-r<run>-a<n>.tar.gpg` | baja, sha256, descifra y recalcula el sha256 de cada objeto |
| Semanal: `db.dump`, `auth_data.dump`, `roles.sql`, `repo.bundle` (+ `repo_main_sha.txt`), `storage.tar`, `auth_config.json`, worker, rulesets, zona, DNS | domingo | `weekly/donexto-weekly-<TS>-r<run>-a<n>.tar.gpg` | baja, sha256, descifra, `SHA256SUMS`, valida Storage/Auth/bundle |

Nombres únicos por corrida: nunca se sobrescribe un respaldo. Retención: regla R2 `delete-30d` (todo el bucket).
Storage funciona con 0 buckets/objetos (manifiesto vacío y válido). `content_sha256` del manifiesto es igual
entre corridas si Storage no cambió (idempotente).

## Configuración de Auth (`auth_config.json`)
- `public_settings`: `GET /auth/v1/settings` (proveedores habilitados, registro, autoconfirmación, SAML, passkeys).
- `management_config`: `GET https://api.supabase.com/v1/projects/{ref}/config/auth`, **solo si** existe el
  secreto `SUPABASE_ACCESS_TOKEN` (token de administración de Supabase). Sin él queda `null` con el motivo.
- Todo campo secreto (SMTP, secretos OAuth, hooks, captcha, SMS, claves) se reemplaza por `[REDACTED]`;
  `validate` falla si queda alguno.

## No se respalda automáticamente (procedimiento separado)
- Secretos de clientes OAuth, SMTP, hooks y firma JWT → Doppler `donexto/prd` / panel de Supabase.
- `supabase_vault` (vault.secrets) → cifrado con la clave raíz del proyecto; no portable.
- Claves API del proyecto → un proyecto nuevo emite las suyas.
- Config completa de Auth (site_url, redirect URLs, plantillas, rate limits) mientras no exista `SUPABASE_ACCESS_TOKEN`.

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
