# Donexto para Android (APK nativo, sin Google Play Services)

Contenedor nativo ligero que abre `https://app.donexto.com` a pantalla completa
en el WebView del sistema. No usa TWA ni Chrome, así que funciona igual en
Android estándar y en Huawei (EMUI / HarmonyOS 2–4, que ejecutan APK).
HarmonyOS NEXT no ejecuta APK; ahí se usa la versión web.

| Dato | Valor |
| --- | --- |
| Paquete | `com.donexto.app` |
| Versión | 1.0.1 (versionCode 2) |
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
