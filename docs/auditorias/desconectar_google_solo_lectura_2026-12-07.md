# Desbloquear solo "Desconectar Google" en modo solo lectura

**Para:** LSCA Héctor M. Salcido Roacho
**Fecha:** 7-dic-2026 (decisión 9:07 p. m. CDMX)
**Rama:** fix/desconectar-google-solo-lectura (base origin/main d464ace)

## Decisión
Héctor eligió la opción 2: desbloquear SOLO `POST /auth/google/disconnect`. No se cambia
`HMS_DATA_MUTATIONS_ENABLED` (sigue false en producción), ni variables de Railway/Doppler,
ni flags; R1 sigue bloqueado; el resto de rutas protegidas siguen devolviendo 423.

## Cambio
- `backend/app/api/auth.py`: se quita `require_data_mutations_enabled("google_disconnect")`.
- Protección añadida: si el buzón activo del workspace no es `provider="google"`
  (Yahoo, iCloud, Gmail por contraseña de app, Microsoft), el endpoint no lo toca.
  Antes, con las mutaciones encendidas, habría desconectado cualquier buzón activo.

## Qué borra exactamente la desconexión
`oauth_storage.disconnect_account(account_id, delete_credentials=True)`:
1. Borra las filas de `oauth_credentials` de esa cuenta (tokens OAuth de Google guardados por Donexto).
2. Pone `communication_accounts.status = "disconnected"` en esa cuenta.
No borra la fila del buzón, ni correos, ni casos. No llama a la revocación en Google
(el permiso sigue visible en la cuenta Google del usuario hasta que él lo quite allí).

## Autorrevisión adversarial
| Caso | Resultado |
|---|---|
| Sin sesión / token falso | Middleware de identidad protege `/auth/google/disconnect` → 401; sin escritura |
| Usuario ajeno / workspace ajeno | El buzón sale de `context.google_account` (workspace resuelto por membresía); `x-hms-workspace-id` ajeno → 403 |
| Parámetro de cuenta en la petición | No existe; el endpoint no acepta account_id |
| Buzón activo de otro proveedor | No se toca (nuevo) |
| Otras rutas protegidas | Siguen 423: /gmail/sync, /gmail/sync-all, /gmail/sync-jobs, /gmail/sync-jobs/{id}/resume, /cases/process (R1), PATCH /cases/{id}, /ai/analyze-pending |

## Pruebas
`backend/tests/test_desconectar_google_solo_lectura.py` (6 pruebas):
- En la base (sin el cambio) fallan 4; con el cambio pasan las 6.
- Suite completa: 1488 pasan; 2 fallos de `test_microsoft_oauth` preexistentes (también en main, entorno local).

## Limitaciones
- El frontend actual no tiene un botón conectado a este endpoint: `disconnectGoogle` en
  `hooks/useConnection.ts` y `ConnectionCard` no se usan en ninguna pantalla. Se desbloquea el
  endpoint; añadir el botón visible requiere un cambio de UI aparte.
