# Migración admin_purge_keeps_admin_email — registro posterior (15 dic 2026)

Para: LSCA Héctor M. Salcido Roacho
Fecha: 15 de diciembre de 2026, hora del centro de México.

## Alcance

Dejar bajo control de versiones la migración `admin_purge_keeps_admin_email`, versión `20261210145748`, que se aplicó directamente en producción (Supabase `tgirnpystoydvbxlvlzz`) el 10 de diciembre de 2026 a las 8:57 a. m. (hora CDMX) y cuyo SQL no estaba en el repositorio.

Solo se leyó la base. No se ejecutó, aplicó ni modificó nada en producción. No hubo despliegue ni cambio de banderas.

## Qué hace

Guarda los correos de administrador en la tabla nueva `public.admin_emails`. Un trigger sobre `auth.users` (`trg_donexto_grant_admin_email`, función `donexto_grant_admin_email()`) vuelve a dar permisos de administrador, en `admin_allowlist`, a quien se registra con uno de esos correos. Además redefine `admin_purge_user(uuid)`: ya no rechaza borrar a un administrador y excluye `admin_emails` de los borrados. Así, si se borra a un administrador desde /admin, su correo sigue registrado como administrador cuando vuelve a entrar.

## Evidencia

Lectura de solo lectura (`read_only: true`) de `supabase_migrations.schema_migrations`.

| Comprobación | Resultado |
|---|---|
| Sentencia registrada, versión `20261210145748` | 1 sentencia, 6403 caracteres, md5 `c67e1bb7b42214947115471363d4c943` |
| Cuerpo del archivo `supabase/migrations/20261210145748_admin_purge_keeps_admin_email.sql` (sin el encabezado de comentarios) | md5 `c67e1bb7b42214947115471363d4c943`: idéntico |
| Cuerpo de `public.admin_purge_user(uuid)` en producción (`pg_get_functiondef`, md5 de la definición `22c5958962a42f3cfba478f24d475989`) contra el de la migración | idéntico, md5 del cuerpo `de8bd68dd3ae547400791e30ff7fbfbf` |
| Cuerpo de `public.donexto_grant_admin_email()` en producción (md5 de la definición `af0e8a57761444ffe97d3df004dde407`) contra el de la migración | idéntico, md5 del cuerpo `9cd103f6d141372187c372e1e7498a6c` |
| Trigger `trg_donexto_grant_admin_email` | `AFTER INSERT ON auth.users FOR EACH ROW`, md5 `1256aa396c318d5b8f345ab89b6a78e4` |
| Tabla `public.admin_emails` | existe; RLS activado; permisos solo para `postgres` y `service_role`; columnas `email text` y `created_at timestamptz`; 2 filas |
| Permisos de las dos funciones | solo `postgres` y `service_role` |

La definición anterior de `admin_purge_user` es la de la migración `20261022_001_admin_purge_user_test_accounts` (versión `20261023010758`). Es la última registrada antes del 10 de diciembre que define esa función, y coincide con el archivo del repositorio. Frente a ella, la nueva quita el rechazo «no se borra a un administrador», agrega `admin_emails` a las tablas excluidas y elimina tres comentarios.

## Decisión

El SQL aplicado inserta dos correos personales del dueño en `admin_emails`. El 15 de diciembre de 2026 el dueño decidió guardarlo en el repositorio tal cual, con esos correos, como excepción solo para este archivo. Este informe no los reproduce.

## Rollback

`supabase/rollbacks/20261210145748_admin_purge_keeps_admin_email_rollback.sql`, reconstruido desde la definición anterior y marcado como NO EJECUTADO. No borra `admin_emails`.

## Hallazgos

1. El archivo del repositorio coincide exactamente con la sentencia registrada en producción.
2. Los objetos actuales de producción coinciden con lo que crea o cambia la migración; nadie la modificó después.
3. El nombre del archivo conserva la versión `20261210145748` para poder rastrearla, aunque la convención reciente usa `AAAAMMDD_NNN`.
4. Limitación: la comparación se hizo con lecturas del catálogo; no se ejecutó la migración en ninguna base de prueba.
