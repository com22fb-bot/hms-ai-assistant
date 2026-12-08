/* Compatibilidad: dispositivos que ya registraron /hms-sw.js (notificaciones)
 * pasan a usar el mismo service worker que /sw.js. No duplicar lógica aquí. */
importScripts("/sw.js");
