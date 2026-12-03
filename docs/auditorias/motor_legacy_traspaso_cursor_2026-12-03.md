# Traspaso Grok Bot → Cursor (3-dic-2026)

Para: LSCA Héctor M. Salcido Roacho · Ejecutor: Cursor (nube) · Sin secretos.

## Límites respetados en esta sesión

Sin merge de #224/#225, sin deploy, sin migraciones en producción, sin tocar R1/EVAL-01,
BRAIN_V1, CONTACTS_V1, push, `_recover_recent_unprocessed`, buzones reales ni secretos.

## Referencia de estado heredado (Grok, 2C entregada ~13:18 CDMX)

| Campo | Valor |
| --- | --- |
| PR | [#225](https://github.com/com22fb-bot/hms-ai-assistant/pull/225) abierto |
| Rama | `fix/motor-legacy-ronda2b-concurrencia` (base: rama #224) |
| `main` | `a9de952` |
| Head PR | `c96db790d74500edb4e201c66a96b4bd75c736e2` |
| C4 | `4bc9a0d007245d253a6493a045dacfc1616f21cb` |
| Referencia 2B | `bf1c0af033b3f64b9a773b0e66214f608c272257` |
| Informe 2C | `docs/auditorias/motor_legacy_ronda2c_2026-12-03.md` (commit informe `1705d09`) |
| Dictamen Grok | **APTO PARA REVISIÓN** (motor **no** apto para producción) |

## Acciones de Cursor en esta sesión

1. Lectura completa del informe `motor_legacy_ronda2c_2026-12-03.md`.
2. Verificación de CI en head `c96db790` vía API de GitHub (no merge).
3. Revisión de Bugbot, Approval Agent y Security Reviewer en #225.
4. Autorrevisión adversarial de los 2 hallazgos de Bugbot contra el código en `c96db790`.
5. Este archivo de continuidad para que Grok Bot retome al renovar cuota.

**Costo directo de esta entrega:** ~0 USD pagados (solo lectura y documentación; sin cómputo
adicional facturable desglosado). Equivalente referencial: ~0 MXN (sin tipo de cambio ejecutado).

## CI en `c96db790` (evidencia verificable)

| Check | Conclusión | Evidencia |
| --- | --- | --- |
| `test` (GitHub Actions) | success | run [47183337385](https://github.com/com22fb-bot/hms-ai-assistant/actions/runs/47183337385) |
| Cursor Bugbot | **neutral** (2 hallazgos) | [check run 144528394281](https://github.com/com22fb-bot/hms-ai-assistant/runs/144528394281) |
| Cursor Approval Agent | success | [agente bc-9eca16b8](https://cursor.com/agents/bc-9eca16b8-fc95-45cb-8d08-fb60f9fa2b0d) |
| Cursor Security Reviewer | success | [agente bc-e06b1182](https://cursor.com/agents/bc-e06b1182-f4e1-4163-9926-6c9766c4123d) |

**Nota:** Approval en `bf1c0af` quedó **DISMISSED**; la revisión vigente de Bugbot es sobre `c96db790`
(review [6176856180](https://github.com/com22fb-bot/hms-ai-assistant/pull/225#pullrequestreview-6176856180)).

## Resumen Bugbot (2 ítems, severidad media)

### BB-01 — `statuses` ausente en `insert_guarded` (SQL 002)

- **Hallazgo:** Si `guard` no trae clave `statuses`, `jsonb_typeof` es NULL y no dispara 22023;
  `status = ANY(NULL)` no matchea → posible duplicado.
- **Autorrevisión:** El único productor conocido (`case_engine`, ~L1072) **siempre** envía
  `{"statuses": list(_OPEN_STATUSES)}`. Riesgo real solo con llamadas forjadas o futuros clientes.
- **Estado propuesto:** endurecimiento recomendable (`v_guard ? 'statuses'` o rechazo explícito);
  **no bloqueante** para revisión GPT-6 si el despliegue sigue el camino valla documentado.

### BB-02 — RPC `20261130_001` ignora campos de hilo en guarda mixta

- **Hallazgo:** Con solo 001 en BD, alta con hilo + `event_key` no serializa por hilo.
- **Autorrevisión:** **Ya documentado** en informe 2C (orden: migración 002 antes que código;
  despliegue parcial = carrera abierta). No es regresión inadvertida; es condición operativa.
- **Estado propuesto:** aceptar como riesgo operativo; exigir checklist de despliegue conjunto
  001+002+código si Héctor autoriza aplicación.

## Dictamen Cursor (no sustituye a GPT-6)

| Entrega | Estado |
| --- | --- |
| Ronda 2C / R2-C4 en rama #225 | **LISTO PARA REVISIÓN** (alineado con Grok) |
| Correcciones Bugbot obligatorias | **REQUIERE CORRECCIONES** solo si GPT-6 exige defensa en profundidad BB-01 |
| Merge / migración / prod | **BLOQUEADO** hasta orden escrita de Héctor post-GPT-6 |

## Puntero para Grok Bot (reanudar)

1. GPT-6 audita `motor_legacy_ronda2c_2026-12-03.md` + este traspaso.
2. Si GPT-6 pide BB-01: parche en `20261130_002` + prueba PG17; nuevo SHA por entrega.
3. Observaciones abiertas sin cambio en esta sesión: OBS-R2C-FP-01..03, OBS-RUTAS-DIRECTAS,
   OBS-23505, DON-14, DON-12, vencimientos Cursor/Railway/ChatGPT.
4. No fusionar #224/#225 ni aplicar `20261130_001`/`002` sin orden escrita.

## SHA de continuidad

Tras commit de este archivo, usar `git rev-parse HEAD` en rama `fix/motor-legacy-ronda2b-concurrencia`
como puntero de reanudación (ver mensaje de commit).