# Motor legacy: correcciones D1–D5 y contratos L1–L10 (30-nov-2026)

**Para:** LSCA Héctor M. Salcido Roacho

- **Fecha:** 30-nov-2026 (hora de Chihuahua/CDMX, UTC-6).
- **Estado de cierre (añadido el 30-nov-2026):** PR #222 integrada en `main` y desplegada. Ver la sección 9. Las secciones 0–8 se conservan sin cambios como registro de la revisión.
- **Rama:** `fix/motor-legacy-d1-d5`. **Base:** `origin/main` `03d4ab3`. `backend/` es idéntico al SHA del diagnóstico `353ddb9`, verificado con `git diff --quiet`.
- **Commits:**
  - `d992c54`: D1–D5 y L1–L10.
  - `e592086` y `c1cb7fb`: hallazgos del DRY-RUN comparativo.
  - `b1883a0`: solo anotación de tipo.
  - `4eed4c0`: solo tests.
  - `220494b`: este informe.
  - `ab4af1e`, `6068d36`, `4590697` y `b7bb297`: hallazgos de la revisión del PR #222 (REV01–REV07).
- **Origen:** diagnóstico del DRY-RUN legacy del 30-nov-2026 y brief "Resolución integral: respaldos + motor legacy".
- **Estado:** LISTO PARA REVISIÓN. No hay merge ni despliegue: los dos requieren la autorización explícita de Héctor.
- **Privacidad:** el documento no contiene datos personales, correos reales, asuntos reales ni secretos. Todos los fixtures son sintéticos y usan dominios `*.example`.

## 0. FASE 1: respaldos (referencia)

El trabajo de R2 se ejecutó antes y fuera de este PR. La evidencia está fuera de Git, en `/workspace/auditorias/evidencia/retencion_90d_2026-11-30/` dentro de la máquina de trabajo.

**Lifecycle antes:** una sola regla `delete-30d` con `prefix=""` y 30 días para todo el bucket.

**Lifecycle después:**

| Prefijo | Regla | Días |
|---|---|---|
| `db/` | `delete-30d-db` | 30 |
| `logs/` | `delete-30d-logs` | 30 |
| `storage/` | `delete-30d-storage` | 30 |
| `weekly/` | `delete-90d-weekly` | **90** (7 776 000 s) |

Se usó la API de Cloudflare porque la API S3 devolvió Access Denied.

**Integridad:** 69 objetos antes y 69 después, con las mismas claves, tamaños, LastModified y ETag. No se borró ni alteró ningún objeto.

**Efecto:** el semanal más antiguo pasa de caducar el 01-dic-2026 a caducar el 30-ene-2027. Se extiende la vida de ese objeto; ninguna caducidad se adelanta.

**Respaldo administrativo de Auth: BLOQUEADO.** Falta `SUPABASE_ACCESS_TOKEN` en Doppler `donexto/prd`; se revisó el 30-nov-2026 y solo existen `SUPABASE_URL` y `SUPABASE_SECRET_KEY`. No se simuló.

## 1. Causas raíz y resolución

| ID | Causa raíz | Resolución | Estado |
|---|---|---|---|
| D1 | Las frases de seguridad se buscaban como subcadenas sin contexto ("suspicious activity" en consejos, condicionales, negaciones o reactivaciones comerciales). | `assess_security()` evalúa la cláusula: condicional, consejos, negación gobernada, afirmación de detección, instrucción al usuario y remitente promocional o de reactivación. La alerta sigue ganando si hay una pregunta directa **y** una detección afirmada cuyo objeto es un riesgo; "We noticed *inactivity*" no cuenta. Una mención informativa o ambigua sin caso pasa a `notice`, sin crear caso. | Corregido |
| D2 | Cualquier remitente con dirección válida iba a `review` (60.5 % del corpus). | `review` solo con una señal explícita (`_review_signal`): etiqueta personal, conversación, pregunta, proveedor de consumo sin pie masivo, transacción, cita, trámite oficial, incidente, urgencia operativa/cobranza/salud, saldo pendiente o reembolso sin confirmar. Brain V1 conserva el contrato previo (`unknown_sender_review=True`). | Corregido |
| D3 | `last_activity_at` se sobrescribía con la fecha del mensaje vinculado, así que vincular un histórico la hacía retroceder. | `monotonic_activity()` solo avanza. Se escribe con una actualización condicional aparte (compare-and-set sobre el valor leído) dentro del RPC CONC-01 existente. Un acuse automático o un aviso informativo no cuentan como actividad. No requiere migración. | Corregido |
| D4 | Un mensaje propio desde otro buzón se descartaba aunque perteneciera a un caso abierto. | Con caso existente se vincula como evidencia (`review`, sin cambiar estado ni `waiting_on`); sin caso, sigue sin crear caso. La consulta de buzones propios se filtra por workspace y **falla cerrada**. | Corregido |
| D5 | La clave de evento usaba la "marca" (primera etiqueta), así que `x.com` y `x.ai` daban `x:` y `facebookmail` no se agrupaba con `facebook`. | `event_domain()` usa el dominio registrable, con alias explícitos (`facebookmail.com→facebook.com`, `twitter.com→x.com`). La clave legada solo se consulta si el dominio del solicitante coincide. | Corregido |
| L1 | Un enviado aislado no crea caso. | Contrato documentado y probado. | Contrato |
| L2 | Aislamiento usuario/workspace/buzón. | Todas las rutas vuelven a verificar el alcance en Python (hilo, cabeceras, evento, asunto). Un evento entre buzones exige destinatarios conocidos y coincidentes (`metadata.event_recipients`). | Corregido + probado |
| L3 | Sin cabeceras no se infiere relación por asunto. | Contrato. Solo References/In-Reply-To dentro del alcance vinculan, y se registra el mecanismo. | Contrato |
| L4 | Hilo fragmentado o desordenado. | El lote se procesa en orden cronológico (L10) y el resultado es idéntico al ordenado. | Corregido |
| L5 | Privacidad de fixtures. | Test que exige dominios ficticios en todos los fixtures. | Probado |
| L6 | La ventana de 7 días era deslizante solo sobre `last_activity_at`, y una fecha inválida saltaba la ventana (falla abierta). | La ventana es simétrica sobre `[opened_at−7d, last_activity_at+7d]`, con límite inclusivo. Una fecha inválida no agrupa (falla cerrada). No se fusionan dos casos existentes que una ventana puente toque (documentado). | Corregido + contrato |
| L7 | El motor no cierra casos. | Contrato: solo escribe `new` al crear y nunca cambia ni cierra estados. Un caso cerrado no se vincula. Matriz 4×4 probada. | Contrato |
| L8 | Los acuses automáticos de un caso se perdían o se trataban como actividad. | Un acuse automático se vincula como evidencia solo con un mecanismo fuerte (hilo o cabeceras), sin cambiar estado, prioridad ni actividad. | Corregido |
| L9 | "pagada" se detectaba dentro de "impagada"; "reembolso" se trataba como saldado. | `receipt_kind()` tipifica el mensaje (`zero_balance`, `pending`, `refund`, `refund_open`, `paid`, `cancelled`, `acknowledgment`, `receipt`). Un comprobante saldado no crea caso (aviso), un saldo pendiente va a revisión y un reembolso no afirmado va a revisión. | Corregido |
| L10 | El orden de entrada cambiaba el resultado (selección `desc`). | Se mantiene la selección `desc`+`limit` de producción, pero el lote se procesa en orden cronológico ascendente: el resultado es idéntico en orden ascendente, descendente y aleatorio. Entre lotes distintos, el orden sigue importando (contrato fijado por un test). | Corregido + contrato |

**Jerarquía de correlación**, de mayor a menor:

1. Hilo del mismo buzón.
2. Cabeceras In-Reply-To/References dentro del alcance.
3. Clave de evento (dominio registrable, ventana de 7 días, destinatarios compatibles).
4. Asunto corroborado.

Cada vínculo guarda `link_mechanism` en el evento.

## 2. Matriz de regresión (FASE 5)

Todas las pruebas están en `backend/tests/test_motor_legacy_correcciones.py`, salvo que se indique otra cosa. Cuando "Obtenido" dice "= esperado", la prueba se ejecutó y pasó en `b7bb297`.

| ID | Cat. | Entrada (sintética) | Esperado | Obtenido | Prueba | Estado | Defecto |
|---|---|---|---|---|---|---|---|
| S01–S05, S08 | 1 Seguridad | "Detectamos un inicio de sesión sospechoso… ¿Fuiste tú?" y variantes | `action_required`, caso | = esperado | `test_d1_alerta_real_requiere_accion` (8) | PASA | D1 |
| S09–S11 | 1 Seguridad | Mención negada, condicional o de consejos | `notice`, sin caso | = esperado | `test_d1_mencion_informativa_negada_o_ambigua_no_crea_caso` (6) | PASA | D1 |
| S06, S07, ADV07 | 1 Seguridad / 3 Promoción | Reactivación comercial "We noticed inactivity… Confirm activity" | No es alerta | = esperado | `test_d1_s06…`, `test_d1_s07…`, `test_adv07…` | PASA | D1 |
| S13, ADV08 | 1 Seguridad | Remitente promocional con detección afirmada de riesgo | `alert` | = esperado | `test_d1_s13…`, `test_adv08…` | PASA | D1 |
| ADV01, ADV02 | 1 Seguridad | "No reconocemos este dispositivo: detectamos…"; "no…, pero detectamos" | `alert` (sin falso negativo) | = esperado | `test_adv01…`, `test_adv02…` | PASA | D1 |
| I03, I16 | 2 Informativo | Novedades sin solicitud; correo vacío | `informational` | = esperado | `test_d2_matriz_de_senales` | PASA | D2 |
| I06, I02 | 3 Promoción | Boletín; proveedor de consumo con pie masivo | `promotional` / `informational` | = esperado | `test_d2_matriz_de_senales`, `test_d2_i02…` | PASA | D2 |
| I08, C01 | 4 Compras | Pedido confirmado; "Gracias por tu compra" | `informational`, sin caso | = esperado | `test_d2_matriz_de_senales`, `test_matriz_compras_y_reservas` | PASA | D2 |
| I09 | 5 Facturas | "Adjuntamos la factura F-… por $1,200.00" | `review` | = esperado | `test_d2_matriz_de_senales` | PASA | D2 |
| I10, L9 | 6 Pagos | Pago recibido / saldo pendiente / pago parcial | `notice` / `review` / `pending` | = esperado | `test_l9_*`, `test_d2_matriz_de_senales` | PASA | L9 |
| L9 (13), ADV09 | 7 Recibos | Saldo $0, impagada, reembolso procesado o solo mencionado, acuse | Tipo correcto; un reembolso no afirmado pide revisión | = esperado | `test_l9_tipos_de_recibo`, `test_adv09_*` | PASA | L9 |
| R01, R02 | 8 Reservas | Reservación confirmada; reservación con pago pendiente | `notice` sin caso; `action_required` con caso | = esperado | `test_matriz_compras_y_reservas` | PASA | D2 |
| I13, F12 | 9 Seguimiento | "Seguimiento a nuestra conversación" | `review` | = esperado | `test_d2_matriz_de_senales` | PASA | D2 |
| I01, I20, D4-O05 | 10 Respuesta humana | Persona en proveedor de consumo; respuesta en una conversación | `review` / vincula al caso | = esperado | `test_d2_i01…`, `test_d2_i20…`, `test_d4_o05_o08…` | PASA | D2/D4 |
| L8 (5), ADV05 | 11 Acuse automático | Acuse dentro del hilo de un caso; acuse que solo coincide por asunto | Evidencia sin cambios; no vincula | = esperado | `test_l8_*`, `test_adv05…` (4) | PASA | L8 |
| L1, O03 | 12 Enviados | Enviado aislado; enviado dentro de un caso | Sin caso; espera al tercero sin cerrar | = esperado | `test_l1_*`, `test_d4_o03…` | PASA | L1/D4 |
| O01, O02, O06, ADV03 | 13 Propios | Mensaje propio con caso o sin caso; error al leer buzones | Evidencia sin cambio de estado; sin caso; **falla cerrada** | = esperado | `test_d4_*`, `test_adv03…` | PASA | D4 |
| L6, S12 | 14 Duplicados | Mismo mensaje dos veces; mismo aviso en dos buzones | Un solo caso | = esperado | `test_l6_mismo_mensaje_no_duplica_alerta`, `test_d1_s12…` | PASA | L6/D1 |
| L3 | 15 Correlación | Solo References; mismo asunto sin cabeceras | Vincula con mecanismo; no inventa | = esperado | `test_l3_*`, `test_case_grouping.py` | PASA | L3 |
| D5 (15) | 16 Eventos | `x.com`/`x.ai`, `facebookmail`, marcas distintas, clave legada | Claves por dominio registrable | = esperado | `test_d5_*` | PASA | D5 |
| F01–F12, L6 | 17 Fechas | Histórico tras reciente, límite de 7 días exacto y +1 s, fecha inválida, microsegundos y zonas | Actividad monotónica; ventana inclusiva; inválida falla cerrada | = esperado | `test_d3_*`, `test_l6_*`, `test_adv06…` | PASA | D3/L6 |
| D11 | 18 Ambigüedad | Mención de seguridad ambigua; correo ambiguo con Brain V1 | `notice`; Brain sigue en `review` | = esperado | `test_d1_assess_security_tipos`, `test_d2_brain_v1…` | PASA | D1/D2 |
| F08, L10 | 19 Idempotencia | Reprocesar el mismo lote | Mismo estado del caso, sin duplicados | = esperado | `test_d3_f08…`, `test_l10_procesamiento_repetido…` | PASA | D3/L10 |
| L2 (6), ADV04 | 20 Aislamiento | Dos workspaces con mismo remitente/asunto/evento; cliente que devuelve filas ajenas | Nunca vincula fuera del alcance | = esperado | `test_l2_*`, `test_adv04…` | PASA | L2 |
| L10-asc, L4 | 21 Orden cronológico | Lote ascendente; hilo fragmentado | Resultado de referencia | = esperado | `test_l10_resultado_identico…`, `test_l4_l10…` | PASA | L10 |
| L10-desc | 22 Orden inverso | Lote descendente; lotes separados en orden inverso | Idéntico dentro del lote; diferencia entre lotes documentada | = esperado | `test_l10_resultado_identico…`, `test_l10_diferencia_legitima…` | PASA | L10 |
| L10-rand1..3 | 23 Orden aleatorio | Tres permutaciones aleatorias con semilla fija | Idéntico al ascendente | = esperado | `test_l10_resultado_identico…` (5) | PASA | L10 |
| L7 (16+2) | Estados | Matriz 4×4 de estado × tipo de mensaje; caso cerrado | Nunca cambia ni cierra; cerrado no vincula | = esperado | `test_l7_*` | PASA | L7 |

**Control negativo:** los 186 tests del archivo nuevo, ejecutados sobre `main` `03d4ab3`, dan **115 fallan / 71 pasan**. Si se retira el orden cronológico de L10, fallan las 4 permutaciones. Con eso se confirma que los tests detectan los defectos.

## 3. Pruebas ejecutadas

| Suite | Resultado |
|---|---|
| `test_motor_legacy_correcciones.py` (nuevo) | **186 passed** |
| Suite completa de backend (entorno igual al de CI) | **1181 passed, 93 skipped, 7 xfailed**, 154 subtests passed. Antes: 995 passed / 93 skipped / 7 xfailed. |
| Integración con Postgres real (CONC-01, PG 17 local desechable) | **49 passed**: 1230 passed y 44 skipped en total. Los 44 omitidos son pruebas R3/CONTACTS que exigen `R3_TEST_ALLOW_LOCAL_DB` y no tocan el motor. No se ejecutaron. |
| `eval_brain.py --flag both --check` | OK. Aceptación ON 12/12. |
| Lint (ruff, configuración por defecto; el repo no lo define en CI) | Se corrigieron los hallazgos nuevos de import y uso. Persisten avisos de estilo no bloqueantes (UP017, SIM102, B008 en tests). |
| Tipos (mypy en los 3 módulos cambiados) | Los mismos 4 errores que en `main`, preexistentes en `brain_v1/analyzer.py` y `case_engine.py`. Ninguno nuevo. |
| Frontend | No aplica: no hay cambios de frontend. |

## 4. Métricas

### 4.1 Corpus sintético de evaluación (167 correos), flag OFF

| Métrica | Antes | Después |
|---|---|---|
| review_rate | 0.605 | **0.305** |
| triage_accuracy | 0.365 | **0.575** |
| case_precision / case_recall | 0.81 / 0.407 | 0.81 / 0.407 |
| false_pending (FP) | 1 | 1 |
| wrong_merges | 3 | 3 |
| protected_lost (FN) | 8 | 8 |
| invented_dates / duplicados | 0 / 0 | 0 / 0 |

La 0.407 de recall no cambia: con el flag OFF el motor legacy no extrae obligaciones estructuradas, y eso queda fuera del alcance. Con el flag ON (Brain V1) todas las métricas son idénticas antes y después: precision 0.967, recall 0.983, protected_lost 0.

### 4.2 DRY-RUN comparativo de solo lectura sobre los datos actuales

El 30-nov-2026, de 15:50 a 15:51 UTC-6, se ejecutó el motor de `353ddb9` frente al de `b7bb297` sobre los mismos 1 633 mensajes, en memoria. Las ejecuciones previas sobre `d992c54`, `e592086`, `c1cb7fb`, `ab4af1e`, `6068d36` y `4590697` se conservan.

**Garantía de solo lectura:**

- Cliente de solo lectura con 0 intentos de escritura y 0 peticiones HTTP distintas de GET.
- Sockets bloqueados en los procesos que simulan.
- Hashes SHA-256 de 6 tablas idénticos antes y después (`db_unchanged=true`).
- La copia temporal se borró.

| Métrica | Antes (353ddb9) | Después (rama) |
|---|---|---|
| action_required (accionables) | 16 | **5** |
| review | 459 | **155** |
| notice | 483 | 505 |
| informational | 126 | 418 |
| automated / promotional / social / waiting_external | 500 / 21 / 24 / 4 | 501 / 21 / 24 / 4 |
| Casos nuevos | 5 | **2** |
| Vínculos nuevos | 8 (a un caso de alerta débil) | 3 (acuses automáticos en el hilo de un caso real, como evidencia) |
| Casos de seguridad falsos positivos | 1 (reactivación comercial) | **0** |
| Casos de seguridad débiles (aviso de inicio de sesión sin pregunta directa) | 2 (10 mensajes) | **0**: los 10 quedan como `notice` visible |
| Casos cuya actividad retrocede | 1 | 1 |
| Vínculos fuera de alcance / errores | 0 / 0 | 0 / 0 |

Sobre "casos cuya actividad retrocede": es un caso **preexistente en producción** cuya `last_activity_at` ya es anterior a sus mensajes. El motor no repara datos porque no escribe en producción; D3 impide nuevas regresiones.

**Precisión de casos de seguridad,** según el juicio del diagnóstico:

- Antes: 1 caso sólido + 1 obsoleto de 5.
- Después: los mismos 2 de 2.
- Se pierde 0 de los válidos.

**Transiciones de categoría:**

| De → A | Mensajes |
|---|---|
| review → informational | 292 |
| review → notice | 12 |
| action_required → notice | 10 (avisos de inicio de sesión) |
| action_required → automated | 1 (reactivación) |

De las 292 que pasan de review a informational, la mayoría es correo comercial masivo. En la revisión manual se identificaron FN potenciales y se corrigieron, con prueba cada uno:

- reembolso no afirmado;
- caída o respaldo fallido;
- cobranza;
- suspensión de servicio;
- mensaje de consultorio.

Quedan como riesgo residual para el auditor (sección 6):

- códigos de verificación y mensajes del propio sistema;
- un "continúe su solicitud";
- notificaciones bancarias genéricas;
- avisos de inicio de sesión sin palabras de riesgo;
- 73 mensajes que solo eran revisión por el `?` de la query de una URL (REV05): enlaces de acceso y confirmación de cuenta del propio sistema, bolsas de empleo, ofertas de liquidación de deuda de un despacho de cobranza y boletines.

## 5. Revisión adversarial

| ID | Hallazgo | Corrección | Test |
|---|---|---|---|
| ADV01 | La ventana fija de negación producía un falso negativo ("No reconocemos…: detectamos…"). | Negación gobernada en la cláusula | `test_adv01` |
| ADV02 | "no…, pero detectamos" se anulaba. | Exclusión de "pero/but" | `test_adv02` |
| ADV03 | La lectura de buzones propios fallaba abierta y no filtraba por workspace. | Filtro por workspace; un error levanta excepción y el lote se omite | `test_adv03` |
| ADV04 | Un cliente "mentiroso" devolvía filas de otro alcance. | Verificación de alcance en todas las rutas | `test_adv04` |
| ADV05 | Un acuse se vinculaba con un mecanismo débil. | Solo hilo o cabeceras | `test_adv05` (4) |
| ADV06 | Orden con microsegundos o zonas mixtas. | Clave UTC | `test_adv06` |
| ADV07–08 | (DRY-RUN) "We noticed inactivity" activaba la excepción de alerta promocional. | `_risk_assertion()` exige un objeto de riesgo | `test_adv07`, `test_adv08` |
| ADV09 | (DRY-RUN) Una mención de "reembolso" contaba como saldado. | `refund_open` va a revisión | `test_adv09` (6) |
| ADV10 | (DRY-RUN) Urgencia operativa, cobranza o salud bajaban a informativo. | `REVIEW_URGENT_TERMS`; "sin embargo" no dispara | `test_adv10` (6) |
| — | Fecha inválida: la ventana de evento fallaba abierta. | Falla cerrada | `test_l6_fecha_invalida…` |
| REV01 | (Bugbot, PR #222) Una nota propia urgente escalaba el recordatorio, el riesgo y la prioridad del caso. | `process_message(escalate=False)` para la evidencia propia (D4) | `test_rev01` |
| REV02 | (Bugbot) "any" contaba como negador ("review any suspicious activity"). | Se retira `any` | `test_rev02` (3) |
| REV04 | (Bugbot) Una nota propia vinculada generaba un evento de severidad 2+ (y notificación). | Evento "Nota propia vinculada" con nivel 1 | `test_rev04` |
| REV05 | (Bugbot) El `?` de la query de una URL contaba como pregunta y evitaba el aviso de recibo. | `_has_question()` ignora las URLs | `test_rev05` (2) |
| REV06 | (Bugbot) Al quitar la URL se perdía el `?` final de una pregunta pegada al enlace. | Un `?` seguido de espacio o fin siempre es pregunta | `test_rev06` (2) |
| REV07 | (Bugbot, baja) Una query de URL cortada justo en el límite de 800 caracteres contaba como pregunta. | El `?` se evalúa contra el texto completo, no contra el corte | `test_rev07` |
| REV03 | (Bugbot) "recibo" (verbo) y "comprobante de domicilio" contaban como recibo. Un comprobante tapaba una respuesta humana. | Solo sustantivo de operación. La conversación humana gana. | `test_rev03` (6) |

## 6. Riesgos residuales (documentados, no ocultos)

1. **Carrera en D3:** con dos trabajadores simultáneos, el compare-and-set puede perder un avance, pero nunca retrocede. `source_count` puede perder un incremento. La creación concurrente de casos duplicados es preexistente.
2. **D5:** la misma entidad en dominios de distintos países no se agrupa sin alias.
3. **L6:** dos casos existentes que una ventana puente toque no se fusionan.
4. **L10:** entre lotes distintos, el orden sigue importando (contrato fijado por un test).
5. **Encabezados falsificados:** un To/References falsificado o una dirección propia suplantada dentro de un hilo pueden vincular evidencia. Nunca cambian el estado. Es una clase preexistente.
6. **D2:** las categorías listadas en la sección 4.2 bajan a `informational`. Son visibles, pero sin marca de revisión.
7. **Datos existentes:** el motor no corrige `last_activity_at` ya incoherentes en producción.
8. **Sin cierre:** el motor no cierra casos (L7). La alerta de 2023 seguiría abierta como `new` hasta que alguien la revise.

## 7. Rollback

**Motor:**

- Antes del merge, basta con cerrar el PR.
- Después del merge: `git revert -m 1 <SHA del merge>` y desplegar el revert.
- Sin migraciones: no hay nada que revertir en la BD.
- No se revierten datos de producción, no se cierran ni borran casos, no se tocan buzones y no se reimporta.
- `BRAIN_V1_ENABLED` y `CONTACTS_V1_ENABLED` siguen en `false`.
- `HMS_CASE_ENGINE_ENABLED=false` detiene `process_pending_messages` como interruptor inmediato.

**R2:**

- Reponer `lifecycle_antes.json` mediante un PUT de la API de Cloudflare, sin borrar objetos.
- Confirmar con un GET.
- Impacto: `weekly/` vuelve a caducar a los 30 días.

## 8. Evidencia (fuera de Git, sin datos personales en el repo)

Todo bajo `/workspace/auditorias/evidencia/correcciones_motor_2026-11-30/`:

- `antes/`: evaluación base, y la suite nueva ejecutada sobre `main` (100 fallan / 70 pasan).
- `despues/`: evaluación y suite completa (con y sin Postgres local).
- `dryrun/`: guion, cliente de solo lectura y resultados `d992c54`, `e592086`, `c1cb7fb`, `ab4af1e`, `6068d36`, `4590697` y final `b7bb297`. Ninguna ejecución sobrescribió otra.

## 9. Estado de cierre (30-nov-2026, UTC-6)

Esta sección se añade **sin modificar** las secciones 0–8: cifras, resultados, conclusiones y limitaciones quedan como se registraron. Su único fin es dejar constancia del estado posterior a la integración.

### 9.1 Integración y despliegue

| Hecho | Valor | Tipo de evidencia |
|---|---|---|
| PR #222 | Integrada en `main` con merge commit el 30-nov-2026 a las 16:01 (UTC-6). Head de la rama: `f79ba30`. | Verificado directamente por el ejecutor el 30-nov (`gh pr view`: `state=MERGED`, `mergedAt=2026-11-30T22:01:18Z`). |
| Commit de integración | `6228914aac706f9c6d7821afec7be63169343eb0` | Verificado directamente: `git fetch` muestra `origin/main` = `6228914`. |
| Despliegue Railway | Servicio `hms-ai-assistant`, entorno production, deployment `d4056b64-40a1-4ce9-9e72-005faefe17e8`, estado **SUCCESS**, commit `6228914`. | Verificado directamente el 30-nov a las 16:02 (UTC-6) con una consulta de solo lectura (lista de deployments) y los logs de arranque ("Application startup complete"). |
| Health | `GET https://api.donexto.com/health` → **HTTP 200**, `status: ok`, `version: 0.4.6`. | Verificado directamente el 30-nov a las 16:03 (UTC-6). |
| Correcciones D1–D5 y L1–L10 | Integradas en `main` (`6228914`) según las secciones 1 y 2. | Contenido del merge (verificado); el comportamiento está documentado en las secciones 2–4. |
| Pruebas, métricas y DRY-RUN | Conforme a las secciones 3 y 4. Antes del merge: CI en `f79ba30` en verde (test, Bugbot, Security Reviewer). | Reportado en este informe; la evidencia está fuera de Git. |

En este cierre documental **no** se repitió ninguna verificación: no se corrieron pruebas ni DRY-RUN y no se consultó Railway, Supabase ni R2.

**Nota de trazabilidad:** la sección 8 menciona "100 fallan / 70 pasan" para `antes/`. Corresponde a una corrida intermedia de 170 tests. La cifra final del control negativo, con 186 tests, es **115 fallan / 71 pasan**, como indica la sección 2. Ambas corridas están en `antes/`.

### 9.2 Qué no se hizo (declaración del ejecutor)

- **BRAIN_V1:** la variable **no se modificó**. Su valor **no se leyó** en esta integración para no exponer variables del entorno. Según la configuración previa documentada, permanece **OFF**. No se presenta como verificado el 30-nov. Lo mismo aplica a CONTACTS_V1 (`CONTACTS_V1_ENABLED=false` según la configuración previa).
- No se tocaron las variables de entorno: el despliegue lo disparó solo el commit en `main`.
- No hubo migraciones (la 20261127_001 incluida).
- No se reimportaron correos ni se modificaron datos de producción. El DRY-RUN comparativo fue de solo lectura (sección 4.2).
- No se ejecutó `_recover_recent_unprocessed`.
- No se tocaron buzones, R1 ni EVAL-01.

### 9.3 Respaldos

- **Retención R2:** `db/` 30 días, `logs/` 30 días, `storage/` 30 días y `weekly/` 90 días. Detalle en `docs/ops/RESPALDO_INTEGRAL.md` y en la sección 0.
- **Respaldo administrativo de Supabase Auth:** sigue **PENDIENTE (BLOQUEADO)** por falta de `SUPABASE_ACCESS_TOKEN` en Doppler `donexto/prd`. No se simuló ni se generó evidencia sustituta.

### 9.4 Riesgos residuales conservados (sin cambios respecto de la sección 6)

1. Bajo concurrencia, el compare-and-set de D3 puede perder una actualización de actividad, sin retroceso.
2. `source_count` puede perder un incremento, y la creación concurrente de casos puede duplicar (preexistentes).
3. La misma entidad en dominios de distintos países no se agrupa sin alias.
4. Casos puente: dos casos existentes que una ventana toca no se consolidan.
5. Entre lotes distintos, el orden sigue importando.
6. Headers falsificados pueden contribuir a vincular evidencia, nunca a cambiar estado.
7. 292 mensajes pasan de `review` a `informational` en el DRY-RUN final. Siguen visibles, pero sin marca de revisión. La composición está en la sección 4.2.
8. Los datos inconsistentes preexistentes en producción no se corrigen.
9. La alerta de 2023 sigue abierta: el motor no cierra casos (L7).

### 9.5 Rollback

Sin cambios respecto de la sección 7. Con el merge ya hecho:

- `git revert -m 1 6228914` y desplegar, o hacer rollback en Railway al deployment anterior `a12f46c1` (commit `03d4ab3`).
- Sin reversión de datos, sin migraciones, sin cerrar ni borrar casos.
- `HMS_CASE_ENGINE_ENABLED=false` funciona como interruptor.

### 9.6 Dictamen

- **Motor legacy:** CERRADO Y VERIFICADO. La integración, el despliegue y el health se verificaron el 30-nov; las pruebas y métricas, según la evidencia registrada.
- **Respaldos:** retención `weekly/` a 90 días verificada; respaldo administrativo de Auth BLOQUEADO (falta `SUPABASE_ACCESS_TOKEN`).
