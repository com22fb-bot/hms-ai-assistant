# Pendiente 4 — Evaluación del motor de casos (estado y bloqueo)

- **Fecha:** 7-dic-2026, 8:35 p. m. (hora CDMX) · **Para:** LSCA Héctor M. Salcido Roacho
- **Estado:** **BLOQUEADO — requiere decisión de Héctor.** No se cambió código del motor.
- **Insumos (reutilizados, no se repitió ninguna corrida):** prueba integral en seco del 7-dic-2026 (`/workspace/prueba_integral_2026-12-07/`, `b4a7270`, AI_PROVIDER=mock, solo lectura, 0 escrituras verificadas por sha256); resultado del lote ciego 4 (13-oct-2026, cerebro v1); informe de correcciones del motor legacy (`motor_legacy_correcciones_2026-11-30.md`, L9).

## 1. Situación medida

| Fuente | Motor | Resultado |
|---|---|---|
| Lote ciego 4 (ASTRA) | Cerebro v1 (BRAIN_V1 encendido en prueba) | Global 44 % (umbral 85 %); seguridad 67 % (90 %); facturas 50 %; eventos 25 %; renovaciones 43 %; dedup 33 %; 1 alerta de seguridad probable oculta (L4-007) |
| L9 (recibos/pagos) | Legacy | Corregido y con pruebas el 30-nov (`test_l9_*`, `test_adv09_*`); precisión 0.81 / recall 0.407 con el flag apagado |
| Prueba integral 7-dic (1,633 correos reales, en seco) | Legacy (producción actual) | Solo **5 casos**; 155 en `review`, 505 `notice`, 501 `automated`; 211 de seguridad por catálogo pero solo 2 casos de seguridad; 0 errores |

## 2. Por qué no se corrige en silencio

- Los umbrales y la muestra de evaluación son **EVAL-01** (protocolo fijado el 29-oct-2026): límite absoluto, no se toca.
- Los lotes 3 y 4 midieron **cerebro v1**; mejorar esas cifras exige cambiar reglas de BRAIN_V1, que es límite absoluto, o cambiar la taxonomía o el umbral de creación de casos del motor legacy, que requiere su aprobación (regla de 4-dic).
- Subir el recall del legacy (5 casos de 1,633) cambia qué ve el usuario en producción: es un cambio funcional de fondo, no una corrección.

## 3. Opciones para decidir (una)

1. **Legacy primero (recomendada):** priorizar en el motor actual, con pruebas sintéticas, las 4 familias con más impacto de la prueba integral: alertas de seguridad (`automated`→caso), facturas/pagos pendientes, eventos y renovaciones. Medir antes y después con el mismo script en seco (`prueba_integral.py`).
2. **Cerebro v1:** retomar lotes 3, 4 y L9 sobre BRAIN_V1 (apagado), con un lote ciego nuevo de ASTRA.
3. **Esperar** a F2 del registro de contactos (correlación y atención) antes de tocar el motor.

## 4. Lo que sí quedó hecho hoy y ayuda a P4

- P3 (#229): respuestas del usuario vinculadas aunque lleguen en otro lote o desde otra cuenta, que eran causas de "mensajes ambiguos" y duplicados.
- P5 (#230): los enviados ya no se pierden por exclusiones; son evidencia de atención.
