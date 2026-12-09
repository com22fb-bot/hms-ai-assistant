# Auditoría — App instalable (PWA) de app.donexto.com

**Para:** LSCA Héctor M. Salcido Roacho
**Fecha y hora:** 8-dic-2026, 2:55 p. m. (hora CDMX)
**Base:** `main` @ `0d1ca26` (PR #238 ya publicado) · **Rama:** `feat/pwa-instalable`
**Estado:** LISTO PARA REVISIÓN — **NO fusionado, NO publicado.** Héctor debe confirmar antes de fusionar (una sola vez, con botón).

## 1. Alcance

Hacer que Donexto se pueda instalar como app (celular y computadora) desde el navegador, sin tiendas de apps.
Todo es del frontend (`frontend/`). **No se toca** backend, motor de casos, modo solo lectura, datos, migraciones, R1/EVAL-01, BRAIN_V1, `_recover_recent_unprocessed` ni los buzones originales. No hay secretos en el repositorio ni en este informe.

## 2. Qué incluye

| Pieza | Archivo(s) | Detalle |
|---|---|---|
| Service worker | `public/sw.js` | Solo guarda la "cáscara" estática (`/_next/static/*` con hash, íconos, marca, manifest) y `offline.html`. HTML: **red primero**, sin guardar nada; sin conexión muestra "Sin conexión". `skipWaiting` + `clients.claim`; al activarse borra toda caché `donexto-*` que no sea la versión actual (`donexto-shell-v1`). |
| Lo que NUNCA toca | `public/sw.js` | `/api/*`, `/auth/*`, `/admin/*`, `/_next/data/*`, peticiones RSC/prefetch, otros dominios (api.donexto.com, Supabase, Google…), todo lo que no sea GET, peticiones con `Authorization`, y ningún HTML visitado. |
| Página sin conexión | `public/offline.html` | En español, con botón "Reintentar". |
| Registro | `components/pwa/PwaRegister.tsx`, `lib/nucleo/pwaRegister.ts` | Registra `/sw.js` (alcance `/`) solo en producción y contexto seguro; revisa si hay versión nueva cada vez que se vuelve a la pestaña. |
| Compatibilidad con notificaciones | `public/hms-sw.js`, `lib/nucleo/pushClient.ts`, `components/PushNotificationsPanel.tsx` | Había un service worker solo de notificaciones (`/hms-sw.js`) con el mismo alcance `/`. Para no tener dos que se pisen, ahora hay uno solo (`/sw.js`); `hms-sw.js` queda como `importScripts("/sw.js")` para los dispositivos que ya lo registraron. Los manejadores `push`/`notificationclick` se conservaron tal cual (solo cambió el ícono). |
| Íconos | `public/icons/` | `icon-192.png`, `icon-512.png` (any), `icon-maskable-192/512.png` (con margen de seguridad y bordes difuminados) y `apple-touch-icon-180.png`; generados desde `brand/donexto-3d-2026.png` (recorte sin la leyenda de derechos). Son PNG reales: el original `.png` era en realidad JPEG. |
| Manifest | `public/manifest.webmanifest` | Íconos 192/512 any + maskable, capturas (`public/screenshots/wide.png` 1280×720 y `narrow.png` 540×960, con datos de ejemplo), categorías. `start_url`/`scope`/`id` siguen en `/`. Layout: íconos y `apple-touch-icon` de 180. |
| Botón "Instalar Donexto" | `lib/nucleo/pwaInstall.ts`, `hooks/useInstallPrompt.ts`, `components/pwa/InstallBanner.tsx`, `components/pwa/InstallSettingsRow.tsx` | **Dos lugares:** (1) fila en **Configuración › Apariencia** (siempre disponible) y (2) aviso discreto y descartable abajo en la app. Ver §3. Textos en los 5 idiomas de la app. |
| Cabeceras | `public/_headers` | `/sw.js` y `/hms-sw.js`: `Cache-Control: no-cache, no-store, must-revalidate`, `Service-Worker-Allowed: /`, `Content-Type: text/javascript`. `offline.html` y manifest con `no-cache`; `/icons/*` 1 día con revalidación. La CSP (Report-Only) ya traía `worker-src 'self' blob:` y `manifest-src 'self'`: no se cambió. |
| CI | `.github/workflows/deploy-donexto.yml` | Se agregaron las 2 pruebas nuevas a la lista de pruebas previas al despliegue. |

**Atajos (shortcuts) del manifest:** no se agregaron. La app no tiene rutas profundas (`/?vista=…`); un atajo que solo abriera la pantalla de inicio no aporta. Queda como mejora posible si más adelante hay rutas.

## 3. El botón de instalar

- **Chrome / Edge / Android:** se guarda el evento `beforeinstallprompt` (desde el layout, antes de que cargue la app) y el botón "Instalar Donexto" abre el diálogo nativo.
- **iPhone / iPad:** no existe ese evento; se muestran las instrucciones «toca Compartir y luego "Agregar a pantalla de inicio"» (en el aviso y en Configuración).
- **Ya instalada** (`display-mode: standalone` o `navigator.standalone`): el aviso desaparece y Configuración dice "Donexto ya está instalado en este dispositivo".
- **Otros navegadores sin evento (p. ej. Firefox de escritorio):** sin aviso flotante; Configuración muestra una pista de menú del navegador.
- **"Ahora no":** se guarda solo en el dispositivo (`localStorage`, clave `donexto.pwa.install.dismissed.v1`, marca de tiempo) y el aviso no vuelve en 30 días. **No hay llamadas al servidor ni escrituras en la base** (probado). El botón de Configuración siempre queda.
- El aviso se oculta mientras hay un aviso de sincronización/caso; en celular deja libre a Nexto.

## 4. Evidencia y pruebas

| Verificación | Resultado |
|---|---|
| Suite del frontend (todas las `*.test.ts`) | **350 de 350** (antes 328; +22 nuevas) |
| Pruebas de la lista de CI de despliegue (incluye las nuevas) | 200 de 200 |
| `node --test scripts/*.test.mjs` | 6 de 6 |
| `tsc --noEmit` | sin errores |
| ESLint en lo nuevo/modificado | sin errores |
| `next build` (producción) | compila sin errores |
| Servir con `next start`: `/sw.js`, `/hms-sw.js`, `/manifest.webmanifest`, `/offline.html`, `/icons/*` | 200 con el tipo de contenido correcto |

**Pruebas nuevas** (`lib/nucleo/pwaInstall.test.ts`, `lib/nucleo/pwaServiceWorker.test.ts`):
- Botón: modos prompt / iOS / instalada / manual, descarte por dispositivo con caducidad, almacenamiento bloqueado, el evento solo sirve una vez, `appinstalled`.
- Service worker (ejecutado en un sandbox con `fetch` y `caches` simulados): **no intercepta** `/api`, `/auth`, `/admin`, RSC, `_next/data`, `api.donexto.com`, Supabase, POST, `Authorization`; no hace ninguna petición ni guarda nada en esos casos; el HTML nunca se guarda; sin red cae a `/offline.html`; chunks con hash en caché primero; `activate` borra cachés `donexto-*` viejas y no las ajenas; `install` solo precachea la cáscara; no hay `pushManager.subscribe` en el SW.
- Manifest: íconos existen, son PNG reales y miden lo declarado (también las capturas); `_headers` y CSP; todos los registradores usan `/sw.js`; sin llamadas al servidor en el hook.

**Instalabilidad (equivalente a la verificación PWA de Lighthouse).** Lighthouse quitó la categoría PWA desde su versión 12, así que se usó el motor de Chrome 156 directamente (CDP: `Page.getInstallabilityErrors` y `Page.getAppManifest`) sobre la compilación de producción local (`next start`):
- Perfil normal: **0 errores de instalabilidad**, **0 errores de manifest**, y Chrome **disparó `beforeinstallprompt`** de verdad (`docs/auditorias/pwa_instalable_2026-12-08/resultado_instalabilidad_persistente.json`).
- Service worker activo y controlando la página (alcance `/`, script `/sw.js`).
- Tras visitar la página y hacer `fetch` a `/api/hms/health`, `/api/hms/cases` y `/auth/google`, la caché `donexto-shell-v1` contiene solo 25 archivos estáticos (fuentes, CSS/JS con hash, íconos, manifest, `offline.html`, marca): **ninguna ruta `/api`, `/auth` ni `/admin`**.
- Con la red cortada, la página muestra "Sin conexión · Donexto".

## 5. Capturas (`/workspace/pwa_capturas/`, copia en `docs/auditorias/pwa_instalable_2026-12-08/`)

1. `1_laptop_aviso_instalar.png` — aviso "Instalar Donexto" (laptop).
2. `2_laptop_configuracion_apariencia_instalar.png` — fila en Configuración › Apariencia.
3. `3_iphone_instrucciones.png` — iPhone/Safari con las instrucciones.
4. `3b_android_aviso_instalar.png` — Android/Chrome.
5. `4_sin_conexion.png` — página sin conexión (build de producción).
6. `5_app_instalada_sin_aviso.png` y `5b_instalada_configuracion_ya_instalado.png` — app instalada: sin aviso y con "ya está instalado".

Las capturas de la interfaz usan la vista de diseño con **datos de ejemplo** (no hay correo real). La pantalla de la app autenticada solo se puede ver con una sesión; no se inició sesión ni se procesó ningún correo.

## 6. Limitaciones

- "App instalada" se simuló con `display-mode: standalone` (Chrome headless no puede completar la instalación real). La instalación real y la prueba en un iPhone físico quedan para la primera revisión en producción.
- `sw.js` lleva `SW_VERSION = "v1"` fija. El HTML es siempre red primero y los chunks llevan hash, así que un despliegue normal nunca sirve versiones viejas; **hay que subir `SW_VERSION` solo si se cambia la lógica del SW o los archivos sin hash** (íconos, `offline.html`).
- El service worker nuevo no muestra aviso de "Nueva versión disponible": toma el control solo (sin recargar la página abierta) para no interrumpir. Se puede agregar si Héctor lo prefiere.
- Las notificaciones push siguen **apagadas**: no se creó suscripción ni envío. Los manejadores quedaron listos. Siguiente paso (otro PR, con autorización): activar el interruptor en Configuración › Notificaciones (ya existente), claves VAPID en el backend y el emisor.
- En Cloudflare los archivos de `public/` se sirven por Static Assets con `_headers`; las cabeceras de `/sw.js` se confirman solo después de publicar (`curl -I https://app.donexto.com/sw.js`). Localmente `next start` las sirve con `no-store`.
- No hay conexión sin red a datos: sin internet solo se ve la página "Sin conexión" (decisión de privacidad: no se guarda correo ni casos en el dispositivo).

## 7. Riesgos

- **Bajo:** reemplazar `/hms-sw.js` por un `importScripts("/sw.js")`. Quien ya tenga notificaciones activadas mantiene su suscripción (mismo alcance); el navegador actualiza el script solo. Recuperación: revertir el PR; el SW viejo vuelve a instalarse en la siguiente visita. Para retirar el SW por completo basta publicar un `sw.js` que se desregistre.
- **Bajo:** un error de caché de chunks. Mitigado: solo se cachean archivos con hash (inmutables) y se limpian versiones viejas.
- **Bajo:** el aviso de instalación puede resultar molesto. Mitigado: descartable 30 días por dispositivo, y se puede quitar el componente `InstallBanner` sin afectar nada más.
- Sin riesgo para datos: no hay cambios en backend, base, migraciones ni modo solo lectura.

## 8. Recuperación

Revertir el merge del PR restaura `manifest.webmanifest`, `hms-sw.js` y el layout anteriores. Los navegadores que ya hayan instalado el SW nuevo lo reemplazan en la siguiente visita; las cachés `donexto-*` pueden borrarse desde el navegador sin perder datos (no contienen datos personales).

---

## 9. Seguimiento 8-dic-2026, 9:05 p. m. (hora CDMX): pantalla "Sin conexión" y opción de instalar visible

**Autorización:** Héctor, 8-dic 8:54 p. m.: "si corrígela y publícala…". Añadió que no encontraba dónde instalar, ni en la landing ni dentro de app.donexto.com.
**Estado de esta sección:** EN CURSO (se completa abajo con la fusión y el despliegue).

### 9.1 Pantalla "Sin conexión"
- **Causa:** Cloudflare Static Assets redirige `/offline.html` → `/offline` (307). El service worker guardaba esa respuesta redirigida y Chrome la rechaza al responder a una navegación sin red (`ERR_FAILED`).
- **Arreglo:** `public/sw.js` precachea y sirve `/offline` (sin extensión). Además, `withoutRedirect()` guarda una copia sin la marca de redirección si la respuesta viniera redirigida. `SW_VERSION` sube de `v1` a `v2`, así que al activarse se borra la caché `donexto-shell-v1`.
- `next.config.ts` agrega un rewrite `/offline` → `/offline.html` para que funcione igual en local (`next start`). `_headers` añade la regla `/offline`.

### 9.2 Opción de instalar visible
Motivo: el botón dependía de `beforeinstallprompt`, que no llega en iPhone/iPad (Safari), en Firefox ni cuando Chrome aún no lo ofrece; y Configuración solo existe después de iniciar sesión.
- **Configuración › Apariencia:** la sección "Instalar Donexto" siempre está visible. Si el navegador ofrece instalar, muestra el botón; si no, instrucciones según la plataforma (iPhone/iPad: Compartir › Agregar a pantalla de inicio; Android Chrome: menú ⋮ › Instalar app; escritorio Chrome/Edge: ícono de instalar en la barra de direcciones). Si ya está instalada: "Ya está instalada en este dispositivo."
- **Aviso descartable** dentro de la app: aparece siempre que no esté instalada (también en iOS y sin evento del navegador), respetando "Ahora no" por 30 días y por dispositivo.
- **Pantalla de bienvenida (inicio de sesión) de app.donexto.com:** enlace discreto "Instalar la app". Si el navegador ofrece instalar, abre su aviso; si no, abre las instrucciones según la plataforma. Se oculta si ya está instalada.
- **Enlace directo:** `https://app.donexto.com/?instalar=1` (o `#instalar`) abre las instrucciones en cualquier pantalla.
- **Landing www.donexto.com** (`landing/donexto/`, Cloudflare Pages, proyecto `donexto`): enlace "📲 Instalar la app" en la barra superior, en el hero y en la sección final, que lleva a `https://app.donexto.com/?instalar=1`. Traducido a los 5 idiomas.

### 9.3 Pruebas locales
- Suite del frontend: 354 de 354; `tsc --noEmit` sin errores.
- Build de producción local (`next start`) + Chrome: caché `donexto-shell-v2` con `/offline` guardado sin redirección; sin red se muestra "Sin conexión · Donexto".
- Instrucciones correctas por plataforma: iPhone (Compartir…), escritorio (ícono de la barra de direcciones).
- Capturas: `docs/auditorias/pwa_instalable_2026-12-08/` (9 a 16).

### 9.4 Límites
- En iPhone/iPad la instalación siempre es manual (Safari no permite instalar desde la web con un botón).
- Firefox de escritorio no instala PWA; solo se muestran instrucciones.

### 9.5 Publicación y verificación en producción (8-dic-2026, 9:09–9:15 p. m., hora CDMX)
- **PR:** #240 — CI en verde (test, admin-frontend, Approval Agent, Security Agent; Bugbot neutral). Fusionado con merge commit **`3001db6`**.
- **App (Cloudflare Worker):** el workflow "Deploy Donexto app" terminó con éxito. `/api/hms/health`: `status ok`, `commit 3001db6`, `data_mutations_enabled: false`.
- **sw.js en producción:** HTTP 200, `text/javascript`, `no-cache, no-store, must-revalidate`; contiene `SW_VERSION = "v2"` y `OFFLINE_URL = "/offline"`.
- **/offline:** HTTP 200 `text/html`, sin redirección, título "Sin conexión · Donexto". `/offline.html` sigue redirigiendo (307) a `/offline`; ya no se usa.
- **Sin conexión en Chrome headless contra producción:** la caché es `donexto-shell-v2` con `/offline` guardado (`redirected: false`) y, al cortar la red, se muestra la pantalla "Sin conexión" de Donexto (`18_produccion_sin_conexion.png`).
- **Landing (Cloudflare Pages, proyecto `donexto`, rama `main`):** desplegada con `deploy-production.sh`. Deployment de producción `961c50bc`. www.donexto.com muestra 3 enlaces "Instalar la app" (barra superior, hero y sección final); donexto.com redirige (301) a www.
- **Bienvenida de app.donexto.com:** enlace "Instalar la app" visible en escritorio y en iPhone (`17_…`, `21_…`). `?instalar=1` abre las instrucciones: iPhone «Compartir › Agregar a pantalla de inicio» (`22_…`); escritorio «ícono de instalar de la barra de direcciones» (`23_…`).
- **No verificado:** la sección de Configuración › Apariencia dentro de la app con sesión iniciada (no se inició sesión); se comprobó en la vista de diseño local (`11_…`, `12_…`). Instalación real en un iPhone físico.

---

## 10. Seguimiento 8-dic-2026, 9:25 p. m. (hora CDMX): aviso de "ya instalada"

**Autorización:** Héctor, 8-dic 9:24 p. m. (una sola confirmación): "…corrige el aviso de ya instalada".
**Problema:** en su PC, Chrome mostraba "Abrir en aplicación" en la barra de direcciones (Donexto ya instalada), pero el diálogo de `app.donexto.com/?instalar=1` abierto en la pestaña del navegador repetía "haz clic en el ícono de instalar…". La pestaña del navegador no está en modo standalone aunque la app esté instalada, así que no se detectaba.

### 10.1 Arreglo
- **Manifest:** `related_applications` con `platform: "webapp"` y la URL del manifest, y `prefer_related_applications: false` (requisito de `getInstalledRelatedApps()`).
- **`getInstalledRelatedApps()`** cuando el navegador lo tiene (Chrome/Edge).
- **Bandera en localStorage** `donexto.pwa.installed.v1`: se guarda con el evento `appinstalled` y en cada arranque en modo standalone.
- **Heurística:** en Chrome/Edge de escritorio o Android, si tras 4 s no llega `beforeinstallprompt`, se trata como probablemente instalada. No aplica a Firefox ni a iOS.
- **Mientras se revisa** (antes de los 4 s) el diálogo dice "Revisando si Donexto ya está instalada…", para no mostrar instrucciones equivocadas.
- **Si está instalada (o probablemente):** el diálogo dice "Donexto ya está instalada en este dispositivo. Ábrela desde tu escritorio o menú Inicio, o con el botón «Abrir en aplicación» de la barra de direcciones." En Android: "…Ábrela desde tu pantalla de inicio."
- **Enlace de la bienvenida y aviso descartable:** ocultos si ya está instalada o mientras se revisa.

### 10.2 Pruebas
- Suite del frontend: 362 de 362 (8 nuevas: knownInstalled, Chromium vs Firefox/iOS, heurística, bandera, getInstalledRelatedApps, detectInstalledElsewhere, manifest, textos y ocultamiento). `tsc` sin errores.
- Build local + Chrome headless:
  - Con la bandera guardada: el diálogo dice "ya está instalada…" desde el inicio y el enlace de la bienvenida no aparece.
  - Sin bandera y sin evento del navegador: a 1.5 s dice "Revisando…"; a 6 s dice "ya está instalada…".
  - Android con la bandera: "…Ábrela desde tu pantalla de inicio."

### 10.3 Límites
- La heurística puede equivocarse: si Chrome tarda en ofrecer instalar (sin interacción suficiente) diría "ya está instalada" aunque no lo esté. Se limita a Chrome/Edge y espera 4 s.
- `getInstalledRelatedApps()` solo existe en Chrome/Edge y necesita el manifest con `related_applications`.
- La bandera de localStorage se pierde si el usuario borra los datos del sitio.

### 10.4 Publicación y verificación en producción (8-dic-2026, 9:34 p. m., hora CDMX)
- **PR:** #241 — CI en verde (test, admin-frontend, Approval Agent, Security Agent; Bugbot neutral). Fusionado con merge commit **`5824725`**. Incluye la evidencia 9.5 que estaba pendiente (commit `b1d4982`, cherry-pick de `cf0b813`).
- **Despliegue:** el workflow "Deploy Donexto app" terminó con éxito. `/api/hms/health`: `status ok`, `commit 5824725`, `data_mutations_enabled: false`.
- **Manifest en producción:** `related_applications: [{platform: webapp, url: https://app.donexto.com/manifest.webmanifest}]`, `prefer_related_applications: false`.
- **Chrome headless contra producción, `?instalar=1`:**
  - Con la bandera de instalada: el diálogo dice "Donexto ya está instalada en este dispositivo. Ábrela desde tu escritorio o menú Inicio, o con el botón «Abrir en aplicación» de la barra de direcciones." (`27_produccion_ya_instalada_dialogo.png`).
  - Sin bandera y sin evento del navegador: a 1.5 s "Revisando si Donexto ya está instalada…"; a 6 s el mismo texto de "ya instalada" (`28_produccion_heuristica_sin_evento.png`).
  - En ambos casos el enlace "Instalar la app" de la bienvenida no aparece.
- **No verificado:** el comportamiento en el Chrome real de Héctor (donde sale "Abrir en aplicación"), ni en un iPhone físico.
