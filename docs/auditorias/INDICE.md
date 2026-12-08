# Índice de auditorías DONEXTO

| Fecha (UTC-6) | Auditoría | Base | Archivos | Estado |
|---|---|---|---|---|
| 24-oct-2026 | Fase 1: identificación de casos, remitentes y asociación (reglas A–G) | `09f8ab0` (rama local integracion/candidato-v1-dashboard; no está en main) | [fase1/informe_fase1.md](fase1/informe_fase1.md), [fase1/escenarios_fase1.py](fase1/escenarios_fase1.py), [fase1/salida_escenarios.json](fase1/salida_escenarios.json) | Diagnóstico entregado |
| 24-oct-2026 | Fase 1, P0: alertas de seguridad (P0.1), asociación por evidencia (P0.2) e identidad propia (H4) | origin/main `6ff2979` | [fase1/p0_resultados.md](fase1/p0_resultados.md), `backend/tests/test_audit_phase1_regression.py` | LISTO PARA REVISIÓN (PR vinculado a #195) |
| 27-nov-2026 | CONTACTS_V1 F0+F1: interfaz de identidad y modelo canónico de participantes | origin/main `9ee269e` | [contactos/F0_F1.md](contactos/F0_F1.md), `backend/tests/test_contacts_f0_identity.py`, `backend/tests/test_contacts_f1_registry.py`, `backend/tests/db/test_contacts_f1_schema.py` | LISTO PARA REVISIÓN (sin fusionar) |
| 30-nov-2026 | Motor legacy: correcciones D1–D5 y contratos L1–L10 (diagnóstico DRY-RUN del 30-nov) | origin/main `03d4ab3` | [motor_legacy_correcciones_2026-11-30.md](motor_legacy_correcciones_2026-11-30.md), `backend/tests/test_motor_legacy_correcciones.py`, `backend/tests/motor_legacy_world.py` | INTEGRADO Y DESPLEGADO (30-nov-2026): PR #222, merge `6228914`, Railway `d4056b64` SUCCESS, health 200 v0.4.6. Auth admin BLOQUEADO. Ver la sección 9 del informe. |
| 07-dic-2026 | Pendiente 1: compuerta única de exclusiones (5 caminos + rutas antiguas de Gmail) y adjuntos sin bytes con descarga bajo demanda | origin/main `a9de952` | [pendiente1_compuerta_exclusiones_2026-12-07.md](pendiente1_compuerta_exclusiones_2026-12-07.md), `backend/tests/test_p1_*.py` | LISTO PARA REVISIÓN (sin fusionar ni desplegar) |

Registro central: issue #195. Todas las pruebas son unitarias con un cliente Supabase falso. Ninguna se ejecuta contra servicios reales.
