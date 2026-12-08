# Pendiente 3 — Correlación Recibido↔Enviado (C04, C05/H19, H05/C02)

- **Fecha:** 7-dic-2026 (hora CDMX) · **Para:** LSCA Héctor M. Salcido Roacho
- **Rama:** `fix/p3-correlacion-enviados` · **Base:** `origin/main` `b4a7270`
- **Estado:** LISTO PARA REVISIÓN → se fusiona si CI pasa (regla vigente).
- **Fuentes:** `auditorias/contactos_diseno_2026-11-27.md` (C02, C04, C05), `auditorias/ingesta_forense_2026-11-27.md` (H05, H19), `pendiente1_matriz_proveedores_2026-12-07.md` (OBS-P1-07).

## 1. Estado en main antes del cambio (re-ejecución de `estado_actual.py` contra `b4a7270`, sin red)

| ID | Resultado en `b4a7270` |
|---|---|
| C02 / H05 | **FALLA**: "Elementos enviados" y "Gesendete Elemente" (`\Sent`) se guardan `inbound`/`OTHER` |
| C04 (mismo lote) | Ya OK por L10 (procesamiento cronológico ascendente del lote) |
| C04 (lotes distintos) | **FALLA** (nuevo caso de prueba): si la respuesta entra al lote y la solicitud no (selección "más recientes primero"), la respuesta queda "enviado sin caso" para siempre y el caso espera al usuario (`waiting_on=internal`) |
| C05 / H19 | **FALLA**: el padre se busca solo en la misma cuenta |

## 2. Cambios (justificación funcional)

1. **H05/C02** (`yahoo_import.py`): al guardar, si el nombre de carpeta no basta (rol `other`), se usa la bandera SPECIAL-USE (`\Sent`) de `LIST`, igual que al listar. `LIST` se pide una sola vez por página y solo si hace falta; si falla, se conserva el rol por nombre (comportamiento previo). Sin escrituras en el proveedor.
2. **C04** (`safe_case_classifier._with_pending_parents`): si un **enviado** del lote cita por In-Reply-To (padre directo) un mensaje **pendiente de la misma cuenta** que quedó fuera del lote, ese padre se agrega al lote; el orden cronológico (L10) lo procesa primero y la respuesta se vincula (`waiting_on=external`, nunca cierra). Solo lectura, tope proporcional al lote, misma cuenta, respeta `received_after`; ante error el lote queda igual.
3. **C05/H19** (`case_engine._find_case_by_reply_ids`, `cross_account`): solo para **enviados** del usuario y solo con su **In-Reply-To** (nunca la cadena References copiada del entrante), el padre puede estar en otro buzón **del mismo workspace**. Las cuentas se leen de `communication_accounts` y se recomprueban por fila; ante error, solo la cuenta actual (falla cerrado). Las cabeceras de terceros siguen limitadas al mismo buzón (decisión L2 intacta: un tercero puede falsificar In-Reply-To).

## 3. Pruebas

`backend/tests/test_p3_correlacion_enviados.py` (15 pruebas, sintéticas, FakeSupabase, sin red):
- En `b4a7270` (código de app de main, pruebas nuevas): **11 fallan** (C02×2, C04×3, C05×6); con el cambio: **13 pasan**.
- Suite completa local: 1446 pasan; 2 fallas preexistentes de `test_microsoft_oauth.py` que también fallan en main en este entorno (dependencia local). CI de GitHub es la referencia.

## 4. Autorrevisión adversarial

| Ataque / riesgo | Resultado |
|---|---|
| Tercero falsifica In-Reply-To hacia un caso de otro buzón | No cruza: `cross_account` solo con `direction=outbound`; `test_l2_encabezados_a_mensaje_de_otro_buzon_no_vinculan` sigue pasando |
| Cuenta de otro workspace devuelta por la consulta | Se descarta por recomprobación de `workspace_id` (prueba `cuenta_falsificada`) |
| Error al leer cuentas o padres | Falla cerrado al comportamiento previo (pruebas `error_*`) |
| Padre ya procesado o de otra cuenta agregado al lote | No se agrega (prueba dedicada); CONC-01 sigue exigiendo testigo por mensaje |
| Carpeta `\Junk`/`\Trash` reconocida por bandera | Se clasifica spam/trash como al listar (ya excluido de importación) |
| Respuesta que cierra el caso | Nunca: `status` sigue abierto, solo `waiting_on=external` |

## 4b. Revisión Bugbot #229 (ronda 1) — corregida

| Observación | Corrección | Prueba (falla en r1, pasa en r2) |
|---|---|---|
| ALTA: References copiado del entrante podía unir el enviado a un caso de otro buzón | El cruce entre buzones usa solo el In-Reply-To del enviado; References sigue limitado al mismo buzón | `test_c05_references_falsificado_no_cruza_buzones` |
| MEDIA: una cadena References larga podía desplazar al padre directo fuera del límite | `_with_pending_parents` busca solo el In-Reply-To; límite proporcional | `test_c04_cadena_references_larga_no_desplaza_al_padre` |

Suite local tras r2: 1446 pasan (mismas 2 fallas preexistentes de entorno).

## 5. Limitaciones y pendientes

- **Cruce de cuentas con orden invertido:** si el buzón de la respuesta se clasifica **antes** que el del mensaje padre (otra cuenta), la respuesta queda informativa (no se puede reabrir sin escribir en otro mensaje fuera de la transacción CONC-01). Frecuencia real: no verificada (NV). Candidato a F2 del registro de contactos (vínculos de correlación).
- **Cobertura de carpetas IMAP (H06):** siguen importándose solo roles inbox/sent; subcarpetas archivadas no se leen. Cambiarlo amplía la ingesta y queda fuera de P3.
- No se procesaron correos reales ni se escribió en producción. Sin migraciones ni flags.
