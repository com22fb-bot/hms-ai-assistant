# Pendiente 1 — Compuerta única de exclusiones y adjuntos sin bytes

**Para:** LSCA Héctor M. Salcido Roacho
**Fecha:** 7 de diciembre de 2026, 18:41 (hora CDMX)
**Estado:** LISTO PARA REVISIÓN (no fusionar ni desplegar sin dictamen de GPT-6 y autorización expresa de Héctor)

## 1. Alcance

- Una sola compuerta de exclusiones antes de descargar, para los 5 caminos: Gmail API, Gmail IMAP, Yahoo IMAP, iCloud IMAP y Microsoft Graph. Cubre la importación guiada, la sincronización automática y las rutas antiguas de Gmail (`/gmail/sync`, `/gmail/sync-all`, `gmail_sync_jobs` y su reanudación al arrancar).
- Decisión de Héctor: las rutas antiguas heredan las exclusiones de la importación inicial guiada.
- Alcance añadido el 7 de diciembre: la importación nunca descarga archivos adjuntos. Guarda solo sus metadatos y ofrece la descarga bajo demanda con controles básicos.
- Fuera de alcance: los pendientes 2 al 9, migraciones, cambios en Supabase o producción, banderas y despliegue.

**Datos de trabajo:**
- **Rama:** `fix/p1-compuerta-exclusiones`, creada desde `main` en `a9de952`.
- **Base de diagnóstico:** `docs` del box, `pendiente1_aclaracion_final_2026-12-07.md`.

## 2. Commits

| SHA | Propósito |
|---|---|
| `aa1e9dd` | Pruebas con espías de la compuerta. Fallan en `main`. |
| `3f47864` | Módulos `exclusion_gate` e `import_exclusion_policy`, todavía sin conectar. |
| `8ce9005` | Corrección de una aserción de prueba: «sin filas» en lugar de «tabla inexistente». |
| `bfee53d` | Compuerta en Gmail API, herencia en las rutas antiguas y ventana de la inicial. |
| `8755e25` | Compuerta de cabeceras por lote en IMAP, sin depender de BRAIN_V1. |
| `dd769bd` | Compuerta en Microsoft Graph, sin depender de BRAIN_V1. |
| `c7f405a` | Autorrevisión adversarial: un `exclude` malformado en la guiada. |
| `0e2c312` | Pruebas de adjuntos, de importación y de descarga. Fallan antes del cambio. |
| `515a693` | Adjuntos: importación sin bytes, metadatos y descarga bajo demanda. |
| (este documento) | Informe. |

## 3. Módulos nuevos y archivos cambiados

**Nuevos:**
- `backend/app/services/exclusion_gate.py`: decisión `PERMITIDO`, `EXCLUIDO` o `ERROR_METADATOS`. Los códigos fijos son `metadata_unavailable`, `metadata_incomplete` y `metadata_request_failed`. Incluye la lectura de metadatos de Gmail, el lote de cabeceras IMAP y la lectura de Graph. No importa a los importadores.
- `backend/app/services/import_exclusion_policy.py`: herencia desde la última inicial guiada completada. Usa una consulta filtrada y falla cerrado con `exclusion_policy_unavailable`.
- `backend/app/services/attachment_meta.py`: regla única de adjunto, saneado de nombres, bloqueo de ejecutables, `Content-Disposition` y escritura de metadatos.
- `backend/app/services/imap_structure.py`: analizador de `BODYSTRUCTURE` y lectura de solo las partes de texto.
- `backend/app/services/attachment_download.py` y `backend/app/api/attachments.py`: descarga bajo demanda.

**Cambiados:**
- `gmail_full_sync.py`, `gmail_sync.py`, `yahoo_import.py`, `microsoft_import.py`, `guided_import_job_service.py` y `main.py` (registro del router).

**Pruebas:**
- **Nuevas:** `test_p1_compuerta_exclusiones.py`, `test_p1_modulos_compuerta.py`, `test_p1_adjuntos_importacion.py`, `test_p1_adjuntos_descarga.py` y `tests/imap_fake.py` (servidor IMAP falso de solo lectura).
- **Fakes ajustados:** `test_brain_v1.py` (C10), `test_h01_sender_identity.py` y `test_guided_import_cancel_speed.py`. Responden por lote y con `BODYSTRUCTURE` en lugar de `BODY.PEEK[]`.

## 4. Antes y después

| Camino | Antes con BRAIN_V1 apagado (producción) | Antes con BRAIN_V1 encendido | Después, en ambos estados |
|---|---|---|---|
| Gmail API (guiada y automática) | `format=full` antes de excluir | Igual, sin etapa de metadatos | `format=metadata` primero; `full` solo si está permitido |
| `/gmail/sync`, `/gmail/sync-all`, `gmail_sync_jobs` y reanudación | Sin exclusiones | Sin exclusiones | Heredan las exclusiones de la inicial guiada en cada página; si la preferencia es ilegible, 503 sin ninguna llamada a Gmail |
| Gmail IMAP, Yahoo e iCloud | `BODY.PEEK[]` (con adjuntos) antes de excluir | Cabeceras por UID; falla abierto con NO, vacío o sin From | Cabeceras por lote; UID ausente, ajeno, repetido o bloque sin cerrar da error controlado; los permitidos piden `BODYSTRUCTURE` y texto, nunca `BODY.PEEK[]` |
| Microsoft Graph | Cuerpo antes de excluir | Cabeceras primero; `{}` fallaba abierto | Id, asunto y remitente primero; vacío, id distinto, sin `from` o excepción dan error controlado |

**Adjuntos:**
- **Antes:** no se guardaba nada en `attachments`, solo la bandera. Por IMAP viajaban los bytes y la bandera seguía reglas distintas en cada proveedor.
- **Después:** la regla es única (`attachment`, o con nombre y no `inline`; en Graph, `isInline`). Se guardan el nombre saneado, el tipo y el tamaño, y nunca los bytes. Gmail API no llama a `attachments.get` y Graph lista los adjuntos sin `contentBytes`.

**Rutas nuevas:**
- `GET /messages/attachments/message/{message_id}`: lista los metadatos y si cada adjunto se puede descargar.
- `GET /messages/attachments/{attachment_id}/download`: requiere la sesión Donexto y que el adjunto pertenezca a un mensaje de una cuenta del espacio de trabajo. Si no, responde 404 sin revelar si existe.
  - Bloquea ejecutables y scripts con 415 (por extensión, también la doble, o por tipo).
  - Aplica un tope de 25 MB con 413, sobre el tamaño guardado, el informado por el proveedor y los bytes recibidos.
  - Devuelve un `Content-Disposition: attachment` con el nombre saneado, además de `nosniff`, `no-store` y una CSP `sandbox`.
  - No guarda bytes. En el proveedor solo lee: SELECT readonly y `BODY.PEEK[n]` en IMAP, `attachments.get` en Gmail y GET en Graph.
- El frontend no cambia. El botón queda pendiente y se conecta a la ruta de listado.

**Tabla `attachments`:** su esquema (`supabase/migrations/20260728_001_sprint1_core.sql`) tiene `id, message_id, filename, mime_type, size, storage_path, created_at`.
- Le faltan `is_inline` y una columna para la referencia de la parte en el proveedor (`provider_part_ref` o `attachmentId`). No se escribió ninguna migración.
- Las partes en línea no se guardan.
- La descarga vuelve a localizar la parte por nombre, tipo, tamaño y orden de sus hermanas.
- `storage_path` queda vacío.

## 5. Pruebas

**Control negativo:**
- En `a9de952`, con las pruebas de `aa1e9dd`: **114 fallan y 18 pasan** de 132. Las que pasan son el flujo sin exclusiones y el camino feliz de IMAP y Graph con BRAIN_V1 encendido, lo que coincide con el diagnóstico.
- Defecto de la autorrevisión, con `exclude` como texto: falla 1 de 138 en `dd769bd`.
- Adjuntos, en `c7f405a`: **36 fallan, hay 22 errores** (el módulo de descarga no existe) y **6 pasan** (los excluidos, que ya no pedían nada).

**Pruebas nuevas:** 226 en 5 de 5 corridas sobre `515a693`, todas pasan.

**Suite completa del backend:** 1407 pasan, 93 se omiten, 7 xfailed y 154 subtests pasan. Antes del cambio eran 1181.

**Evaluación del cerebro** (`eval_brain.py --flag both --check`): Aceptación OK.

**PG17 conc01:** no aplica. Esa suite no toca los importadores.

**Qué prueban, criterios CA-1 a CA-10:**
- Lo excluido nunca pide cuerpo ni adjuntos.
- Lo permitido sí descarga su texto.
- Metadatos insuficientes nunca autorizan la descarga. Se probaron 7 variantes en Gmail, 10 en IMAP y 6 en Graph.
- Los errores de consulta nunca autorizan la descarga.
- Las rutas antiguas heredan las exclusiones, incluido un trabajo antiguo reanudado.
- La preferencia se resuelve en cada página, sin caché.
- Si la preferencia es ilegible o está malformada, se falla cerrado.
- La inicial sigue visible después de 40 incrementales.
- Funciona en los 5 caminos y con BRAIN_V1 encendido y apagado (parametrizado).
- No hay pérdidas ni duplicados: correspondencia de UID e id, segunda corrida idempotente y contadores que cuadran.
- Los originales quedan intactos: sin STORE, EXPUNGE, MOVE ni COPY; con PEEK y readonly; sin modify o trash en Gmail; sin PATCH, DELETE ni move en Graph.
- Adjuntos: nunca `BODY.PEEK[]` ni partes de adjuntos, nunca `attachments.get` en la importación, Graph solo con `$select` y metadatos guardados.
- Descarga: cuenta ajena, id forjado, 25 MB, ejecutables (`.exe`, `.pdf.exe`, `x-msdownload`), recorrido de ruta e inyección de cabeceras en el nombre, sin sesión, sin escrituras y errores del proveedor sin detalles.

## 6. Autorrevisión adversarial: defectos encontrados y corregidos

1. **La inicial salía de la ventana de 30 trabajos.** La sincronización automática crea un trabajo guiado incremental por ciclo, así que tras unas 30 incrementales `_completed_initial_job` devolvía `None`. Con eso se perdían las exclusiones y se permitía otra inicial. Se corrigió con una consulta filtrada por modo y estado. Prueba: `test_inicial_completada_visible_tras_muchas_incrementales`.
2. **Un `exclude` malformado en la guiada fallaba abierto.** `list("social")` se volvía letras, `clean_exclude` lo dejaba vacío y el correo se importaba sin exclusiones. Ahora se usa `exclusions_from_job`, que falla cerrado.
3. **Una preferencia ilegible o con respuesta no-lista fallaba abierto.** Ahora da `ExclusionPolicyError` y un 503, sin ninguna llamada al proveedor.
4. **Respuestas IMAP dudosas.** Un UID ajeno, repetido, sin UID o con un bloque sin cerrar nunca se atribuyen a un mensaje.
5. **Una parte «de texto» enorme**, que podría ser un adjunto disfrazado, ya no se descarga. El tope es de 2 MB.
6. **Nombres hostiles.** Se sanean al guardarlos y al servirlos. El id de Graph se valida antes de armar la URL.

## 7. CI

Se registra en el PR. Este documento se actualiza con el resultado por verificación sobre el SHA final.

## 8. Riesgos de regresión

- **Gmail API:** con exclusiones hace una llamada extra de metadatos por correo, lo que gasta más cuota y tiempo.
- **IMAP:** un FETCH de estructura por lote y uno de texto por mensaje en lugar de un FETCH completo por lote. Hay más viajes, pero menos bytes.
- **IMAP:** un servidor real que no cierre el bloque `HEADER.FIELDS` con una línea vacía haría que todo diera error controlado, sin descargar nada. Probado solo con fakes conformes a RFC 3501.
- **Correo sin remitente:** con exclusiones activas queda en error controlado y no se importa.
- **`has_attachments` cambia en algunos casos:** en Gmail, las imágenes en línea dejan de contar; en IMAP, las partes con nombre pero sin disposición pasan a contar.
- **Mensajes `message/rfc822` adjuntos:** ya no se recorre su interior para buscar el texto del cuerpo.
- **Nueva superficie:** las rutas de descarga están bajo `/messages`, que exige sesión. No tienen limitación de frecuencia propia.

## 9. Reversión

Revertir el commit de fusión del PR y volver a desplegar la imagen anterior de Railway. No hay esquema que deshacer: no hay migraciones.

Las filas que se hayan escrito en `attachments` son solo metadatos y no estorban. Si se quieren borrar, hay que pedir autorización aparte.

## 10. Limitaciones y pendientes

- No se leyeron los valores reales de las banderas en producción (`BRAIN_V1_ENABLED`, `HMS_DATA_MUTATIONS_ENABLED`, `HMS_AUTO_SYNC_ENABLED`) ni la versión desplegada en Railway.
- No se probó contra servidores IMAP ni Graph reales, ni contra cuentas reales de Gmail. Todo se hizo con fakes.
- **Gmail `format=full`:** según la documentación, los adjuntos llegan con `attachmentId` y sin bytes. No se puede garantizar que algunos adjuntos muy pequeños no vengan en línea. Nunca se guardan.
- **Faltan columnas en `attachments`:** `is_inline` y la referencia de la parte en el proveedor. Hacen falta para guardar las partes en línea y para localizar el adjunto de forma directa. Requieren una migración aparte, con su autorización.
- **Graph:** no se pagina la lista de adjuntos, porque la respuesta por defecto alcanza para casos comunes.
- **Pendientes:** el botón en el frontend y una limitación de frecuencia específica para la descarga.
