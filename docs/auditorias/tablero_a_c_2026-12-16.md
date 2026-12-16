# Tablero A + C (Bandeja de acción + Asistente proactivo) — auditoría

Fecha: 15–16 dic 2026 · Rama: `feat/tablero-a-c` · Base: `main` con #248.
Estado: **NO FUSIONAR sin confirmación de Héctor** (fusionar a `main` publica en Cloudflare).

## Qué cambia

| Antes | Ahora |
|---|---|
| 7 opciones: Hoy, Áreas de vida, Dinero, Pedidos, Suscripciones, Alertas, Configuración (casi todas la misma lista filtrada) | 6 opciones: **Hoy, Categorías, Pagos y cargos, Pedidos, Seguridad, Configuración** |
| "Próximos vencimientos" siempre vacío | **Panel Agenda** a la derecha (en celular: pestaña "Agenda" que abre una hoja) |
| Montos con USD fijo | Moneda por correo (MXN/USD/EUR) y totales del mes por moneda |
| "Hecho" en un correo sin caso no se guardaba | Hecho y Posponer se guardan (preferencias sincronizadas, `doneItems`/`snooze`) y se pueden deshacer |
| Contador de Alertas incluía `push_test` y códigos de acceso | Seguridad excluye pruebas push y códigos/enlaces de acceso rutinarios |
| Contadores que se repetían entre secciones | Solo 2 contadores: Hoy (pendientes únicos) y Pedidos (solo en camino) |

Patrón único en todas las secciones: **lista → detalle → Hecho / Posponer** (1 h, mañana 9:00, 3 días). Una acción principal por tarjeta. Estados vacíos que dicen qué hacer.

### Hoy
- Tarjeta **Resumen del día** determinista (sin IA): cuántas cosas piden atención, la primera, agenda de hoy/semana, entregas, renovaciones y gasto del mes. Acción principal: "Empezar por lo urgente".
- **Sugerencias de Nexto** por reglas (máx. 3): crear alerta por remitente frecuente, cerrar pedidos entregados, subida de precio, fin de prueba en ≤3 días, avisos viejos.
- 4 grupos: Pagos y cargos, Pedidos, Seguridad, Familia; cada uno con "Ver todo".

### Categorías
Todas las categorías (incluso vacías) en una cuadrícula; al tocar una se ve su lista con filtros Pendientes/Hechos/Todos.

### Pagos y cargos
Totales del mes por moneda + pestañas **Pagos / Suscripciones**.

### Pedidos
Etapa del envío (confirmado, enviado, en camino, entregado, problema).

### Seguridad
Solo avisos reales; sin códigos de acceso ni notificaciones de prueba.

### Nexto
Interruptor encendido/apagado dentro de su globo, sincronizado con Configuración › Apariencia.

## Agenda (AGEN-01)
- Servicio nuevo `backend/app/services/agenda_extraction.py`, **solo lectura** sobre `communication_messages` (entrantes, últimos 200) y fechas de `cases`. Reutiliza helpers puros de `brain_v1/dates.py` (no activa BRAIN_V1).
- Tipos: vencimiento, entrega, renovación, fin de prueba, cita, reservación, evento; estados: activo, cambió, cancelada. Zona horaria normalizada (America/Mexico_City).
- Tabla nueva `public.agenda_items` (RLS activo, sin acceso anon/authenticated). Migración `supabase/migrations/20261216_001_agenda_items.sql`, reversa `supabase/rollbacks/20261216_001_agenda_items_rollback.sql`.
- Si la tabla no existe, calcula en memoria y no guarda.
- Endpoints: `GET /agenda`, `GET /agenda/flags` (protegidos por sesión).
- Escaneo como máximo cada 10 min por cuenta. Sin respaldo masivo en producción en este PR (script `backend/scripts/agenda_backfill.py`, en modo prueba por defecto).

## Interruptores
| Variable | Defecto | Efecto |
|---|---|---|
| `NEW_DASHBOARD_ENABLED` | `true` | `false` regresa al tablero anterior sin volver a publicar el frontend |
| `AGENDA_EXTRACTION_ENABLED` | `false` | Apagado: la agenda solo muestra fechas de casos y filas ya guardadas; no lee correos |

## Pruebas y evidencia
- Frontend: `lib/nucleo/dashboardAC.test.ts` (17 pruebas: menú ≤6, temas, bandeja, contadores sin doble conteo, Hecho/Posponer persistentes y deshacer, pestañas, seguridad sin códigos, moneda, categorías, push_test, agenda, resumen, sugerencias, pedidos en camino, interruptor de Nexto). Agregada a `ops-tests.yml` y `deploy-donexto.yml`. Local: tsc y eslint limpios; 431 pruebas node pasan.
- Backend: `backend/tests/test_agenda_extraction.py` (19 pruebas, español e inglés, solo datos sintéticos; incluye verificación de que el módulo no usa `_recover_recent_unprocessed` ni BRAIN_V1).
- Capturas antes/después con datos sintéticos (vista de diseño `/nucleo-preview`, `?legacy=1` para "antes"): guardadas fuera del repo.

## Las 17 posibilidades extra
**En este PR:** Hecho/Posponer persistentes · totales MXN/USD · etapa del pedido · aviso de subida de precio · centro de seguridad sin códigos · filtrar notificaciones de prueba · agenda con fechas extraídas · recordatorios vía agenda (vence hoy/mañana/semana) · grupo Familia · sugerencias de Nexto · Categorías · cerrar en grupo (pedidos entregados / avisos viejos) · fin de prueba gratis.

**Próximas:** Delegar a otra persona · detectar cargos duplicados · resumen semanal por correo · búsqueda en servidor · sincronizar con Google/Outlook Calendar · reglas en lenguaje natural · atajos de teclado · posponer inteligente (según la agenda).

## Lista para publicar (requiere confirmación de Héctor)
1. Aprobar y fusionar el PR (dispara `deploy-donexto.yml`).
2. Aplicar la migración `20261216_001_agenda_items.sql` en Supabase.
3. Publicar backend en Railway; `NEW_DASHBOARD_ENABLED` queda en `true` por defecto.
4. Encender `AGENDA_EXTRACTION_ENABLED=true` en Railway cuando se quiera leer fechas de correos.
5. Respaldo opcional: `doppler run -p donexto -c prd -- python backend/scripts/agenda_backfill.py` (prueba, solo conteos) y después `--apply` con confirmación.
6. Reversa: `NEW_DASHBOARD_ENABLED=false`; `AGENDA_EXTRACTION_ENABLED=false`; tabla con `supabase/rollbacks/20261216_001_agenda_items_rollback.sql`.

## Riesgos
- Moneda por heurística: "$" sin otra pista se toma como MXN.
- fr/it/pt: solo el menú está traducido; el resto cae a inglés.
- Calidad de extracción de fechas depende del texto del correo; casos dudosos no generan fecha.
- Hecho/Posponer de correos sin caso viven en preferencias (máx. 300/200 entradas, se depuran a 120 días).

## Corrección de colores (15-dic-2026, pedido de Héctor)
- Los archivos de tema (nucleo.css, shell.css, globals.css) y el tema por defecto (nucleo) **no cambiaron** respecto a main; se verificó byte por byte.
- Lo que sí cambió el aspecto: la tarjeta principal del resumen usaba la tarjeta neutra en vez del estilo resaltado del tema que tenía "Requiere acción hoy". Ahora usa esa misma clase (cc-action) en todos los temas.
- Se quitaron 2 colores fijos nuevos: el fondo de la hoja de Agenda en celular (ahora usa la clase existente overlay) y el interruptor de Nexto (ahora usa el interruptor existente switch).
- Prueba de guardia frontend/lib/nucleo/themeGuard.test.ts: huella de los tokens de todos los temas, lista de temas, tema por defecto en sesión nueva y existente, y que el CSS nuevo no tenga colores fijos.
