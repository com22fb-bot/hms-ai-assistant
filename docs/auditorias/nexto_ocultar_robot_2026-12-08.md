# Control para ocultar el robot guía Nexto ("robotito") — PROPUESTA, SIN FUSIONAR

**Para:** LSCA Héctor M. Salcido Roacho
**Fecha:** 8-dic-2026 (pedido 1:55 p. m. CDMX)
**Rama:** feat/nexto-ocultar-robot (base origin/main 0990e72)
**Estado:** LISTO PARA REVISIÓN. No fusionar hasta la segunda confirmación de Héctor.

## Qué es el robotito
Es **Nexto**, el robot guía flotante de app.donexto.com (`components/nucleo/NextoDock.tsx`, montado en `NucleoApp.tsx`).
Se puede arrastrar; al pasar el cursor o soltarlo sobre una opción explica qué es, con botón "Escuchar".
Ya existía un interruptor "Asistente guía (robot)" en Configuración › Apariencia (preferencia `prefs.guide`),
que se sincroniza con el servidor (`PUT /api/hms/preferences`).

## Qué agrega
1. Una **"×"** pequeña en la esquina del robot. Al tocarla, el robot se oculta **solo en este dispositivo**.
2. El interruptor existente de Configuración › Apariencia muestra "apagado" si se ocultó con la ×, y al activarlo vuelve a mostrar el robot.
   Debajo aparece: "Ocultaste el robot en este dispositivo. Actívalo aquí para volver a verlo."
3. Guardado en localStorage por usuario (`donexto.nucleo.nexto.hidden.v1:<userId>`). **No escribe en la base de datos.**
   La preferencia `prefs.guide` no cambia al usar la ×.

## Pruebas
- `frontend/lib/nucleo/nextoVisibility.test.ts`: 5 pruebas (por defecto visible, ocultar/mostrar, por usuario, almacenamiento bloqueado, combinación con la preferencia).
- Pruebas frontend existentes: 318 pasan. tsc y build OK.

## Ampliación (Héctor, 8-dic-2026 2:07 p. m.): miniatura para volver a encender
- Cuando Nexto se oculta con la ×, aparece una **miniatura del robot** (botón redondeado de 40×44 px en laptop,
  36×40 px en móvil) en la **esquina inferior derecha**, en todas las pantallas de la app.
- En móvil queda por encima de la barra inferior (92 px + área segura) para no taparla.
- Al tocarla, Nexto vuelve y la miniatura desaparece. Etiqueta accesible y tooltip: "Mostrar a Nexto" (5 idiomas).
- Usa el mismo estado local por dispositivo/usuario que la × y el interruptor de Configuración › Apariencia. Sin escrituras en BD.
- Si la preferencia del guía está apagada en Configuración, no aparece ni el robot ni la miniatura.

Pruebas: `lib/nucleo/nextoRestore.test.ts` (5) + `nextoVisibility.test.ts` (5). Suite frontend: 328 pasan. tsc y build OK.
Capturas (vista de diseño con datos de ejemplo): /workspace/nexto_capturas/A_laptop_nexto_con_x.png,
B_laptop_oculto_miniatura.png, C_movil_oculto_miniatura.png, D_movil_nexto_de_vuelta.png.
