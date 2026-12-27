# Donexto para Android (APK nativo, sin Google Play Services)

Contenedor nativo ligero que abre `https://app.donexto.com` a pantalla completa
en el WebView del sistema. No usa TWA ni Chrome, así que funciona igual en
Android estándar y en Huawei (EMUI / HarmonyOS 2–4, que ejecutan APK).
HarmonyOS NEXT no ejecuta APK; ahí se usa la versión web.

| Dato | Valor |
| --- | --- |
| Paquete | `com.donexto.app` |
| Versión del código | 1.0.2 (versionCode 3), pendiente de publicar. La landing conserva el APK publicado 1.0.1 |
| minSdk | 26 (Android 8.0) |
| targetSdk / compileSdk | 36 (Android 16) |
| Dependencias | ninguna externa (solo SDK de Android) |
| Permisos | INTERNET, ACCESS_NETWORK_STATE, POST_NOTIFICATIONS |

## Qué hace

- Pantalla completa, sin barra de navegador; botón Atrás navega dentro de la app.
- Al primer inicio en Android 13+ muestra el diálogo nativo de permiso de notificaciones (`POST_NOTIFICATIONS`). No activa push.
- Puente JS `window.DonextoAndroid` (solo responde si la página es `https://app.donexto.com`):
  - `isNativeApp()`, `getPlatform()`, `getVersion()`
  - `getNotificationPermission()` → `"granted"`, `"denied"` o `"blocked"`
  - `areNotificationsEnabled()`
  - `requestNotificationPermission()` → diálogo nativo; si ya está bloqueado, abre los ajustes
  - `openNotificationSettings()` → `Settings.ACTION_APP_NOTIFICATION_SETTINGS`
- Deep links: `donexto://notificaciones/ajustes` y `donexto://notificaciones/permiso`.
- Avisa a la web con el evento `donexto:notificaciones` (`detail.estado`).
- Enlaces externos se abren en el navegador; los accesos de Google, Microsoft, Yahoo, Apple y Supabase siguen dentro de la vista para conservar la sesión.
- Pantalla «Sin conexión» propia si no hay red.
- Selector de archivos para adjuntos.

## Sonido de notificaciones

- El tono activo es **Sello 3A (Pulso Bot)**, derivado del Tono 3 (Pulso), una síntesis original sin voz.
- El APK incluye app/src/main/res/raw/donexto_notify.mp3, idéntico a frontend/public/sounds/donexto-notify.mp3.
- Al abrir la app se crea el canal donexto_alerts_sello_a_v1 con ese sonido. El APK anterior no tenía canales propios, por lo que no había un canal previo que migrar.
- La web llama a DonextoAndroid.playNotificationSound(volume) para reproducir el recurso incluido, respetando el volumen y el silencio elegidos en Donexto. Si falla, o si el APK es anterior, se usa el audio web y, como último recurso, una síntesis armónica suave con Web Audio.
- Este contenedor sigue sin activar push ni publicar notificaciones nativas. Cuando se agreguen notificaciones nativas, deben publicarse en NOTIFICATION_CHANNEL_ID.
- Selector de 15 tonos (Configuración > Notificaciones, frontend/public/sounds/tones/): el puente nativo no guarda preferencias de tono. Mientras el tono elegido sea el predeterminado (Pulso Bot), la app dentro del APK sigue usando DonextoAndroid.playNotificationSound y el recurso res/raw/donexto_notify.mp3. Si el usuario elige otro tono, la web omite el puente y reproduce el archivo elegido con el audio del WebView, así que dentro de la app abierta suena el tono elegido. El sonido de una notificación del sistema (canal donexto_alerts_sello_a_v1) queda fijo en Pulso Bot, porque Android no permite cambiar el sonido de un canal ya creado ni elegir un archivo distinto por usuario sin crear canales nuevos.
- Las notificaciones push del navegador (service worker frontend/public/sw.js) usan el sonido del sistema: los navegadores no permiten elegir un archivo de audio personalizado para ellas.

Android guarda el sonido de un canal cuando se crea y la app no puede modificarlo después. Para cambiar el tono hay que crear un canal con otro ID. MainActivity elimina los canales anteriores que empiezan por donexto_alerts_ y conserva el bloqueo o silencio del usuario.

### Cambiar entre los tonos

Desde la raíz del repositorio, con Python, numpy, scipy y ffmpeg:

    python3 frontend/scripts/generate-alert-sounds.py --tone 3A --install  # Sello Pulso Bot
    python3 frontend/scripts/generate-alert-sounds.py --tone 3B --install  # Sello Nexto Chime
    python3 frontend/scripts/generate-alert-sounds.py --tone 3C --install  # Sello Pulso Oro
    python3 frontend/scripts/generate-alert-sounds.py --tone 1 --install   # Cristal
    python3 frontend/scripts/generate-alert-sounds.py --tone 2 --install   # Brisa
    python3 frontend/scripts/generate-alert-sounds.py --tone 3 --install   # Pulso

El comando actualiza la web, las rutas antiguas, el respaldo de Web Audio, el recurso de Android y el ID del canal. Después se revisan los cambios y se compila un APK nuevo.

## Compilar y firmar

Requisitos: JDK 17 y Android SDK (platform 36, build-tools 36.0.0).

```bash
cd mobile/android-native
./gradlew assembleRelease
```

La firma se lee solo de variables de entorno; ninguna llave ni contraseña está en el repo:

- `DONEXTO_ANDROID_KEYSTORE` (ruta del .jks, fuera del repo)
- `DONEXTO_ANDROID_KEYSTORE_PASSWORD`
- `DONEXTO_ANDROID_KEY_ALIAS`
- `DONEXTO_ANDROID_KEY_PASSWORD`

Llave usada: la misma llave de carga de Donexto ya existente
(`/workspace/donexto_stores_secrets/donexto-upload.jks`, copia en Doppler `donexto/prd`),
certificado SHA-256 `18fd742f1263fbf536b2d509380657ee0b312cb9f8d8d06c733d7b6d5c384cda`.
Así una versión futura puede actualizar la anterior sin desinstalar.

También se puede compilar con GitHub Actions: workflow `Build Android APK (Donexto nativo)`
(`.github/workflows/build-android-apk.yml`). Firma solo si existen los secretos
`ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_PASSWORD`, `ANDROID_KEY_ALIAS`.

## Landing

`landing/donexto/instalar-android.html` (botón «Instalar en Android» en el hero de `index.html`)
explica la instalación en 2 pasos y descarga `landing/donexto/descargas/donexto-android.apk`.
