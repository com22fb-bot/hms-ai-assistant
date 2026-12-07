# DON-17 / Ronda 2D — Cierre de OBS-RUTAS-DIRECTAS (PR #225)

Para: LSCA Héctor M. Salcido Roacho · Auditor: GPT-6 · Ejecutó: Grok (en el rol asignado a Cursor)
Fecha: 7 de diciembre de 2026, hora CDMX · Estado: **LISTO PARA REVISIÓN**. Sin merge, sin despliegue, sin migraciones en producción, sin escrituras en Supabase de producción, sin buzones reales, flags sin tocar.

## A. Identificación

| Dato | Valor |
|---|---|
| PR | https://github.com/com22fb-bot/hms-ai-assistant/pull/225 (OPEN, MERGEABLE al inicio) |
| Rama | `fix/motor-legacy-ronda2b-concurrencia` |
| HEAD inicial | `d6a9039f51164f3787d60f18f2505f0af88bd5e2` (traspaso Grok→Cursor del 3-dic, solo docs; hijo directo de `c96db790`, cierre de 2C). No hubo commits concurrentes; se avanzó por fast-forward, sin force-push. |
| CI al inicio (d6a9039) | test SUCCESS · Bugbot NEUTRAL · Approval SUCCESS · Security SUCCESS |
| Commits | `2a2f9c43e60e5eb243e8d8fb73a9707e5cd3486e` (corrección) · `f02ea7f95bccd57360c5f9f46165b84e775dd8ee` (informe v1) · `f538c84bdf7905771aabeff17ef4ed390be2e82b` (hallazgo 1 de Bugbot) · `7ce294b08b1c78d63fc0c0c145f9780475c97c5b` (hallazgo 2 de Bugbot; **último commit de código**) · commit final: solo este informe (su SHA va en la entrega) |

Archivos modificados en la ronda (`d6a9039..HEAD`):

- `backend/app/services/case_engine.py`: candado en `process_message` y `process_pending_messages` protegida.
- `backend/app/services/message_rules_service.py`: la aplicación de reglas pasa por la vía protegida.
- `backend/app/services/conc01_fenced_writes.py`: `release_claim_payload`.
- `backend/tests/conc01/test_conc01_ronda2d_pg.py` (nuevo, 26 pruebas PG17).
- `backend/tests/test_conc01_ronda2d_rutas.py` (nuevo, 7 candados sin BD que también corren en CI).
- `backend/tests/conc01/pgclient.py`: `.range()` como en postgrest-py, solo para pruebas.
- `backend/tests/fake_supabase.py` y `backend/tests/test_p0_write_paths_isolation.py`: los falsos en memoria declaran `conc01_direct_writes_ok = True` como atributo de clase.

Migraciones: **ninguna nueva**. Siguen en el repo 20261130_001 y 20261130_002, sin aplicar en producción.

## B. Inventario de rutas de escritura

Método: búsqueda de `.insert/.update/.upsert/.delete/.rpc` en `backend/app` sobre `intelligent_cases`, `case_messages`, `case_events`, `case_notifications`, `case_participants`, `organizational_patterns` y `communication_messages`. Cada llamada se siguió desde su punto de entrada hasta la sentencia efectiva. Una ruta no se da por protegida porque quien la llama use BufferedClient: se revisó qué cliente llega a la escritura SQL. Las únicas funciones que crean o vinculan casos del motor legacy son `case_engine.process_message` y las que llama: `create_case_event`, `create_notification` del event_engine, `register_pattern` y `_upsert_participant`.

**Quién llama a `process_message`.** Lo fija la prueba AST `test_inventario_de_llamadas_a_process_message_solo_con_buffer`:

| # | Ruta / función | Punto de entrada | Tablas | Tipo | ¿RPC/BufferedClient? antes → ahora | Riesgo C1–C4 antes | Acción |
|---|---|---|---|---|---|---|---|
| R1 | `safe_case_classifier.classify_pending_messages` → `process_message(client=wclient)` | api de clasificación segura, importación y sincronización | casos, eventos, notificaciones, vínculos, participantes, patrones, mensaje | insert / update / insert_guarded / update_atomic | Sí → Sí | Cubierto desde 2B/2C | Regresión C1–C4 repetida |
| R2 | `case_engine.process_pending_messages` → `process_message(client=client)` | `api/cases.py:44` (POST procesar), `api/gmail.py:199,236`, `gmail_sync_job_service.py:399` (cuando `HMS_CASE_ENGINE_ENABLED` es verdadero) | igual que R1 | escritura **directa** por PostgREST | **No → Sí** | C1, C2, C3 y C4 abiertos, además de procesar dos veces el mismo mensaje | **Corregida** |
| R3 | `message_rules_service._apply_rule_to_message` (rama `action_required`) → `process_message(client=client)` | `api/messages.py` (alta de regla → `apply_rule_to_existing`, también en segundo plano), `automatic_mail_scheduler.py` y `guided_import_job_service.py` (`apply_active_rules_to_unprocessed_messages`) | igual que R1 | escritura **directa** | **No → Sí** | C1–C4 abiertos | **Corregida** |

**Otras escrituras en las tablas del motor.** Se clasifican sin cambios:

| # | Ruta | Entrada | Tablas / columnas | Por qué no afecta C1–C4 | Clasificación |
|---|---|---|---|---|---|
| X1 | `brain_v1/engine.classify_pending_messages_v1` (engine.py:332–474, 549) | R1, solo con `BRAIN_V1_ENABLED` verdadero (por omisión "false", `brain_v1/__init__.py:12`) | intelligent_cases, case_messages, mensaje | Ruta **inactiva**: el flag está apagado y no se activó. Escribe directo. | NO APLICA mientras el flag siga apagado. Riesgo abierto OBS-R2D-BRAINV1 |
| X2 | `case_repository.update_case` (:281) y `case_user_actions.apply_case_action` (:139) | `api/cases.py` (acciones del usuario) | intelligent_cases: status, priority, waiting_on, owner, due_at, summary, resolved_at, metadata | No crean casos ni tocan source_count, reminder_count, risk_score ni last_activity_at. El usuario decide y gana la última escritura. | NO APLICA |
| X3 | `message_rules_service._unlink_message_cases` (:257–278) y la rama de regla no accionable | reglas | borra case_messages e intelligent_cases sin evidencia; actualiza el mensaje | Borrado por decisión del usuario. No crea casos ni altera contadores. Si un vínculo concurrente apunta a un caso que ya se borró, la RPC lo rechaza por FK o alcance y se reintenta. | NO APLICA. Riesgo menor OBS-R2D-UNLINK |
| X4 | `reclassification_service` (:169–185) | reinicio administrativo de la cuenta | borra casos y patrones; reabre mensajes | Mantenimiento explícito. Después, los mensajes pasan por R1/R2. | NO APLICA |
| X5 | Ingesta: `gmail_sync.py:662`, `gmail_full_sync.py:317`, `microsoft_import.py:492`, `yahoo_import.py:741/750` | sincronización e importación | insert en communication_messages (`case_processed=false`) | Mensaje nuevo, sin caso. | NO APLICA |
| X6 | `ai_analyzer.py:1189` (`ai_processed`) y `push_service.py:497` (`push_notified_at`) | análisis y push | columnas del mensaje ajenas al motor | No tocan casos. | NO APLICA |
| X7 | `event_engine.create_case_event` / `create_notification`, `learning_engine.register_pattern`, `case_engine._upsert_participant` | **solo** desde `process_message`, con el cliente que este recibe. X2 llama a `create_case_event` con cliente crudo, pero solo inserta el evento. | eventos, notificaciones, patrones, participantes | Dentro de R1/R2/R3 van todas en la transacción de la RPC. `occurrences` y `message_count` son leer+1, no invariantes C1–C4. | PROTEGIDA (transaccional). Riesgo menor OBS-R2D-CONTADORES-AUX |

Recorrido hasta la persistencia, en R2 y R3 corregidas: punto de entrada → `_claim_message_token`, que hace UPDATE condicionado y confirmación (testigo `classifying:<uuid>`) → `BufferedClient`, que no escribe y acumula operaciones → `process_message` emite `insert_guarded` (hilo y `event_key`), `update_atomic` (Increment/Greatest) y los inserts hijos → marca final → `commit_fenced` → `public.conc01_commit_message`. Esta toma el bloqueo `FOR UPDATE` del mensaje, valida testigo, cuenta y workspace, toma los advisory locks de hilo y luego de `event_key`, hace la comprobación posterior al bloqueo, aplica todo o nada y responde 40001 ante un caso concurrente.

## C. Correcciones

1. **R2: `case_engine.process_pending_messages`** (`case_engine.py:1400–1570`).
   - Defecto: llamaba a `process_message` con el cliente crudo. Hacía la lectura y después escribía por separado (INSERT del caso, `source_count = leído + 1`, compare-and-set de la actividad), sin reclamar el mensaje. Dos disparos simultáneos (sincronización y API) procesaban el mismo mensaje dos veces y dejaban casos duplicados por hilo o por `event_key`, casos huérfanos e incrementos perdidos. El control negativo lo demuestra.
   - Solución: por cada mensaje se reclama (`:1498`), se acumula en `BufferedClient`, se restauran `triage_*` (`release_claim_payload`) y se confirma en una sola RPC (`:1519`). Ante cualquier error, 40001 y 23505 incluidos, la transacción no aplica nada y se libera la reclamación solo si sigue siendo propia (`:1546`). El mensaje queda pendiente para la siguiente pasada, como antes. Ese es el reintento controlado. Si la liberación falla, el mensaje espera a que venza el lease (falla cerrado).
   - El SELECT ahora trae `triage_category`, `triage_reason` y `triaged_at` para restaurarlos.
   - La respuesta suma `rejected`, `skipped_claimed` y `lost_claims`. Un mensaje rechazado por alcance ya no se cuenta como "vinculado".
2. **R3: `message_rules_service._apply_rule_to_message`**.
   - Defecto: igual que R2.
   - Solución: igual que R2 (`:327`, `:356`). La marca de la regla (`classification_rule_id` y `triage_*`) viaja **dentro** de la misma RPC. Si otro trabajador tiene el mensaje, no se escribe nada y se cuenta como `skipped_claimed`. Ante un error se libera la reclamación (`:367`) dejando la marca de la regla, y el error se propaga como antes.
   - **Hallazgo de Bugbot sobre `2a2f9c4`** («Rule write escapes the claim fence», High), confirmado: la regla escribía directo en el mensaje **antes** de reclamarlo. Así borraba el testigo de otro trabajador, y la restauración de ese trabajador descartaba la clasificación de la regla.
   - Corrección: un mensaje pendiente ya no se escribe antes de reclamarlo. La reapertura de un mensaje **ya procesado** es un UPDATE condicionado a `case_processed=true` (`:323`); esa fila no puede estar reclamada, porque la reclamación exige `false`.
   - **Segundo hallazgo de Bugbot sobre `f538c84`** («Stale flag skips rule reopen», Medium), confirmado: la reapertura dependía del valor leído en memoria. Si otro trabajador terminaba el mensaje entre la lectura y la regla, esta nunca se aplicaba.
   - Corrección: la reapertura condicionada se intenta siempre, sin depender de ese valor, con hasta 3 intentos de reapertura y reclamación separados por 0.2 s, por si otro trabajador tiene el mensaje en ese momento.
   - Prueba: `test_2d_regla_con_lectura_vieja_reabre_el_mensaje_ya_terminado` falla en `f538c84` (`skipped_claimed`) y pasa ahora.
   - Prueba: `test_2d_regla_no_pisa_la_reclamacion_viva_de_otro_trabajador[2 entradas]` falla en `2a2f9c4` (la regla creó el caso y pisó el testigo) y pasa ahora.
   - Efecto funcional: una regla aplicada mientras otro trabajador tiene el mensaje reclamado no lo toca en esa pasada (`skipped_claimed`).
3. **Candado contra regresiones: `process_message`** (`case_engine.py:955–960`).
   - Defecto: cualquier llamada futura con un cliente crudo volvía a escribir directo en silencio.
   - Solución: si el **tipo** del cliente no es BufferedClient (`supports_atomic_ops`) ni un falso en memoria que declare `conc01_direct_writes_ok`, lanza `RuntimeError` **antes** de cualquier lectura o escritura. Una marca puesta en la instancia no basta.
4. **Revisión adversarial**. Defectos encontrados y probados:
   - (a) Mensaje de otra cuenta en un dict forjado: antes la ruta de reglas lo actualizaba y lo reclamaba. Ahora se omite sin tocarlo (`message_rules_service.py:300`, `case_engine.py:1494`).
   - (b) Restaurar un testigo muerto (`classifying:` de una reclamación vencida) lo revalidaría. Ahora nunca se restaura y vuelve a `unreviewed` (`conc01_fenced_writes.py:172`).
   - (c) Una marca forjada en la instancia del cliente no habilita la vía directa.
   - (d) Si falla una búsqueda, todo falla cerrado: una reclamación no confirmada se omite, una RPC ausente o una migración 002 faltante no producen altas, y la liberación fallida espera al lease.
   - Revisado sin defecto nuevo: la regla con workspace ajeno la rechaza la RPC (`claim_lost`), 0 escrituras. En ese caso la reclamación queda hasta que vence el lease, lo que equivale a fallar cerrado.

## D. Pruebas

Entorno: **PostgreSQL 17.12** (Debian 17.12-0+deb13u1) local y desechable en 127.0.0.1:55437, con datos 100% sintéticos (`*.example`). Las pruebas corrieron sin credenciales reales: se quitaron `SUPABASE_*` y `OAUTH_*` del entorno y `SUPABASE_URL` apuntó a un puerto local cerrado.

**Pruebas nuevas en PG17** (`test_conc01_ronda2d_pg.py`): recorren los puntos de entrada reales `process_pending_messages`, `apply_rule_to_existing`, `apply_active_rules_to_unprocessed_messages` y `classify_pending_messages`. Una barrera detiene a cada trabajador en su primera escritura de `intelligent_cases`, después de leer. Cada prueba verifica las invariantes globales: 0 pendientes, 0 vínculos duplicados, 0 casos huérfanos, `source_count` igual al número de vínculos, `last_activity_at` mayor o igual que la última evidencia y 0 reclamaciones atascadas.

| Escenario del brief | Prueba(s) | Rutas |
|---|---|---|
| 1 Mismo hilo, ≥2 trabajadores (C4) | `test_2d_c4_mismo_hilo_dos_trabajadores_un_caso[3 rutas]`, `test_2d_c4_tres_rutas_distintas_mismo_hilo` | R1, R2, R3 (ambas entradas) |
| 2 Mismo `event_key` (C2) | `test_2d_c2_misma_clave_evento_dos_hilos_un_caso[3 rutas]` | R2, R3 |
| 3 Incrementos (C1) y 4 actividad fuera de orden (C3) | `test_2d_c1_c3_incrementos_y_actividad_fuera_de_orden[legacy, reglas_activas]` (4 trabajadores), `test_2d_c1_ruta_legacy_mas_clasificador_mismo_caso` | R1, R2, R3 |
| 5 Hilos distintos sin bloqueo | `test_2d_hilos_distintos_sin_bloqueo_indebido` (0 errores) | R2 |
| 6 y 7 Cuentas y workspaces distintos | `test_2d_cuentas_y_workspaces_distintos_sin_contaminacion` | R2 |
| 8 Destinatarios incompatibles | `test_2d_mismo_buzon_destinatarios_incompatibles_no_se_fusionan` | R2 |
| 9 Caso cerrado y evento nuevo | `test_2d_caso_cerrado_y_evento_nuevo_crea_otro_caso` | R2 |
| 10 40001 y 23505 | `test_2d_conflictos_40001_y_23505_revierten_y_reintentan` | R2 |
| 11 Fallo intermedio | `test_2d_fallo_intermedio_rollback_completo[legacy, reglas_activas]` (Python), `test_2d_fallo_sql_en_la_transaccion_no_deja_parciales` (disparador dentro de la RPC) | R2, R3 |
| Bugbot 2D: la regla no pisa una reclamación viva / lectura vieja | `test_2d_regla_no_pisa_la_reclamacion_viva_de_otro_trabajador[reglas_existentes, reglas_activas]`, `test_2d_regla_con_lectura_vieja_reabre_el_mensaje_ya_terminado` | R3 frente a R2 |
| 12 Entradas forjadas | `test_2d_workspace_ajeno_se_rechaza_sin_escrituras`, `test_2d_mensaje_de_otra_cuenta_no_se_reclama_ni_se_toca`, `test_2d_process_message_sin_cliente_protegido_falla_cerrado`, `test_2d_testigo_vencido_no_se_restaura` | R2, R3 y candado |
| 13 Todas las rutas activas | las anteriores, más la mezcla R1+R2+R3 | R1–R3 |
| Migración faltante o fallida | `test_2d_rutas_directas_sin_002_o_sin_rpc_fallan_cerrado` (rollback a 001, función ausente, reinstalación) | R2, R3 |

**Cinco corridas** de `tests/conc01` completo (C1–C4 de 2B/2C más 2D, 106 pruebas):

| Corrida | Resultado |
|---|---|
| 1 | 106 passed (21.13 s) |
| 2 | 106 passed (21.70 s) |
| 3 | 106 passed (21.75 s) |
| 4 | 106 passed (21.32 s) |
| 5 | 106 passed (21.85 s) |

Las 80 pruebas previas de C1–C4 siguen verdes en las 5 corridas, así que la corrección no rompe las protecciones de 2B y 2C.

**Control negativo**: el mismo archivo de pruebas 2D sobre `d6a9039f51164f3787d60f18f2505f0af88bd5e2`, con el código previo a la corrección.

| Corrida | Resultado |
|---|---|
| 1 | 22 failed, 4 passed |
| 2 | 22 failed, 4 passed |
| 3 | 22 failed, 4 passed |
| 4 | 22 failed, 4 passed |
| 5 | 22 failed, 4 passed |

Fallos observados: 2 casos donde debía haber 1 (C4 y C2, en las tres entradas), casos huérfanos, `source_count` de 10 contra 5 vínculos (mismo mensaje procesado dos veces), 4 contra 5 (incremento perdido), `source_count` distinto del número de vínculos tras un conflicto, escrituras parciales tras un fallo, mensaje de otra cuenta modificado, testigo muerto restaurado y escritura directa sin candado.

Las 2 pruebas del primer hallazgo de Bugbot también fallan sobre `2a2f9c4`, y la del segundo falla sobre `f538c84`. Esa última pasa en `d6a9039`, porque allí la reapertura era incondicional. Las otras 3 que pasan también en la base son las de cuentas y workspaces distintos y la de workspace ajeno (eso ya estaba protegido por `_scope_guard` y la validación de cuenta), además de `c1_c3[reglas_activas]`. En la ruta de reglas, la carrera de la base termina en un 23505 sobre `case_messages`, que aborta el lote antes de que se pierda el incremento. El defecto C1 de esa ruta se ve en el control negativo de R2 y en las pruebas C4/C2 de R3.

**Suite y evaluación:**

- Suite completa del backend: sin PG, **1205 passed**, 150 skipped, 7 xfailed (eran 1198 + 7 candados nuevos; los skipped suben de 124 a 150 por las 26 de PG). Con PG17, **1311 passed**, 44 skipped, 7 xfailed (eran 1278 + 33).
  - Los 44 omitidos con PG son los que exigen PostgREST real (`CONC01_PGRST_URL`), igual que en 2C.
  - Warnings: 3 `PytestUnknownMarkWarning` (`unit`) y 1 deprecación de anyio, ya existentes.
  - Para las 2 pruebas de `test_microsoft_oauth` se definió `FRONTEND_ORIGINS=https://app.donexto.com`, como en CI. No tienen relación con esta ronda.
- `eval_brain --flag both --check`: **Aceptación OK**, con el corpus intacto (sha256 `42481f9a…a364a`, 167 correos). Métricas OFF: precisión **0.958**, recall **0.390**, wrong_merges **0**, protected_lost **8**, triage **0.599**. El JSON completo es **idéntico** al de `d6a9039` salvo `elapsed_s`, así que la métrica de seguridad/códigos sigue en **10/11**. No se cambió corpus, criterio ni umbral.
- CI (GitHub Actions, job `test`): sobre `2a2f9c4`, **SUCCESS** (run 47923010306: 1191 passed, 104 skipped, 7 xfailed). Sobre `f02ea7f`, **SUCCESS** (run 47923505864). Sobre `f538c84`, **SUCCESS** (run 47926097165); Security SUCCESS, Approval SUCCESS, Bugbot NEUTRAL con el segundo hallazgo, ya corregido. Sobre `7ce294b` (último commit de código), **SUCCESS** (run 47928568574: 1191 passed, 107 skipped, 7 xfailed); Security SUCCESS, Approval SUCCESS, Bugbot NEUTRAL con un tercer hallazgo que **queda abierto** (ver sección E, OBS-R2D-BUGBOT-3). El commit final solo cambia este informe; su CI se informa en la entrega.

## E. Seguridad y límites

- **Operaciones productivas: ninguna.** No hubo merge de #224 ni #225, ni despliegue en Railway u otro entorno. No se aplicaron migraciones en producción, no hubo lecturas ni escrituras en Supabase de producción y no se tocaron buzones reales. No se imprimieron ni modificaron secretos, no se tocaron TLS ni RLS, permisos o privilegios. FP-01, FP-02 y FP-03 quedaron intactos y no se abordaron DON-14 ni DON-12.
- **Migraciones:** 001 y 002 sin aplicar en producción y sin cambios. El código final solo emite `insert`, `insert_guarded`, `update` y `update_atomic`, que ya admite 002, así que no hace falta una migración nueva.
  - Orden de aplicación: 20261031_001 → 20261130_001 → 20261130_002. La función es `SECURITY INVOKER` con `search_path = pg_catalog, pg_temp`, `EXECUTE` revocado a public, anon y authenticated, y concedido solo a service_role.
  - Validaciones: testigo, cuenta del mensaje, workspace de la cuenta, hilo y cuenta de la guarda, y alcance de cada fila.
  - Orden de bloqueos: mensaje `FOR UPDATE` → hilo → `event_key`.
  - Con solo 001, las rutas R2 y R3 fallan cerrado (0 altas, mensaje pendiente). Sin la función, 0 escrituras y la reclamación espera al lease. Rollback 002 → 001 probado en PG17.
  - Antes de revertir en producción hay que desplegar primero el código anterior.
- **Flags:** BRAIN_V1 y CONTACTS_V1 no se activaron ni se tocaron (las pruebas los fuerzan a false). `HMS_CASE_ENGINE_ENABLED` no se tocó; su valor en producción no se leyó en esta ronda.
- **Riesgos que siguen abiertos:**
  - OBS-R2D-BRAINV1 (IMPORTANTE, fase posterior): `classify_pending_messages_v1` escribe directo. Hoy está inactiva por flag, y **no debe activarse BRAIN_V1 sin pasarla por la misma vía protegida**.
  - OBS-R2D-CONTADORES-AUX (MENOR): `case_participants.message_count` y `organizational_patterns.occurrences` siguen siendo leer+1 dentro de la transacción. Pueden perder un conteo de estadística, pero no afectan a C1–C4. Requeriría ampliar la RPC.
  - OBS-R2D-UNLINK (MENOR): la desvinculación y el borrado por regla no reclaman el mensaje. Una carrera con una vinculación concurrente termina en un rechazo de la RPC y un reintento. No viola C1–C4.
  - Heredados de 2C: OBS-23505 (ráfagas que se resuelven con N−1 reintentos), `priority`/`waiting_on` con última escritura, tope de 50 en `seen`/`seen_thread` y 20261031_001 en producción sin reconfirmar.
  - **OBS-R2D-BUGBOT-3** (MENOR, **abierto**, no afecta a C1–C4): tercer hallazgo de Bugbot sobre `7ce294b`, «Lost claim leaves message reopened» (Medium). La regla puede reabrir un mensaje ya procesado (`case_processed=false` con la marca de la regla) y luego no obtener la reclamación o recibir `ClaimLost`. En ese caso devuelve `skipped_claimed`, aunque sí escribió la reapertura.
    - Efecto: el mensaje queda **pendiente**, no perdido. La siguiente pasada de R1 o R2 lo procesa por la vía protegida, con la marca de la regla en la lectura. No hay casos duplicados, contadores perdidos ni retroceso de actividad.
    - Lo que falla es el reporte: el conteo dice "nada escrito" cuando sí hubo escritura.
    - Propuesta para la siguiente iteración: contar la reapertura (`reopened_pending`) o restaurarla. Se deja sin corregir en esta entrega para no abrir otra iteración de código sin el dictamen de GPT-6.
  - Siguen abiertos en el PR dos comentarios de Bugbot del 3-dic sobre 002: «Missing statuses skips duplicate guard» y «Older RPC ignores thread guard». Ya se trataron en el traspaso del 3-dic y quedan fuera del objetivo de esta ronda.
  - Efecto funcional menor: si otro trabajador mantiene reclamado el mensaje durante los 3 intentos (unos 0.4 s), la regla no se aplica en esa pasada y se cuenta como `skipped_claimed`. Volver a aplicar la regla lo resuelve.

## F. Dictamen técnico de quien ejecutó la ronda

| Ruta | Clasificación |
|---|---|
| R1 `classify_pending_messages` | PROTEGIDA Y VERIFICADA (regresión C1–C4: 5/5) |
| R2 `process_pending_messages` (api/cases, api/gmail, gmail_sync_job_service) | CORREGIDA Y VERIFICADA |
| R3 reglas (`apply_rule_to_existing`, `apply_active_rules_to_unprocessed_messages`) | CORREGIDA Y VERIFICADA |
| Candado de `process_message` | CORREGIDA Y VERIFICADA |
| X7 auxiliares dentro de `process_message` | PROTEGIDA Y VERIFICADA |
| X1 BRAIN_V1 | NO APLICA (inactiva por flag). Bloquea la activación de BRAIN_V1 |
| X2, X3, X4, X5, X6 | NO APLICA (no crean casos ni tocan columnas C1–C4) |

No queda ninguna ruta **activa y alcanzable** que escriba casos del motor legacy fuera de la RPC protegida. La prueba AST fija las tres únicas llamadas a `process_message` y el candado rechaza cualquier cliente crudo. Con esa evidencia se propone **cerrar OBS-RUTAS-DIRECTAS**, sujeto al dictamen independiente de GPT-6 y a la autorización de Héctor. El cierre no cubre BRAIN_V1 (OBS-R2D-BRAINV1). El motor **no** se declara apto para producción: falta aplicar 001 y 002 con autorización y desplegar.
