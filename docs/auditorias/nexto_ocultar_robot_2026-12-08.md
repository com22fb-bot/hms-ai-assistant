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
