# Quitar los controles de desconexión de buzones (propuesta, SIN fusionar)

**Para:** LSCA Héctor M. Salcido Roacho
**Fecha:** 7-dic-2026 (decisión 9:39 p. m. CDMX; regla nueva: confirmar antes de aplicar)
**Rama:** feat/quitar-desconectar-buzones (base origin/main e53e225)
**Estado:** LISTO PARA REVISIÓN — no fusionado ni desplegado, esperando confirmación de Héctor.

## Qué cambia para el usuario
- Desaparece el botón "Desconectar Google" de Configuración › Correo y su aviso de confirmación (PR #235).
- Se eliminan componentes sin uso que solo servían para desconectar: `hooks/useConnection.ts`, `components/dashboard/ConnectionCard.tsx`.
- Textos de Yahoo e iCloud que decían "…y desconectar el buzón aquí" ahora dicen "Si algún día quieres quitarle el acceso a Donexto, puedes revocar la contraseña de app en Yahoo/Apple" (5 idiomas).
- "Conectar buzón" se mantiene.
- La ayuda "Pregunta a Donexto" conserva la entrada "Desconectar tu correo", que explica cómo revocar el permiso desde Google/Microsoft o borrar la contraseña de app; no es un botón de la app.

## Backend
- `POST /auth/google/disconnect`, `/auth/yahoo/disconnect`, `/auth/gmail-imap/disconnect`, `/auth/icloud/disconnect`
  responden **410** siempre, sin importar `HMS_DATA_MUTATIONS_ENABLED`, y no escriben nada.
- No se borran datos ni se tocan variables/flags.
- La sustitución interna al conectar otro proveedor en el mismo workspace (marca "inactive" a los otros) no se tocó.

## Buzón mostrado y sesión
- El backend resuelve el workspace por la membresía del usuario autenticado (`identity._resolve_workspace`) y toma su buzón activo (`_active_mailbox`).
- El frontend consulta `/auth/google/status` con el token de la sesión y al cerrar sesión vuelve a la pantalla de acceso.
- Datos (solo lectura): 2 perfiles, cada uno con 1 workspace y 1 buzón activo (gmail_imap, yahoo).
- Conclusión: el buzón mostrado sigue a la sesión; no hace falta cambio.

## Pruebas
- `backend/tests/test_quitar_desconectar_buzones.py` (4 pruebas, 8 subcasos): 410 en los 4 endpoints con flag false/true y sin escrituras; ningún control de desconexión en fuentes de la UI; archivos eliminados; "Conectar buzón" presente.
  En main fallan; con el cambio pasan.
- Se elimina `test_desconectar_google_solo_lectura.py` (probaba lo contrario) y se ajusta `test_icloud_imap::test_disconnect_deletes_credentials` a 410 sin borrar.
- Backend: 1486 pasan; 2 fallos microsoft_oauth preexistentes. Frontend: 318 pruebas, tsc y build OK.
