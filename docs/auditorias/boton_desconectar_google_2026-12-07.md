# Botón visible "Desconectar Google" con aviso de confirmación

**Para:** LSCA Héctor M. Salcido Roacho
**Fecha:** 7-dic-2026 (aprobado 9:20 p. m. CDMX)
**Rama:** feat/boton-desconectar-google (base origin/main fe4abc2)

## Dónde aparece
app.donexto.com › Configuración › pestaña Correo (tarjeta del buzón, `data-help-key="mail-card"`),
al final de la fila de botones (Conectar buzón · Traer correo nuevo · Abrir correos · Importar correo · **Desconectar Google**).
Solo si el buzón activo está conectado y es Google por OAuth (`provider` "google" o vacío). No aparece con Yahoo, iCloud, Gmail por contraseña de app ni Microsoft.

## Aviso de confirmación
Diálogo centrado (estilo Núcleo IA, usa `.onboard`/`.onboard-card`), título "¿Desconectar Google?", texto:
"Se borrará la llave de acceso que Donexto guarda de tu cuenta de Google. Tus correos y tus casos en Donexto no se borran.
El permiso también puede quitarse desde tu cuenta de Google (Seguridad › Conexiones con terceros)."
Botones: **Cancelar** (foco inicial, Esc) / **Desconectar** (rojo).
Traducciones en es, en, fr, it, pt.

## Después de desconectar
- Éxito (200 y `connected=false`): nota "Google desconectado. Tus correos y casos siguen en Donexto." y se vuelve a consultar
  `/auth/google/status` y el panel (`loadGoogleStatus`, `loadDashboard`).
- Error (HTTP ≠ 2xx, red, o 200 con `connected=true` porque el buzón activo es de otro proveedor): nota roja
  "No fue posible desconectar Google. Intenta de nuevo."
- Doble clic: botones deshabilitados mientras se procesa.

## Pruebas
- `frontend/lib/nucleo/googleDisconnect.test.ts`: 6 pruebas (visibilidad por proveedor, POST correcto, 401/403/423/500, 200 de otro proveedor, red).
  Añadida a la lista de pruebas de `.github/workflows/deploy-donexto.yml`.
- Todas las pruebas de frontend: 318 pasan. `tsc --noEmit` sin errores. `npm run build` OK.
- eslint: 1 error preexistente en `app/admin/HealthBar.tsx` (igual en main), ninguno nuevo.
- Sin cambios de backend, variables, flags ni migraciones.

## Riesgos
- No se probó en un navegador con sesión real (no hay navegador en el box). Verificación visual pendiente de Héctor.
- La fila de botones puede pasar a dos líneas en pantallas angostas (la fila ya usa flex-wrap).
