# Tiendas — Empaquetado Windows (MSIX) y Mitigación Apple Guía 4.2

## 1. Android — Digital Asset Links (`/.well-known/assetlinks.json`)
- Ruta disponible en `https://app.donexto.com/.well-known/assetlinks.json` (archivo estático + route handler dinámico Next.js).
- Package name por defecto: `com.donexto.app` (configurable con `ANDROID_APP_PACKAGE_NAME`).
- Al subir el AAB a Google Play Console › **Setup › App signing**, copiar el **SHA-256 certificate fingerprint** y configurarlo en `ANDROID_PLAY_SIGNING_SHA256` (y actualizar `frontend/public/.well-known/assetlinks.json`).

## 2. Windows — Empaquetado MSIX
- Plantilla: `packaging/windows/AppxManifest.template.xml`.
- Script parametrizado: `packaging/windows/build-msix.ps1`.
- Requisito manual único: obtener el `Publisher ID` (`CN=...`) en Microsoft Partner Center y ejecutar:
  ```powershell
  .\packaging\windows\build-msix.ps1 -PublisherId "CN=TU-PUBLISHER-ID" -PackageVersion "1.0.0.0"
  ```

## 3. Apple App Store — Lista verificable de mitigación Guía 4.2 (Minimum Functionality) y 5.1.1(v)
| Requisito Apple | Evidencia técnica en Donexto |
| --- | --- |
| **4.2 App más allá de un sitio web empaquetado** | Tablero interactivo **Hoy** con priorización automática por áreas (cargos, pedidos, seguridad, familia), acciones de caso (Descartar K5, Desactivar/Reactivar 9.12), traducción y adjuntos bajo demanda. |
| **4.2 Experiencia offline real** | Service Worker (`sw.js` / `hms-sw.js`) + pantalla dedicada `/offline` (`offline.html`) sin errores de navegador crudos. |
| **4.2 Navegación y ergonomía móvil propia** | Barra y pestañas propias de la app, adaptación móvil de Hoy, accesibilidad (tamaño de texto, alto contraste, voz/sonido, temas claro/oscuro). |
| **4.2 Autenticación moderna** | Login por código al correo y passkeys / biometría (`PasskeyLoginButton`). |
| **5.1.1(v) Eliminación de cuenta dentro de la app** | Configuración › Cuenta › **Eliminar mi cuenta permanentemente** con modal de doble confirmación (`DELETE /account`), purga completa en Donexto sin tocar buzones externos. |
| **2.1 Cuenta demo para revisores** | Modo demo aislado (`STORE_REVIEW_DEMO_ENABLED`) documentado en `docs/ops/TIENDAS_CUENTA_DEMO_REVISORES.md`. |
