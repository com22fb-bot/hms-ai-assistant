# P4 · cleverbridge "pago no autorizado" = cobro fallido

**Para:** LSCA Héctor M. Salcido Roacho
**Fecha:** 8-dic-2026 (aprobado 1:54 p. m. CDMX, segunda confirmación)
**Rama:** feat/p4-cleverbridge-pago-no-autorizado (base origin/main 0990e72)

## Cambio
`backend/app/services/payment_signals.py`: la señal `payment_failed` reconoce ahora
"pago no (ha sido) autorizado" y "payment (was) not authorized/authorised".
Solo "pago/payment" en singular: "retiros no autorizados" (publicidad de seguridad de Clip) no cuenta.
Misma línea que PR #233: el clasificador lo marca "Requiere acción" y el motor agrupa reintentos en un caso de pago.

## Muestra de solo lectura (1,633 correos, dry-run)
| | Después de PR #233 | Con este cambio |
|---|---|---|
| Casos | 15 | 16 |
| Casos de pago | 9 | 10 |
| Correos ligados a caso | 106 | 108 |
| Notificaciones | 20 | 21 |
| Escrituras / errores | 0 / 0 | 0 / 0 |

Único cambio por correo: los 2 de cleverbridge ("N.º de referencia …: pago no autorizado para CCleaner Professional")
pasan de "automated / sin caso" a "action_required / payment", en un solo caso.

## BBVA "Conozca el estatus actual de su crédito"
Sin cambios. En la muestra sigue como action_required y caso de pago (antes y después). Héctor: "prefiero avisar de cualquier vencimiento".

## Pruebas
`backend/tests/test_p4_cleverbridge_pago_no_autorizado.py`: 9 pruebas (detección ES/EN, negativos "retiros no autorizados",
clasificador, motor: 2 correos → 1 caso, 1 notificación). Suite backend: 1495 pasan; 2 fallos microsoft_oauth preexistentes.
eval_brain sin cambios (OFF 0.81/0.407, ON 0.967/0.983).

## Límites
Sin R1, EVAL-01, BRAIN_V1, migraciones, flags ni cambios de catálogo.
