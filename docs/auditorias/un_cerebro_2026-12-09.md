# Un solo cerebro — 9 dic 2026, 22:10 UTC

Decisión de esta sesión, para la siguiente. No se encendió `BRAIN_V1`. No se cambió el clasificador. No se escribió en los buzones.

## Qué hay hoy

Hay dos motores. Entra uno u otro según `BRAIN_V1_ENABLED`. Si la variable no está, vale `false`. En producción está apagada, así que corre el motor legacy.

1. El lector guarda el correo (Gmail, Outlook, IMAP de Yahoo e iCloud).
2. `classify_message` le pone una categoría y dice si merece caso (`actionable`).
3. Solo si merece caso, `process_message` busca un caso abierto del mismo espacio y, si no hay, crea uno.
4. El vínculo queda en `case_messages`. Desde S2, la base rechaza un vínculo cuyo buzón y caso estén en espacios distintos.

El cerebro v1 (`find_case_v1` y las reglas de factura, cita, pago y duplicado) no corre en producción. Si se enciende, reemplaza el paso 2 y 3 por `classify_pending_messages_v1`.

## Qué midió Grok, y qué no

Son tres pruebas distintas. No se pueden sumar.

| Prueba | Motor | Qué salió |
|---|---|---|
| `eval_brain.py` en CI, corpus sintético | Legacy apagado | Precisión 0.81, recall 0.407 |
| El mismo corpus con la bandera encendida | Cerebro v1 | Precisión 0.967, recall 0.983 |
| Lote ciego 4 de ASTRA, 13-oct-2026 | Cerebro v1 | 44 % global. El umbral pedido era 85 %. Seguridad 67 %, facturas 50 %, eventos 25 %, renovaciones 43 %, dedup 33 % |
| Seco del 7-dic, 1 633 correos reales, 0 escrituras | Legacy, el de producción | 5 casos. 155 `review`, 505 `notice`, 501 `automated`. 211 marcas de seguridad por catálogo y 2 casos de seguridad |

El corpus del CI premia al cerebro v1. El lote ciego, con correo que el motor no había visto, lo reprueba. El seco de los 1 633 es el motor que sí está en producción: casi no abre casos. Esa es la falla de lógica, no un interruptor olvidado.

## Campos estándar

El hilo de un caso, en el correo de internet, se arma con RFC 5322: `Message-ID`, `In-Reply-To`, `References`, `From`, `To`, `Cc`, `Date` y `Subject`. El `threadId` de Gmail y el `conversationId` de Outlook son pistas del proveedor. No cruzan de un buzón a otro.

| Lector | Message-ID | In-Reply-To | References | Pista del proveedor |
|---|---|---|---|---|
| Gmail | sí | sí | sí | `threadId` |
| IMAP (Yahoo e iCloud) | sí | sí | sí | asunto normalizado |
| Outlook / Graph | sí (`internetMessageId`) | se guarda vacío | se guarda vacío | `conversationId` |

Outlook es el hueco de campos. Graph puede entregar `internetMessageHeaders`. Hoy el import no las pide y anula `in_reply_to`.

## Un solo cerebro

El cerebro de Donexto es el motor legacy que ya corre. El v1 se queda apagado. No se fusionan los dos. Un caso es un hilo en el que una persona tiene que hacer algo: pagar, contestar, confirmar o presentarse. Un recibo automático, un aviso y una promoción no abren caso; se etiquetan y siguen en el buzón.

Orden para acercarlo a los casos reales, una familia a la vez, midiendo con el mismo seco de los 1 633 antes y después:

1. Guardar `In-Reply-To` y `References` de Outlook. Sin eso, Hotmail no puede unir una respuesta a su mensaje.
2. Alertas de seguridad que hoy caen en `automated` y no abren caso.
3. Facturas y pagos pendientes.
4. Eventos.
5. Renovaciones.

Eso es la opción que Héctor ya eligió el 7-dic: mejorar el motor actual. El duplicado de `find_case_v1` sin espacio queda archivado en el cerebro mientras v1 esté apagado. No se enciende v1 para “arreglar” el recall del corpus sintético. OBS-05, la regla que marca el mensaje como procesado aunque la escritura falle, también se queda en el motor. OBS-06 es S5 de seguridad.

## Herramienta

No hace falta otro modelo. La herramienta es el seco que ya existe (`prueba_integral`, 7-dic: 1 633 correos, 0 escrituras) más un conteo de cabeceras por proveedor: cuántos mensajes traen `Message-ID`, `In-Reply-To` y `References`. El lote ciego nuevo se hace cuando esas cuatro familias hayan cambiado el motor, no antes.
