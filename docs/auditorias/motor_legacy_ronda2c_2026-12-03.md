# Motor legacy — Ronda 2C: cierre de R2-C4 y validación final de R2B (3-dic-2026)

Para: LSCA Héctor M. Salcido Roacho · Ejecutor: Grok · Revisión independiente: GPT-6.
Rama `fix/motor-legacy-ronda2b-concurrencia` (PR **#225**); **referencia de la Ronda 2B: `bf1c0af`**; parent de 2B: `05be9ef` (head de #224); base `main` `a9de952`.
**Sin merge, sin despliegue, migraciones 20261130_001 y 20261130_002 NO aplicadas en producción.**
BRAIN_V1 y CONTACTS_V1 no se activaron. No se modificaron datos, buzones, secretos ni variables de producción.

## 1. Causa raíz y solución de C4

R2-C4 es la misma clase de carrera que R2-C2, con otra clave. El vinculador de hilo (`_find_case_for_message`, paso 1) busca un caso **abierto** del mismo `account_id` y el mismo `primary_thread_id`. No usa ventana temporal ni destinatarios: el aislamiento es el buzón. Dos trabajadores leen al mismo tiempo «no hay caso abierto de este hilo», ambos insertan, y quedan dos casos del mismo hilo. No hace falta `event_key`: basta un segundo mensaje del hilo (por ejemplo, una cotización o una respuesta) sin clave de evento.

En la base `bf1c0af` el síntoma se enmascara si el segundo alta choca con el índice único de `organizational_patterns` (SQLSTATE 23505): el mensaje queda en `retry_pending` y el reintento lo vincula al caso del primero. Las pruebas de esta ronda calientan el patrón **antes** de la carrera y exigen que el motivo del reintento sea 40001 o «mismo hilo», no 23505.

**Solución (migración `20261130_002_conc01_thread_guard.sql`).** Se reemplaza únicamente `public.conc01_commit_message` (misma firma, mismos permisos, `SECURITY INVOKER`, `search_path = pg_catalog, pg_temp`). No crea índices, no toca tablas ni datos. `insert_guarded` admite, además de la guarda por `event_key` de C2:

- `thread_id` + `account_id` + `seen_thread` + `statuses`;
- bloqueo consultivo transaccional con clave determinista  
  `hashtextextended('conc01:thread:' || workspace_id || ':' || account_id || ':' || thread_id, 0)`;
- **después** de tomarlo, comprobación de un caso compatible: mismo workspace, misma cuenta, mismo `primary_thread_id`, estado abierto, `id` no en `seen_thread`;
- si hay conflicto: SQLSTATE 40001, rollback completo; el mensaje queda `retry_pending` y el reintento lo vincula al caso existente.

**Condiciones de vinculación.** La guarda de hilo **no** inventa ventana ni filtro de destinatarios: reproduce el vinculador actual. Un mismo buzón con distinto «Para» sigue siendo un solo caso. Un caso **cerrado** del mismo hilo no impide uno nuevo abierto; por eso se rechazó un índice único `(account_id, primary_thread_id)`.

**Orden fijo de bloqueo (anti-interbloqueo con C2).** Tras el `FOR UPDATE` del mensaje: (1) bloqueo de hilo, si aplica; (2) bloqueo de `event_key`, si aplica. Los dos se toman **antes** de cualquier comprobación. Si el alta lleva `primary_thread_id`, el bloqueo de hilo se toma aunque también haya `event_key` (cubre el caso mixto: alerta y cotización del mismo hilo). La guarda de `event_key` conserva su ventana, estados abiertos, destinatarios (en el buscador, no en el SQL de C2) y `seen`.

**Validación contra valores forjados.** `thread_id` de la guarda debe coincidir con el hilo del mensaje reclamado (`v_thread`) y con `primary_thread_id` de la fila; `account_id` debe coincidir con `p_account_id` y con la fila. Una guarda sin hilo ni `event_key` se rechaza (22023). Cuentas, workspaces e hilos distintos no se fusionan.

**Código.** `case_engine` reúne hasta 20 candidatos abiertos del hilo en `seen_thread_case_ids` y, en el alta atómica, arma `conc01_guard` con campos de hilo y/o de `event_key`. Solo con `BufferedClient` (`supports_atomic_ops`). Sin la función 002, el código nuevo **falla cerrado**: la RPC rechaza el tipo, hay rollback y el mensaje queda en `retry_pending`.

## 2. Pruebas PostgreSQL reproducibles y control negativo

PostgreSQL 17 local desechable, puerto 55437, datos sintéticos. DSN: `host=127.0.0.1 port=55437 user=postgres dbname=conc01`. Las pruebas no se dan por aprobadas con un cliente falso: `test_conc01_ronda2c_pg.py` y las de C1–C3 de `test_conc01_ronda2b_pg.py` exigen PostgreSQL real. El `FakeSupabase` solo emula el contrato para la suite unitaria.

Archivos: `backend/tests/conc01/test_conc01_ronda2c_pg.py` (nuevas), más las de 2B repetidas. Orden de confirmación **determinista** (todos leen; luego confirman en un orden fijo). Calentamiento del patrón organizativo para que 23505 no enmascare C4.

**Control negativo** (worktree en `bf1c0af`, sin la corrección; 3 corridas idénticas): **5 failed, 6 passed, 1 skipped**. Fallan, en las 3 de 3:

- `test_r2c4_alta_concurrente_mismo_hilo_un_solo_caso[a_primero]`
- `test_r2c4_alta_concurrente_mismo_hilo_un_solo_caso[b_primero]`
- `test_r2c4_tres_trabajadores_mismo_hilo`
- `test_r2c4_mismo_buzon_distinto_destinatario_sigue_siendo_un_caso`
- `test_r2c4_hilo_mas_event_key_no_interbloquea_y_queda_un_caso`

Pasan (aislamiento y contratos que ya eran correctos en 2B): idempotencia del mismo mensaje, hilos distintos, cuenta distinta, workspace distinto (aunque el UUID de hilo coincida), caso cerrado no bloquea uno nuevo, dos pruebas de RPC. La de migración 002 se omite porque el archivo no está en esa base.

**Rama con la corrección** (5 corridas): **31/31** de C1–C4 + RPC + migraciones 001/002, en las 5 de 5.

Cobertura de C4 (todas en PG17 real):

| Escenario | Control `bf1c0af` | Con 002 |
|---|---|---|
| Ambos órdenes de confirmación, mismo hilo sin `event_key` | FALLA (2 casos) | 1 caso; el segundo en `retry_pending` por 40001; el reintento vincula |
| Tres trabajadores simultáneos | FALLA | 1 caso; reintentos; todos vinculados |
| Mismo mensaje repetido / idempotencia | pasa | pasa (1 vínculo) |
| Destinatarios distintos, mismo buzón (el vinculador no filtra «Para») | FALLA (2 casos) | 1 caso |
| Hilos distintos (dominios distintos, para no chocar con 23505) | pasa | 2 casos, 0 fusiones |
| Misma cuenta, distinto workspace, mismo UUID de hilo | pasa | 2 casos |
| Distinta cuenta, mismo workspace, mismo UUID de hilo | pasa | 2 casos |
| Caso cerrado del mismo hilo + mensaje nuevo | pasa | se abre un caso nuevo; el cerrado queda intacto |
| Mixto: alerta con `event_key` + cotización del mismo hilo (asunto no de alerta) | FALLA o interbloqueo potencial | 1 caso, sin interbloqueo |
| RPC: hilo o cuenta ajenos / guarda sin clave ni hilo | n/a o contrato 2B | 22023, 0 filas escritas |
| Migración 002 idempotente, rollback literal a 001, falla cerrado sin 002 | n/a | pasa |

Evidencia: `/workspace/auditorias/evidencia/ronda2c_2026-12-03/control_negativo/control_negativo_bf1c0af.txt` y `fix/ronda2c_5_corridas.txt`.

Suite completa: **1198 passed** sin PostgreSQL (124 skipped, 7 xfailed; las de C4 en PG se omiten sin DSN); **1278 passed** con PostgreSQL 17 (44 skipped, 7 xfailed). Son las 1266 de 2B más 12 pruebas nuevas de C4. `eval_brain --check` OK; métricas OFF y ON **idénticas** a las rondas 2 y 2B (corpus 167, sha256 `42481f9aff89e40a2fda1b7c64df964702ec48df849a470e611fed60c3bb364a`): precisión 0.958, recall 0.390, wrong_merges 0, protected_lost 8, triage 0.599, seguridad 10/11.

## 3. Resultados de C1–C4

Tras añadir la guarda de hilo, las pruebas de C1, C2 y C3 de la ronda 2B se volvieron a ejecutar en las mismas 5 corridas (incluido el ajuste para aislar la idempotencia de 001 cuando el fixture instala 002). Todas siguen pasando.

| Defecto | Estado en `bf1c0af` (2B) | Estado en esta entrega (2C) |
|---|---|---|
| R2-C1 incremento de `source_count` / `reminder_count` | Corregido | Se mantiene: incremento en SQL |
| R2-C2 alta concurrente por `event_key` | Corregido | Se mantiene; el orden de bloqueo ahora es hilo y después evento |
| R2-C3 `last_activity_at` monotónica | Corregido | Se mantiene: `GREATEST` en SQL |
| R2-C4 alta concurrente del mismo hilo sin `event_key` | **Abierto** (5 pruebas fallan en 3 de 3) | **Cerrado** en PG17 (5 de 5 corridas) |

## 4. Dictamen individual de las tres reclasificaciones

Revisión de solo lectura, con acceso autorizado, sobre las copias y el dry-run de la ronda 2B. TLS verificado. Cliente de solo GET (`ro_client`): **0 intentos de escritura, 0 HTTP que no fueran GET, 2 GET**. No se leyeron cuerpos completos para el informe; no se copian al repositorio ni nombres personales ni el título del curso. De cada mensaje se retuvo únicamente el término que dispara la regla y una ventana corta y enmascarada.

Los seis avisos de contraseña / inicio de sesión / código de la ronda 2B no se reabren: estaban claros y quedan fuera de alcance.

### 4.1 Aviso de cambio de fotografía de perfil (prefijo `c6b4358f`) — **falso positivo confirmado**

Red profesional (LinkedIn). Asunto enmascarado: «&lt;nombre&gt;, se ha cambiado tu foto de perfil». El clasificador lo mandó por la rama social a aviso, con el motivo «Seguridad de cuenta en LinkedIn.»

El asunto **solo** no dispara `SECURITY_RE`, `CODE_RE` ni `SECURITY_NOTICE_TERMS`. El recorte (snippet) tampoco. El disparo está en `short_text` (`asunto` + los primeros 1 600 caracteres del cuerpo): `SECURITY_RE` coincide con el literal `2fa` **dentro de un parámetro de seguimiento** de una URL, ventana: `unt_security-0-b_enable_2fa&trkemail=eml-email_acco`. No hay aviso de autenticación de dos factores en el mensaje; es un identificador de botón o enlace (`enable_2fa`) embebido en el HTML. Causa: el alternado `2fa` de `SECURITY_RE` **no tiene límites de palabra**.

### 4.2 Aviso de cambio de fotografía de perfil (prefijo `1c7e9e95`) — **falso positivo confirmado**

Mismo tipo de correo, mismo asunto enmascarado, misma rama y mismo motivo. Misma causa: `2fa` en la misma clase de URL de seguimiento, misma ventana. Son dos mensajes distintos (prefijos distintos), no un duplicado de análisis.

### 4.3 Correo de curso en línea (prefijo `5c13eb83`) — **falso positivo confirmado**

Remitente de plataforma de cursos (hotmart.com). Asunto enmascarado: «[plataforma de cursos] \| Tu curso online &lt;título de taller&gt;». El clasificador lo mandó por la vía general a aviso, con el motivo «Aviso de seguridad o verificación de cuenta.»

El asunto y el recorte **no** disparan ninguna regla de seguridad. El disparo está en `short_text`: el término de `SECURITY_NOTICE_TERMS` «olvidaste tu contraseña», añadido en R2-D3, aparece en un pie de ayuda, ventana: `si olvidaste tu contraseña de la cuenta hotmart`. No es un correo de restablecimiento; es un anuncio de curso con un pie estándar.

**Separación.** Falsos positivos confirmados: 3 de 3. Detecciones correctas en este trío: 0. Indeterminados: 0. Hay evidencia suficiente; **no se ajustan reglas en esta ronda** (el alcance es C4 y la verificación, no un cambio de taxonomía). Quedan como riesgo residual y como trabajo futuro, solo con autorización expresa: (a) exigir límites de palabra a `2fa` / equivalentes; (b) no tratar un pie de «si olvidaste tu contraseña» como aviso de seguridad.

Evidencia anonimizada: `/workspace/auditorias/evidencia/ronda2c_2026-12-03/clasif/terminos_3_reclasificaciones.json`.

## 5. Revisión SQL, seguridad, READ COMMITTED y rollback

- **Migración.** 002 solo reemplaza la función. Es idempotente (se vuelve a aplicar sin error). Depende de `20261031_001` (función original y privilegios) y de `20261130_001` (C1–C3). **La presencia de 20261031_001 en producción no se reconfirmó en esta ronda.**
- **Rollback.** `supabase/rollbacks/20261130_002_conc01_thread_guard_rollback.sql` restaura **literalmente** la función de 001. El de 001 sigue restaurando la de 20261031. Antes de revertir hay que desplegar el código anterior (`bf1c0af` o `05be9ef`). No hay datos que revertir. Probado en PG17: 002 → rollback a 001 → la guarda de hilo deja de existir y el código nuevo falla cerrado.
- **Seguridad.** `SECURITY INVOKER`; `search_path = pg_catalog, pg_temp`; llamadas a `pg_catalog.pg_advisory_xact_lock` y `pg_catalog.hashtextextended`. Los nombres de columna de `update_atomic` siguen con `%I` y lista blanca (sin cambio de 2B). Se rechazan columnas de propiedad (42501) y filas de otro workspace (0 filas).
- **READ COMMITTED.** El bloqueo consultivo es de transacción: se libera en COMMIT o ROLLBACK. Tras adquirirlo, la comprobación `EXISTS` ve las filas ya confirmadas por el otro trabajador. Sin el bloqueo, dos sesiones en READ COMMITTED pueden haber leído «no hay caso» antes de que ninguno confirme. Un hash colisionado solo serializa de más, no fusiona.
- **Orden de bloqueo.** Mensaje `FOR UPDATE` → hilo → `event_key` → comprobaciones → escritura. Constante en todos los caminos de `insert_guarded`. No se toman bloqueos de fila de caso ajenos antes de esos advisory locks. La prueba mixta (alerta + cotización del mismo hilo) no interbloquea.
- **Aislamiento.** La clave de hilo incluye `workspace_id` y `account_id`. La comprobación SQL filtra ambos. Pruebas: mismo UUID de hilo en otra cuenta o en otro workspace produce dos casos, no uno.
- **Idempotencia y errores.** El mismo mensaje en dos trabajadores sigue siendo un vínculo. 40001 → rollback total → `retry_pending` → reintento vincula. Entradas forjadas (hilo o cuenta que no coinciden, guarda vacía) → 22023, ninguna fila escrita (probado). Un fallo de búsqueda que «falle abierto» no aplica: si falta la guarda, la RPC rechaza el alta atómica.

## 6. Riesgos residuales y rutas no protegidas

1. **Las rutas directas no quedan protegidas por la RPC.** Quien llama a `case_engine.process_message` o a `process_pending_messages` con un cliente que no es `BufferedClient` sigue calculando el alta en memoria y escribiendo con INSERT/UPDATE ordinarios. Llamadas actuales sin valla: `process_pending_messages` desde `app/api/cases.py`, `app/api/gmail.py` y `app/services/gmail_sync_job_service.py`; y `process_message` desde `app/services/message_rules_service.py`. **No se afirma que la RPC las cubra.** El camino valla es `safe_case_classifier.classify_pending_messages` cuando el cliente envuelto expone `supports_atomic_ops`.
2. **Tres falsos positivos confirmados** (§4): `2fa` sin límites de palabra en URLs; «olvidaste tu contraseña» en pies de mensajes de marketing. Sin cambio de reglas en esta entrega.
3. **Índice único de `organizational_patterns` (23505).** Sigue pudiendo enmascarar o abortar un alta concurrente. Fuera de alcance.
4. **Ráfagas.** N altas del mismo hilo o de la misma `event_key` generan hasta N−1 reintentos. El tope de `seen` / `seen_thread` es 50 en la RPC y 20 en el buscador: más de 20 candidatos del mismo hilo ya evaluados puede producir un conflicto falso.
5. **`priority` y `waiting_on`** siguen siendo «último en escribir».
6. **20261031_001 en producción** no se verificó otra vez.
7. El motor **no se declara apto para producción**. Esta ronda no autoriza merge, despliegue ni migración.

## 7. SHA exacto, PR y CI

- Repositorio: `com22fb-bot/hms-ai-assistant`
- PR: https://github.com/com22fb-bot/hms-ai-assistant/pull/225 (sigue abierto; no se fusiona)
- Rama: `fix/motor-legacy-ronda2b-concurrencia`
- Referencia Ronda 2B (sin C4): `bf1c0af033b3f64b9a773b0e66214f608c272257`
- Commit de corrección C4: `4bc9a0d007245d253a6493a045dacfc1616f21cb`
- Commit del informe: `1705d09ab51106b0f136568f974c38a57398c74c`. El head del PR #225 tras este apunte (y el estado de CI) se declara en el bloque para GPT-6; no se reescribe esta línea para perseguir el SHA.
- CI: se confirma con `gh pr checks 225` después del push y se declara con honestidad (pendiente o en verde). No se hace merge aunque esté en verde.

## 8. Dictamen

**APTO PARA REVISIÓN.**

R2-C4 está corregido con guarda transaccional por `(workspace_id, account_id, thread_id)`, pruebas adversarias en PostgreSQL 17 (control negativo en `bf1c0af` y corrección en 5 de 5 corridas), y C1–C3 siguen pasando. Las tres reclasificaciones tienen dictamen individual: tres falsos positivos confirmados, sin ajuste de reglas. La revisión SQL, de seguridad, de READ COMMITTED y de rollback es favorable, con las rutas directas **declaradas no protegidas**.

El motor **no** está apto para producción. No hay autorización de merge, despliegue ni migración. Los falsos positivos del clasificador y las rutas sin `BufferedClient` quedan como residuales, no como correcciones de esta ronda.

### Identificadores de observación

| ID | Tipo | Estado |
|---|---|---|
| OBS-R2-C4 | Alta concurrente del mismo hilo sin `event_key` | Cerrado en esta ronda (código + PG17; pendiente de aplicación en producción) |
| OBS-R2C-FP-01 | Foto de perfil `c6b4358f`: `2fa` en URL de seguimiento | Abierto; FP confirmado; sin cambio de regla |
| OBS-R2C-FP-02 | Foto de perfil `1c7e9e95`: misma causa | Abierto; FP confirmado; sin cambio de regla |
| OBS-R2C-FP-03 | Curso en línea `5c13eb83`: «olvidaste tu contraseña» en el pie | Abierto; FP confirmado; sin cambio de regla |
| OBS-RUTAS-DIRECTAS | `process_pending_messages` y `message_rules_service` sin RPC | Abierto; documentado, no corregido |
| OBS-23505 | Índice de `organizational_patterns` enmascara o aborta altas | Abierto; fuera de alcance |
