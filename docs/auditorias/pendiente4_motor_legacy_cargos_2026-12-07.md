# Pendiente 4 — Motor actual (legacy): cargos rechazados y pagos fallidos

- **Fecha:** 7-dic-2026 (hora CDMX) · **Para:** LSCA Héctor M. Salcido Roacho
- **Decisión de Héctor (7-dic 8:49 p. m.):** "Mejora primero el motor actual". BRAIN_V1, R1 y EVAL-01 intactos; sin migraciones, flags ni cambios de taxonomía.
- **Rama:** `fix/p4-motor-legacy-deteccion` · **Base:** `origin/main` `b6d3440`.

## 1. Método de medición (antes/después, en seco)

Script de la prueba integral del 7-dic (`prueba_integral.py` + `ro_client.py`): lee producción solo con GET, copia en memoria (FakeSupabase) y corre el pipeline real `classify_pending_messages → process_message → commit_fenced` sobre los **1,633** correos (Gmail 885, Yahoo 748). En las dos corridas: 0 intentos de escritura, hashes de las 8 tablas iguales antes y después, 0 errores.

## 2. Hallazgo principal de la línea base

De 1,633 correos, el motor abría **5 casos**. Los **cobros fallidos** quedaban ocultos como "aviso de banco" o "aviso de seguridad": por ejemplo, pagos de Stripe a Cursor, Railway y otro proveedor que no se pudieron cobrar, "Rechazo por saldo insuficiente" de un banco (82 correos), "Modifica tu forma de pago para seguir usando…" y "We had a problem billing your account". Son la prioridad **cargos** y nunca generaban un caso.

## 3. Cambio

1. `payment_signals.py` (nuevo, sin dependencias): detector `payment_failed()` (ES/EN: pago/cargo rechazado o fallido, saldo/fondos insuficientes, tarjeta declinada, "no pudimos procesar tu pago", "actualiza tu forma de pago para seguir…") con **guardas de publicidad** ("sin rechazos", cupón, "para empezar a usar").
2. Clasificador legacy: un cobro fallido es `action_required` ("revisa tu forma de pago desde el sitio oficial, no desde enlaces del correo"). Va **después** de la alerta de seguridad real y **antes** de los avisos de banco/seguridad que lo ocultaban. No aplica si el correo es de Promociones ni si el mismo texto es un comprobante saldado ("Pago recibido… Pagada", regla L9/E04).
3. Motor (`case_engine`): tema de evento `payment_failed` (ventana 14 días) con clave **dominio + firma del asunto**. Así, los reintentos del **mismo** cobro van a un solo caso, y comercios distintos del mismo procesador (stripe.com) quedan en casos separados. Un reintento unido por clave de evento es **evidencia**: no cuenta como recordatorio, no escala y no genera otra notificación. Tipo de caso: `payment`.

## 4. Métricas antes → después (mismos 1,633 correos)

| Métrica | Antes (`b6d3440`) | Después |
|---|---|---|
| Casos | 5 | **15** |
| Casos por tipo | general 2, meeting 1, payment 1, support 1 | general 2, meeting 1, **payment 9**, support 3 |
| Mensajes vinculados a caso | 9 | 106 |
| Notificaciones de panel que se generarían | 7 | 20 (sin el ajuste de reintentos eran 101) |
| `action_required` | 5 | 102 |
| Errores | 0 | 0 |

**Casos nuevos (10):** 3 de Stripe (un comercio cada uno: Cursor, Railway y otro proveedor; 2–3 reintentos agrupados), 2 de "Rechazo por saldo insuficiente" del banco (1 y 81 avisos agrupados, separados por la ventana de 14 días), 2 de "Notificación" del mismo banco (texto de rechazo en el cuerpo), GitHub billing, YouTube Premium y Gemini (forma de pago).

**Falsos positivos evidentes:** 1 en la primera versión ("Your $5 Amazon Music coupon is waiting… update your payment method to start using"); se corrigió con la guarda de publicidad y tiene prueba. Después: **0 evidentes**. A vigilar: los 2 casos "Notificación Banco Azteca" van separados de "Rechazo por saldo insuficiente" porque el asunto es distinto (posible duplicado conceptual del mismo banco).

**Corpus de evaluación del CI** (`scripts/eval_brain.py --flag both --check`): métricas idénticas antes y después (OFF: precision 0.81, recall 0.407; ON: 0.967 / 0.983). Aceptación OK.

## 5. Pruebas

`backend/tests/test_p4_motor_cargos_fallidos.py`: 18 casos (detector positivo ×7, negativos ×5, clasificador, recibo pagado manda, promociones, firma, motor con un caso por comercio y sin notificación por reintento, precedencia de seguridad). En `b6d3440` fallan (el módulo no existe). Con el cambio: **18 pasan**. Prueba de mutación: si se desactiva el ajuste de reintentos, la prueba del motor falla. Suite completa: todo pasa salvo las 2 fallas preexistentes de entorno en `test_microsoft_oauth.py` (también en main).

## 6. Autorrevisión adversarial

| Ataque / riesgo | Resultado |
|---|---|
| Publicidad que menciona rechazos ("sin rechazos", cupón, "para empezar a usar") | Guardas + prueba; Promociones de Gmail excluido |
| Comprobante pagado con asunto "Cargo fallido" | No se vuelve acción (E04 sigue pasando) |
| Alerta de seguridad con texto de pago | La regla de seguridad va primero (prueba) |
| Phishing "actualiza tu forma de pago" | Crea caso con la instrucción de ir al sitio oficial, nunca a los enlaces; no se ocultaría |
| Avalancha de notificaciones por reintentos | Reintentos = evidencia de nivel 1; 101 → 20 en datos reales |
| Mezcla de comercios del mismo procesador | Firma de asunto por comercio (prueba) |
| Cruce de buzones por clave de evento | Sin cambio: L2 sigue exigiendo destinatarios coincidentes |

## 7. Propuestas que requieren decisión de Héctor (no implementadas)

1. **Alertas de seguridad de Google** ("Alerta de seguridad", unas 100 en 4 meses): hoy son aviso por la regla D1, porque son condicionales ("si no fuiste tú…"). Su decisión del 9-oct ("la misma alerta en varios buzones = un caso") sugiere convertirlas en un caso agrupado. Cambia la regla D1.
2. **Pedidos** ("Tu compra está en camino", "Compraste…", "Llegó tu compra"): hoy son aviso. Propuesta: un caso de seguimiento por compra que se cierra con "Llegó". Toca la taxonomía de Pedidos.
3. **Facturas recibidas** ("Envío de factura correspondiente al mes…"): hoy quedan en revisión. Propuesta: caso de pago si trae monto y fecha límite.
4. **Catálogo de áreas:** "other" concentra el 43 % y hay asignaciones discutibles (YouTube en "social", preventas de banco en "events"). Es un cambio de taxonomía.

Sin escrituras en producción, sin migraciones, sin flags.
