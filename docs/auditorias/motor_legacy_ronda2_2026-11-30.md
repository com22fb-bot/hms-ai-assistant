# Motor legacy — Ronda 2 de evaluación y correcciones (30-nov-2026)

Para: LSCA Héctor M. Salcido Roacho · Ejecutor: Grok · Auditor independiente: GPT-6.
Base: `main` = `a9de952` (merge de #223). Rama: `fix/motor-legacy-ronda2`. **Sin merge y sin despliegue.**

## 1. Alcance y límites

- Motor evaluado: ruta legacy (BRAIN_V1 apagado): `safe_case_classifier` → `case_engine.process_message` → RPC CONC-01.
- No se tocó: buzones, datos reales, variables o secretos, BRAIN_V1, CONTACTS_V1, migraciones, R2, #222, `_recover_recent_unprocessed`.
- Los datos personales y los respaldos no están en el repositorio. Los ejemplos son sintéticos (corpus) o están enmascarados.

## 2. Base congelada

| Elemento | Valor |
|---|---|
| main | `a9de9525571d4310c1e65e5c0c5317bc53b34f2f` |
| Railway | `e53d993b` SUCCESS (commit `a9de952`). Lo disparó automáticamente el merge de #223; es solo de documentación y el código es idéntico a `6228914`. |
| /health (16:39 UTC-6) | `status ok`, `version 0.4.6`, `data_mutations_enabled false`, `data_mode inventory_read_only` |
| Banderas del motor | No leídas: la lectura de variables expondría secretos. |
| Corpus | `backend/tests/brain_corpus/corpus.jsonl`, 167 mensajes, sha256 `42481f9a…bb364a`; no se modificó. |
| Suite en la base | 1181 passed, 93 skipped, 7 xfailed |

## 3. Metodología

1. `scripts/eval_brain.py --flag both` sobre el corpus, con los mismos criterios y sin cambios. Se ejecuta antes y después de las correcciones.
2. Matriz de confusión de triage por clase y por grupo temático. Es un script externo de evidencia y solo usa FakeSupabase.
3. Concurrencia sobre PostgreSQL 17 local desechable, con la RPC real `conc01_commit_message`. Cada sonda se ejecutó 3 veces en la base y 3 veces en la rama.
4. Sondas sintéticas sobre FakeSupabase:
   - Cabeceras falsificadas: In-Reply-To, mismo hilo, remitente suplantado con el mismo asunto y otro workspace.
   - Lotes: un lote, mitades cronológicas, mitades invertidas, uno a uno inverso y reproceso.
5. Control negativo: los tests nuevos se ejecutan sobre `a9de952`.
6. Dry-run comparativo de solo lectura con datos reales: **no se ejecutó**. Desde el entorno de ejecución, la conexión TLS a la base de datos de producción falla (`unexpected eof`), y no se buscó otra vía. La muestra de los 292 se analizó solo con los asuntos enmascarados del dry-run anterior.

## 4. Resultados (corpus de 167, motor legacy)

| Métrica | Base `a9de952` | Rama ronda 2 |
|---|---|---|
| Casos predichos / esperados | 21 / 59 | 24 / 59 |
| Precisión de casos | 0.810 | **0.958** |
| Recall de casos | 0.407 | 0.390 (*) |
| wrong_merges | 3 | **0** |
| duplicados | 0 | 0 |
| protected_lost (métrica del corpus) | 8 | 8 (**) |
| ↳ perdidos por triage (ruido sin caso) | 4 | **0** |
| ↳ perdidos por filtro de importación `social` | 8 | 8 |
| Exactitud de triage | 0.575 | 0.599 |
| Tasa de revisión | 0.305 | 0.305 |
| Falsos pendientes | 1 | 1 |
| Fechas / estado / prioridad | 0.646 / 0.917 / 0.583 | 0.652 / 0.913 / 0.609 |
| Errores | 0 | 0 |
| Parte D (contratos) en OFF | 2/12 | 4/12 |
| BRAIN_V1 ON (control) | P 0.967, R 0.983, sin cambios | idéntico |

(*) El caso perdido (cobro de noviembre) solo estaba "cubierto" en la base por una fusión errónea con el de octubre, así que esa cobertura era espuria.

(**) Los 8 siguen contándose porque `import_categories.skip_message` salta los mensajes de redes sociales cuando el usuario excluye "social" y BRAIN_V1 está apagado. Esa es una regla del importador con contrato explícito (`test_brain_v1.py::test_off_keeps_legacy_subject_and_skip`) y en paridad con el plan de descarga del frontend (`test_import_download_plan.py`). Se intentó corregirla (R2-D4), pero rompía ambos contratos y se retiró. Queda como decisión de producto.

### 4.1 Triage por clase (P / R / FP / FN)

| Clase | Base | Rama |
|---|---|---|
| acción | 0.96 / 0.33 / 1 / 47 | igual |
| aviso | 0.82 / 0.69 / 7 / 15 | 0.84 / 0.77 / 7 / 11 |
| informativo | 0.56 / 1.00 / 12 / 0 | igual |
| promoción | 1.00 / 0.60 / 0 / 6 | igual |
| social | 0.75 / 1.00 / 4 / 0 | **1.00** / 1.00 / 0 / 0 |
| revisión | 0.08 / 0.57 / 47 / 3 | igual |

Grupo seguridad/códigos: 6/11 → **10/11**. El resto de grupos no cambia. Conteos: acción 24 → 24, aviso 40 → 44, informativo 27 → 27.

### 4.2 Lotes, orden e idempotencia

| Modo | Base: casos / wm | Rama: casos / wm |
|---|---|---|
| Un lote | 21 / 3 | 24 / 0 |
| Mitades cronológicas | 21 / 3 | 24 / 0 |
| Mitades invertidas | 21 / 2 | 24 / 0 |
| Uno a uno inverso | 21 / 2 | 24 / 0 |
| Reproceso | partición distinta; 1 vínculo tardío | **misma partición**, 0 vínculos nuevos |

En la rama, el resultado ya no depende del orden en el corpus.

### 4.3 Cabeceras falsificadas

El resultado es idéntico en la base y en la rama.

- In-Reply-To, el mismo hilo y el remitente suplantado con el mismo asunto **vinculan**, pero **nunca** cambian el estado, el solicitante, `waiting_on` ni la prioridad.
- Sí suben `source_count`, y `reminder_count` en los ataques de urgencia o cancelación.
- Desde otro workspace no hay vínculo: el motor falla cerrado.

## 5. Defectos reproducibles

| ID | Defecto | Regla o función responsable | Test que lo reproduce | Estado |
|---|---|---|---|---|
| R2-D1 | Avisos de seguridad de redes sociales conocidas (contraseña cambiada o restablecida, código de acceso, actividad inusual) se clasifican como `social` (ruido) | `safe_case_classifier._classify_known_vertical`, rama `social` (solo usaba `SECURITY_NOTICE_TERMS`) | `test_r2d1_*` | Corregido |
| R2-D2 | Fusión errónea por un importe compartido: mismo remitente y asunto, hilos distintos, solo coincide `$x.xx` | `case_engine._has_corroborating_evidence` (vincula `subject_corroborated`) | `test_r2d2_*` | Corregido |
| R2-D3 | Faltaban las variantes "olvidaste tu contraseña", "forgot your password" y "new login" en los términos de aviso de seguridad | `classification_catalog/taxonomy.SECURITY_NOTICE_TERMS` | `test_r2d3_*` | Corregido |
| R2-C1 | Incremento perdido de `source_count` con dos trabajadores concurrentes sobre un caso existente (3 de 3 corridas: 3 frente a 4 vínculos) | RPC `conc01_commit_message`: escribe el valor calculado en memoria, no un incremento atómico | sonda C1b (PG17) | **No corregido**: requiere migración |
| R2-C2 | Creación concurrente de 2 casos duplicados con la misma `event_key` cuando el patrón ya existe (3 de 3 corridas) | sin unicidad ni bloqueo por `(workspace, event_key)` | sonda C2b (PG17) | **No corregido**: requiere migración |
| R2-C3 | Se pierde el avance de `last_activity_at` en concurrencia (intermitente: 1 a 2 de 3 corridas; nunca retrocede) | igual que R2-C1 | sonda C1b (PG17) | **No corregido**: requiere migración |

No son defectos nuevos sino limitaciones legacy conocidas, y no se tocaron:
- Facturas que quedan como aviso (5 FN de acción).
- 42 acciones que se mandan a revisión.
- Pase de abordar y calificaciones clasificados como informativos.
- "Confirma tu correo" de terceros clasificado como informativo. No se cambió para no romper D8.
- `sx5`, que se mantiene por el contrato D1.

## 6. Correcciones (mínimas)

- R2-D1: en la rama `social`, además de `SECURITY_NOTICE_TERMS`, se aplica `brain_v1.protected.is_security_or_code` (función pura, sin bandera).
- R2-D2: los importes (`$…`) ya no cuentan como identificador común para corroborar un vínculo por asunto. Los folios o referencias de 5 o más dígitos sí cuentan.
- R2-D3: tres términos nuevos. "confirma tu correo" se excluyó explícitamente para respetar D8.
- No hubo refactors ni funciones nuevas, y no se tocó CONTACTS_V1. Diff: 3 archivos, +20 / −2, más `tests/test_motor_legacy_ronda2.py`.

## 7. Regresión y control negativo

- Tests nuevos: 23 pasan en la rama. Sobre `a9de952`: **16 fallan** (los que reproducen los defectos) y 7 pasan (los contratos que no deben cambiar).
- Suite completa en la rama: 1198 passed, 93 skipped, 7 xfailed, 0 failed; con PG17 (`CONC01_PG_DSN`): 1247 passed, 44 skipped, 0 failed.
- CONC-01 en PG17: 49 passed.
- `eval_brain --check`: aceptación OK.
- ruff: sin hallazgos nuevos.

## 8. Autorrevisión adversarial

- **Entradas falsificadas.** R2-D1 y R2-D3 solo elevan a *aviso*, que es visible y no crea compromisos. Un tercero que escriba "contraseña" logra, como mucho, un aviso.
- **Dominios parecidos.** No heredan la identidad social (hay un test).
- **Valores en memoria de confianza.** R2-D2 reduce la confianza: un importe ya no basta para vincular.
- **Vínculo hacia otro alcance.** Otro workspace sigue sin vincular.
- **Errores de búsqueda que fallan abiertos.** No se añadieron búsquedas nuevas.
- **Riesgo de R2-D2.** Un recordatorio legítimo que solo comparta el importe y llegue en otro hilo ya no se une y queda como caso aparte. En el corpus produce 0 duplicados.

## 9. Muestra de los 292 reclasificados a informativo (solo lectura, sin cuerpos)

La clasificación es del auditor, a partir del asunto enmascarado y el dominio:

| Grupo | Mensajes |
|---|---|
| Informativos plausibles | 244 |
| Verificaciones de la propia plataforma (D8, correcto) | 15 |
| Seguridad o acceso que debería ser aviso | 19 |
| Factura o banco que debería revisarse | 10 |
| Ofertas de liquidación de deuda (riesgo de suplantación) | 4 |

De los 19 de seguridad o acceso:
- R2-D3 cubre por asunto solo 4: 3 "olvidaste tu contraseña" y 1 "new login".
- "New Dashboard Login" (3), "CLI has been authorized" (1) y las verificaciones de correo de un proveedor de identidad (7) siguen sin cubrir: es un riesgo residual.

Como el dry-run real no pudo ejecutarse, estas cifras **no** están verificadas con el clasificador corregido.

## 10. Riesgos residuales

1. R2-C1, R2-C2 y R2-C3 (concurrencia). Requieren una migración autorizada: incremento atómico en la RPC y unicidad o bloqueo consultivo por `event_key`.
2. Filtro de importación `social` con BRAIN_V1 apagado (8 protegidos perdidos en el corpus). Es una decisión de producto.
3. Avisos de acceso con otras redacciones (véase la sección 9).
4. Un tercero puede subir `reminder_count` y `source_count` de un caso al responder en el hilo.
5. Recall legacy bajo (0.39) y 47 revisiones innecesarias. Son limitaciones conocidas del legacy.

## 11. Changelog y rollback

- `fix(motor-legacy): ronda 2 — R2-D1, R2-D2, R2-D3`.
- Rollback: `git revert` del merge de este PR. Mitigación operativa ya existente: `HMS_CASE_ENGINE_ENABLED=false`.
- No hay migraciones ni datos que revertir.

Evidencia (fuera del repo): `/workspace/auditorias/evidencia/ronda2_motor_2026-11-30/`.
