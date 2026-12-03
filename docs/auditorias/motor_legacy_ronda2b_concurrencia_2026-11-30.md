# Motor legacy — Ronda 2B: concurrencia R2-C1, R2-C2, R2-C3 (30-nov-2026)

Para: LSCA Héctor M. Salcido Roacho · Ejecutor: Grok · Revisión independiente: GPT-6.
Rama `fix/motor-legacy-ronda2b-concurrencia`; **parent `05be9ef`** (head de #224, rama `fix/motor-legacy-ronda2`, base `main` `a9de952`).
**Sin merge, sin despliegue, migración NO aplicada en producción.**

## 1. Diagnóstico (causas distintas)

| | R2-C1 `source_count` | R2-C2 duplicado por `event_key` | R2-C3 `last_activity_at` |
|---|---|---|---|
| Mecanismo | `case_engine.process_message` calcula `source_count = leído + 1` (también `reminder_count` y `risk_score = max(leído, r)`) y la RPC `conc01_commit_message` hace `SET col = valor` | `_find_case_by_event_key` lee casos confirmados; si no hay, `process_message` inserta; no hay unicidad ni serialización por clave | compare-and-set: `UPDATE … WHERE last_activity_at = <valor leído>` |
| Carrera | lectura-modificación-escritura (actualización perdida) | dos lecturas sin caso → dos inserciones | si confirma antes el trabajador con la actividad MÁS ANTIGUA, el CAS del más reciente encuentra otro valor, actualiza 0 filas y el avance se pierde |
| Secuencia | A y B leen `source_count=2`; A escribe 3; B escribe 3 (deberían ser 4) | A y B leen (sin caso), A crea, B crea | A (10 min) y B (20 min) leen T0; B confirma T=20; A: `WHERE = T0` → 0 filas |
| Evidencia en la base | 3 de 3 (sc 3 con 4 vínculos); determinista con orden fijo (2 de 2); 8 trabajadores: sc 3 con 10 vínculos | 3 de 3 (2 casos nuevos en lugar de 1); determinista (2 de 2) | intermitente en la ronda 2 (depende del orden); **determinista** con orden "antiguo primero" |
| Causa raíz | el valor nuevo se calcula fuera de la transacción | falta exclusión mutua entre la lectura del candidato y el alta | el CAS protege contra retroceso, pero rechaza también un avance legítimo |
| Solución mínima | incremento en SQL: `col = coalesce(col,0) + n` | bloqueo consultivo de transacción por (workspace, event_key) y comprobación con el bloqueo ya tomado; si hay conflicto, SQLSTATE 40001 y rollback | `col = GREATEST(col, v)` en SQL |
| Riesgos | ninguno nuevo; la prioridad sigue derivándose de un `reminder_count` leído (residual) | una ráfaga de N alertas genera hasta N−1 reintentos (`retry_pending`); con más de 20 candidatos vistos, conflicto falso (ver §7) | ninguno: `GREATEST` es monotónica e ignora NULL |
| Prueba | `test_r2c1_*` | `test_r2c2_*` | `test_r2c3_*` |

**Por qué NO se usa un índice único `(workspace_id, event_key)`.** El agrupamiento por evento usa:
- una ventana deslizante;
- solo casos **abiertos**;
- destinatarios compatibles.

Una misma clave tiene casos legítimos distintos en el tiempo (p. ej. una alerta de hace 40 días) o por cuenta afectada. Un índice único los fusionaría o los rechazaría indebidamente. Tampoco sirve un índice por "ventana fija", porque la ventana es simétrica sobre el intervalo de actividad. La guarda reproduce, dentro de la transacción, la condición del buscador:
- mismo workspace y misma clave;
- estado abierto;
- `last_activity_at ≥ inferior` y `opened_at ≤ superior`.

Además excluye los casos que el trabajador **ya evaluó** (`seen`). Así, un caso visto y rechazado por destinatario incompatible no bloquea el alta, y no hay ciclo infinito.

## 2. Corrección

- **Migración** `supabase/migrations/20261130_001_conc01_atomic_case_updates.sql`:
  - solo reemplaza `public.conc01_commit_message`, con la misma firma, los mismos permisos y `SECURITY INVOKER`;
  - **no crea índices, no toca tablas ni datos**;
  - añade `update_atomic`: solo para `intelligent_cases`, filtro solo por `id` + workspace, con lista blanca `increment` {source_count, reminder_count} con n entero 0–9999, `greatest` {risk_score, last_activity_at}, y `set` sin columnas protegidas;
  - añade `insert_guarded`: la clave debe coincidir con `metadata.event_key`, la ventana debe ser válida, `seen` ≤ 50, estados 1–20.
- **Código:**
  - `conc01_fenced_writes.Increment` / `Greatest` y la guarda en `insert`;
  - `case_engine` los usa **solo** con `BufferedClient` (`supports_atomic_ops`). Las rutas directas sin RPC conservan el comportamiento anterior.
- **Orden de despliegue:** migración ANTES que el código. El código nuevo con la función anterior **falla cerrado**: la función rechaza el tipo nuevo, hay rollback y el mensaje queda en `retry_pending`, sin contadores incompletos (lo prueba un test).
- **Rollback:** `supabase/rollbacks/20261130_001_conc01_atomic_case_updates_rollback.sql` restaura literalmente la función de `20261031_001`. Antes hay que desplegar el código anterior (`05be9ef` o `main`). No hay datos que revertir.
- **Revisión de seguridad:**
  - los nombres de columna van con `%I` y además en lista blanca;
  - los valores, tipados por `jsonb_populate_record`;
  - se rechazan columnas de propiedad (42501);
  - un caso de otro workspace da 0 filas;
  - el bloqueo consultivo es de transacción (se libera solo) y se toma después del `FOR UPDATE` del mensaje y antes de cualquier bloqueo de fila de caso (orden constante);
  - una colisión del hash solo serializa de más.

## 3. Pruebas (PostgreSQL 17 local desechable, datos sintéticos)

`backend/tests/conc01/test_conc01_ronda2b_pg.py`, 19 pruebas, con orden de confirmación **determinista** (todos leen; luego confirman en un orden fijo):

| Prueba | Base `05be9ef` (control negativo, 3 corridas, 18 pruebas) | Rama 2B (5 corridas; 19 con la de migración) |
|---|---|---|
| C1 orden antiguo/nuevo primero | FALLA (sc 3 ≠ 4 vínculos) | pasa |
| C1 8 trabajadores simultáneos | FALLA (sc 3 ≠ 10) | pasa |
| C3 antiguo primero | FALLA (avance perdido) | pasa |
| C3 nuevo primero | pasa (sin retroceso) | pasa |
| C2 a/b primero | FALLA (segundo caso duplicado) | pasa: el segundo queda en `retry_pending` sin escribir y el reintento lo vincula al mismo caso; el caso antiguo queda intacto |
| C2 claves y workspaces distintos | pasa | pasa: 3 casos separados, 0 fusiones erróneas |
| C2 caso visto e incompatible | pasa | pasa: sin conflicto, alta en una pasada |
| Mismo mensaje en 2 trabajadores + repetición | pasa | pasa (1 vínculo, sc = vínculos) |
| RPC: columnas no permitidas (6) / otro workspace / guarda inconsistente | n/a (función anterior) | pasa (42501 / 0 filas / 22023) |
| Migración idempotente, rollback literal, falla cerrado | n/a | pasa |

Resultado de la base: 13 fallan y 5 pasan en las 3 corridas. Los 13 fallos son los 7 de defecto y los 6 de RPC, cuya función no existe en la base.

Sondas de la ronda 2 repetidas sobre la rama (3 corridas):

| Sonda | Antes | Después |
|---|---|---|
| C1b | sc 3 / 4 vínculos en 3 de 3; avance perdido en 1–2 de 3 | 4 / 4 en 3 de 3; avance perdido 0 de 3 |
| C2b concurrente | 2 casos nuevos en 3 de 3 | 1 en 3 de 3 |
| 3 trabajadores con la misma clave | — | 1 caso; 2 reintentos; todos vinculados |

Suite: 1198 passed sin PostgreSQL; 1266 passed con PostgreSQL 17 (incluye las 49 pruebas de CONC-01 con la migración nueva). `eval_brain --check` OK.

## 4. Métricas (corpus 167, criterios intactos)

Ronda 2 (`05be9ef`) frente a Ronda 2B: **idénticas** en OFF y en ON. Valores de OFF:

| Métrica | Valor |
|---|---|
| Precisión de casos | 0.958 |
| Recall de casos | **0.390** |
| Triage | 0.599 |
| Fusiones erróneas | 0 |
| protected_lost | 8 |
| Duplicados | 0 |
| Seguridad/códigos | 10/11 |

Se mantiene la baja de recall de la ronda 2 (0.407 → 0.390, ya explicada allí). Las correcciones de concurrencia no cambian la clasificación.

## 5. Dry-run real de solo lectura

**Corrección de la ronda 2.** El "bloqueo TLS" reportado allí NO fue un bloqueo de red. En la misma sesión de shell yo había exportado las variables ficticias de CI (`SUPABASE_URL=https://example.supabase.co`), y el dry-run apuntó a ese dominio. Con las credenciales existentes (inyectadas en el proceso, sin imprimirlas) la conexión responde con TLS validado (`ssl_verify_result=0`).

**Alcance.** Lectura de 6 tablas de producción mediante PostgREST, solo GET/HEAD. PostgREST ejecuta GET en una transacción de solo lectura. Las capas de bloqueo son tres:
- el proxy de tabla;
- `rpc` bloqueado;
- un gancho HTTP que rechaza cualquier método que no sea GET.

La simulación corre en subprocesos sin red sobre FakeSupabase, en tres versiones: `main a9de952`, ronda 2 y ronda 2B.

**Evidencia de no escritura** (inicio 19:36:15 y fin 19:38:22 UTC-6):
- sha256 de las 6 tablas idéntico antes y después;
- 0 intentos de escritura;
- 0 HTTP no-GET;
- 19 GET;
- el archivo temporal se borró.

**Resultados** (1633 mensajes, 0 errores):

| Categoría | main | ronda 2 | ronda 2B |
|---|---|---|---|
| action_required | 5 | 5 | 5 |
| review | 155 | 155 | 155 |
| notice | 505 | 514 | 514 |
| informational | 418 | 414 | 414 |
| automated | 501 | 500 | 500 |
| social | 24 | 20 | 20 |

- Ronda 2 frente a 2B: **0 diferencias por mensaje**.
- Integridad, igual en las tres versiones:
  - 2 casos nuevos;
  - 0 con `source_count` distinto de sus vínculos;
  - 0 claves de evento con más de un caso nuevo;
  - 1 caso real con actividad anterior a su último mensaje. Es preexistente en los datos e idéntico en las tres versiones; no lo introduce esta rama.
- Comparación con la evaluación sintética de la ronda 2: 9 reclasificaciones de main a ronda 2.
  - 6 son claras: 2 códigos de seguridad de red social, 3 "olvidaste tu contraseña" de un portal y 1 "new login".
  - **3 son discutibles**: 2 avisos de cambio de foto de perfil de una red profesional y 1 correo de curso en línea, que pasan a aviso por términos de seguridad del cuerpo (los cuerpos no se leyeron). Son posibles FP de R2-D1/R2-D3 que requieren juicio humano.
  - Muestra de los 292: 4 pasan a aviso (lo que la ronda 2 había previsto por asunto) y 288 siguen como informativos.
- Duplicados históricos (lectura): 4 casos y 0 con `event_key`. No hay datos que impidan aplicar la migración, que además no crea índices.

## 6. Autorrevisión adversarial

- **Entradas forjadas a la RPC:** columnas fuera de la lista, incrementos negativos o de texto y claves de propiedad dan 42501. Una guarda que no coincide da 22023. Un caso ajeno da 0 filas.
- **Valores de memoria de confianza:** los contadores ya no dependen del valor leído; solo `priority` y `waiting_on` siguen siendo "último en escribir".
- **Vínculos a otro alcance:** la guarda filtra por `p_workspace_id`, que la RPC ya valida contra la cuenta.
- **Búsquedas que fallan abiertas:**
  - si falla la guarda, hay rollback total, que es fallar cerrado;
  - sin fecha válida del mensaje, no hay guarda, pero tampoco hay agrupamiento por evento (mismo contrato L6).
- **Reintento no ciego:** el 40001 solo ocurre ante un conflicto comprobado. El reintento existente (`retry_pending`, y después revisión) relee y se vincula.

## 7. Riesgos residuales

1. **R2-C4 (nuevo, reproducible, NO corregido):** dos mensajes del **mismo hilo** sin caso previo y sin `event_key`, procesados a la vez, crean 2 casos (3 de 3, igual en la base). Es la misma clase de defecto que R2-C2 con clave de hilo. Requiere una extensión análoga (guarda por cuenta + hilo) y la autorización de Héctor.
2. Una ráfaga de N mensajes con la misma clave genera N−1 reintentos. Si un mensaje volviera a chocar en el reintento, acabaría en revisión humana, nunca duplicado ni perdido.
3. Con más de 20 casos abiertos de la misma clave en la ventana (límite del buscador), los no vistos provocan conflicto y el mensaje termina en revisión.
4. `priority` derivada de un `reminder_count` leído y `waiting_on` "último en escribir": sin pérdida de datos, pero dependen del orden.
5. Las rutas directas (`message_rules_service`, `process_pending_messages`) no usan la RPC y conservan el comportamiento anterior.
6. La migración depende de que `20261031_001` esté aplicada en producción; eso no se verificó en esta ronda.
7. Hay 3 reclasificaciones reales discutibles de la ronda 2 (§5).

## 8. Rollback

1. Desplegar el código anterior (`05be9ef` o `main`).
2. Ejecutar `supabase/rollbacks/20261130_001_conc01_atomic_case_updates_rollback.sql`.
3. Mitigación inmediata: `HMS_CASE_ENGINE_ENABLED=false`.

Evidencia (fuera del repositorio): `/workspace/auditorias/evidencia/ronda2b_concurrencia_2026-11-30/`.
