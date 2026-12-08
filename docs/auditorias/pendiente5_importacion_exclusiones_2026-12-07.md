# Pendiente 5 — Importación y exclusiones (enviados y registro de excluidos)

- **Fecha:** 7-dic-2026 (hora CDMX) · **Para:** LSCA Héctor M. Salcido Roacho
- **Rama:** `fix/p5-exclusiones-enviados` (sobre P3, PR #229) · **Estado:** LISTO PARA REVISIÓN → se fusiona si CI pasa.
- **Fuentes:** C09 (`auditorias/contactos_diseno_2026-11-27.md`), P1/PR #227 (`pendiente1_compuerta_exclusiones_2026-12-07.md`).

## 1. Los tres criterios de P5

| Criterio | Antes | Ahora | Evidencia |
|---|---|---|---|
| Exclusiones antes de descargar el cuerpo | Ya resuelto por P1 (PR #227) en los 5 caminos | Sin cambio; el rol SENT también llega a la compuerta | `test_p1_compuerta_exclusiones.py` (sigue pasando) |
| Se conserva el registro de lo excluido | **No**: `skipped_excluded` se devolvía por página y se perdía; el trabajo no lo guardaba | Conteo acumulado en `gmail_sync_jobs.metadata.skipped_excluded` (columna jsonb existente; solo número, sin datos personales). Los mensajes ya guardados nunca se borran al cambiar exclusiones (P1, reejecución idempotente) | `test_trabajo_conserva_conteo_de_excluidos` |
| Los enviados no se descartan por error | **FALLA (C09)**: un enviado "Re: Promoción de tu plan, quiero cancelar" con exclusión `promos` se descartaba; IMAP y Graph ni siquiera pasaban el rol | `skip_message` nunca excluye un mensaje con rol/etiqueta `SENT`; IMAP (incluida carpeta `\Sent` por bandera, P3) y Graph pasan el rol a la compuerta y a la verificación posterior | `test_skip_message_no_descarta_enviados`, `test_imap_enviado_no_se_descarta[Sent, Elementos enviados]`, `test_graph_compuerta_respeta_enviados` |

## 2. Pruebas

`backend/tests/test_p5_exclusiones_enviados.py` (6 pruebas × BRAIN_V1 encendido/apagado = 12):
- Con el código de la base (P3): **10 fallan, 2 pasan** (los controles de recibidos excluidos).
- Con el cambio: **12 pasan**. Suite completa local: 1456 pasan; 2 fallas preexistentes de `test_microsoft_oauth.py` (también en main, entorno local).

## 3. Autorrevisión adversarial

| Riesgo | Resultado |
|---|---|
| Un tercero se hace pasar por "enviado" para saltarse exclusiones | La etiqueta `SENT` la pone el proveedor (Gmail) o el rol de la carpeta del buzón del usuario (IMAP `\Sent`, Graph `sentitems`); el remitente externo no la controla |
| Un recibido se cuela al quitar la exclusión | Control: el mismo correo en INBOX sigue excluido (`test_imap_recibido_igual_se_sigue_excluyendo`, `inbox.excluded`) |
| El conteo pisa los totales de clasificación del otro hilo | Se fusiona sobre `metadata` actual dentro de `_bump` (mismo candado); no se reemplazan otras claves |
| Datos personales en el registro | Solo un entero; sin remitente, asunto ni ids |
| Seguridad/códigos | Sin cambio: siguen sin poder excluirse (BRAIN_V1) y las protegidas v2 intactas |

## 4. Limitaciones

- El registro de excluidos es **agregado** (conteo por trabajo). Un registro por mensaje (metadatos mínimos) requeriría tabla nueva (migración) y queda como propuesta para F2 del registro de contactos.
- Sin migraciones, sin flags, sin escrituras en producción ni en proveedores.
