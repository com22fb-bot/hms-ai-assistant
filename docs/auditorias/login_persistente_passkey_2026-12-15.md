# Login: sesión persistente en la app instalada + huella o cara en la web — 15-dic-2026

Para: LSCA Héctor M. Salcido Roacho · Fecha: 15-dic-2026 (hora CDMX)
Estado: LISTO PARA REVISIÓN (sin fusionar, sin desplegar, migración sin aplicar)

## Decisión que implementa (Héctor, 15-dic-2026 3:50 p. m. CDMX)

- **App instalada** (PWA, Android TWA, Microsoft Store, iPhone): abre directo, sin pedir entrar otra vez. El registro y la verificación por correo son solo la primera vez. La sesión solo termina si la persona cierra sesión, si el servidor la revoca o si es un equipo nuevo.
- **Web**: huella o cara (passkey) como opción principal y el código por correo (#244) como respaldo. Google, Microsoft y Apple (9.14) NO entran aquí.

## Diseño encontrado (antes de este cambio)

- Supabase Auth en el navegador (persistSession y autoRefreshToken activos; sesión en localStorage). La sesión del backend es el JWT de Supabase (sin cookies propias).
- No hay cierre por inactividad ni límite de duración de sesión: en auth.sessions, not_after está vacío y no hay timebox configurado.
- Causa de los cierres de sesión: al abrir, la app valida con getUser(). Si fallaba por la red (sin internet, Supabase lento), la app llamaba signOut() **global**: cerraba la sesión en ese equipo **y en todos los demás**. «Cerrar sesión» también era global.
- Passkeys: no existían. Solo había un comentario en 0001_foundation_identity.sql (registered_devices.public_key). Las tablas auth.webauthn_* de Supabase son para MFA (segundo factor), no para entrar sin contraseña.

## Qué cambia

### A) Sesión persistente (frontend: hooks/useAppAuth.ts, lib/sessionPersistence.ts)
- Una falla de **red** al validar ya no cierra la sesión: se usa la guardada en el equipo y se vuelve a validar al regresar el internet (evento online).
- Solo un **rechazo real** del servidor (sesión revocada, usuario borrado, refresh token inválido) limpia la sesión, y solo en ese equipo (scope local).
- «Cerrar sesión» cierra solo ese equipo.
- Sin cierre por inactividad (no se agregó ninguno).
- Interruptor: LOGIN_PERSISTENT_INSTALLED_ENABLED (Railway, por defecto true). El frontend lo lee en GET /auth/login/features y lo guarda para la siguiente apertura (funciona sin internet). En false, vuelve al comportamiento anterior.

### B) Huella o cara (passkeys / WebAuthn)
- Backend: app/services/login_passkey.py + app/api/login_passkey.py con py_webauthn 3.0.1.
  - Públicas: GET /auth/login/features, POST /auth/login/passkey/options, POST /auth/login/passkey/verify.
  - Con sesión Donexto: GET /identity/passkey/status, POST /identity/passkey/register/options, POST /identity/passkey/register/verify.
  - Passkey descubrible (no pide correo), verificación de usuario obligatoria (huella/cara/PIN del equipo), RP ID app.donexto.com, origen https://app.donexto.com.
  - Retos de un solo uso, 5 minutos, solo se guarda su SHA-256. Se guarda solo la llave pública.
  - Al entrar abre la misma sesión que el código por correo (_mint_session_from_link). No lee, no reconecta y no toca el buzón.
- Frontend: botón «Entrar con huella o cara» arriba del correo en la pantalla de entrada (solo si el navegador lo soporta y el interruptor está encendido). Después de entrar, en el navegador (no en la app instalada), un aviso único «Activar huella o cara» con «Ahora no»; una vez descartado o activado no vuelve a salir en ese equipo.
- Interruptor: LOGIN_PASSKEY_ENABLED (Railway, por defecto true). Si la migración no está aplicada, el flujo queda apagado solo.

### Migración (NO aplicada)
- supabase/migrations/20261215_002_login_passkeys.sql: tablas nuevas public.login_passkeys y public.login_passkey_challenges, RLS activo, sin acceso para anon/authenticated (solo service role). Aditiva: no toca tablas existentes.
- Reversión: supabase/rollbacks/20261215_002_login_passkeys_rollback.sql (apagar LOGIN_PASSKEY_ENABLED antes).

## Pruebas

- Backend: tests/test_login_passkey.py (25 pruebas). Usa un autenticador de software con llave P-256 real, así que la verificación criptográfica es la de producción: registro y entrada correctos, reto de un solo uso, reto vencido, origen falso, firma de otra llave, userHandle de otro usuario, passkey desconocida o revocada, reto de registro usado para entrar, interruptores, tabla ausente, rutas públicas y protegidas, montaje en main.py.
- Suite completa del backend: 1546 passed, 50 skipped, 7 xfailed.
- Frontend: lib/sessionPersistence.test.ts y lib/passkey.test.ts (19 pruebas): falla de red vs rechazo real, interruptor, detección de app instalada, lectura de la sesión guardada sin red, conversión base64url/opciones WebAuthn, aviso único y «Ahora no».
- Las 237 pruebas del frontend de CI pasan; tsc, eslint y next build pasan.

## Riesgos y límites

- Passkeys dentro de apps empaquetadas de iPhone (WKWebView) necesitan «associated domains»; no se necesitan ahí porque la app instalada ya abre sin pedir nada.
- Con la sesión persistente, un teléfono perdido sigue con sesión hasta que se revoque desde el servidor (Supabase: cerrar sesiones del usuario). Se recomienda a futuro un botón «Cerrar sesión en todos los equipos».
- La sesión que se usa sin internet no se puede validar hasta que regrese la red; si el servidor la revocó, se cierra en cuanto vuelve la conexión.
- La migración no se probó contra una base real (no se aplicó por regla); el backend se apaga solo si falta.

## Cómo apagar sin desplegar

- LOGIN_PASSKEY_ENABLED=false en Railway: desaparece el botón y el aviso; las rutas responden 503.
- LOGIN_PERSISTENT_INSTALLED_ENABLED=false en Railway: en la siguiente apertura vuelve el comportamiento anterior.
