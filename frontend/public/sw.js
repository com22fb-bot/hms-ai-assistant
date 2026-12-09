/* Donexto — service worker (PWA instalable).
 *
 * Estrategia conservadora, pensada para no guardar NUNCA datos personales:
 *  - Solo se guarda la "cáscara" estática: /_next/static/* (archivos con hash),
 *    íconos, marca, manifest y la página sin conexión.
 *  - NO se guarda ninguna respuesta de /api, /auth, /admin, otros dominios
 *    (api.donexto.com, supabase, google…), peticiones que no sean GET, ni
 *    ninguna página HTML visitada ni datos RSC de Next.
 *  - HTML: red primero. Si no hay red, se muestra /offline (en español).
 *  - Versión de caché: al activarse se borran todas las cachés "donexto-*" que
 *    no sean la actual. skipWaiting + clients.claim: cada despliegue toma el
 *    control sin esperar a cerrar pestañas.
 *  - Notificaciones push: solo la estructura (push / notificationclick). No hay
 *    suscripción ni envío desde este archivo; se activan desde Configuración
 *    cuando se decida (ver docs/auditorias/pwa_instalable_2026-12-08.md).
 *
 * Sube SW_VERSION cuando cambies la lógica de este archivo o los archivos
 * sin hash (íconos, offline.html servido en /offline). El HTML y los chunks con hash no la necesitan.
 */
const SW_VERSION = "v2";
const CACHE_PREFIX = "donexto-";
const SHELL_CACHE = CACHE_PREFIX + "shell-" + SW_VERSION;
// Sin extensión: Cloudflare Static Assets redirige /offline.html → /offline (307).
// Guardar una respuesta redirigida hace que el navegador la rechace al navegar sin red.
const OFFLINE_URL = "/offline";
const PRECACHE = [
  OFFLINE_URL,
  "/manifest.webmanifest",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
  "/icons/apple-touch-icon-180.png",
];

// Rutas que jamás pasan por este service worker (siempre red directa).
const NEVER_HANDLE = [/^\/api(\/|$)/, /^\/auth(\/|$)/, /^\/admin(\/|$)/, /^\/_next\/data\//, /^\/hms-sw\.js$/, /^\/sw\.js$/];
// Archivos estáticos sin hash que se sirven de caché y se refrescan en segundo plano.
const STATIC_REFRESH = [/^\/icons\//, /^\/brand\//, /^\/manifest\.webmanifest$/, /^\/favicon\.ico$/];

function isSameOriginGet(request, url) {
  return request.method === "GET" && url.origin === self.location.origin;
}

function isNeverHandled(request, url) {
  if (NEVER_HANDLE.some((re) => re.test(url.pathname))) return true;
  // Next.js RSC / prefetch: contienen datos de la sesión, nunca se tocan.
  if (url.searchParams.has("_rsc")) return true;
  if (request.headers.get("RSC") || request.headers.get("Next-Router-State-Tree")) return true;
  // Peticiones con credenciales o autorización explícita.
  if (request.headers.get("Authorization")) return true;
  return false;
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(SHELL_CACHE);
      await Promise.all(
        PRECACHE.map(async (path) => {
          try {
            const response = await fetch(new Request(path, { cache: "reload" }));
            if (response && response.ok) await cache.put(path, await withoutRedirect(response));
          } catch {
            /* sin red al instalar: se reintenta en la próxima versión */
          }
        }),
      );
      await self.skipWaiting();
    })(),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const names = await caches.keys();
      await Promise.all(
        names
          .filter((name) => name.startsWith(CACHE_PREFIX) && name !== SHELL_CACHE)
          .map((name) => caches.delete(name)),
      );
      await self.clients.claim();
    })(),
  );
});

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "SKIP_WAITING") self.skipWaiting();
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  let url;
  try {
    url = new URL(request.url);
  } catch {
    return;
  }
  if (!isSameOriginGet(request, url) || isNeverHandled(request, url)) return;

  // HTML: red primero; sin red, página de "Sin conexión". Nunca se guarda HTML.
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request).catch(async () => {
        const cached = await caches.match(OFFLINE_URL);
        return (
          cached ||
          new Response("Sin conexión", {
            status: 503,
            headers: { "Content-Type": "text/plain; charset=utf-8" },
          })
        );
      }),
    );
    return;
  }

  // Chunks con hash de Next: inmutables, caché primero.
  if (url.pathname.startsWith("/_next/static/")) {
    event.respondWith(cacheFirst(request));
    return;
  }

  if (STATIC_REFRESH.some((re) => re.test(url.pathname))) {
    event.respondWith(staleWhileRevalidate(request, event));
    return;
  }
  // Todo lo demás: red normal, sin intervenir.
});

/** Una respuesta que pasó por una redirección no puede responder a una navegación: se copia sin esa marca. */
async function withoutRedirect(response) {
  if (!response.redirected) return response;
  const body = await response.blob();
  return new Response(body, {
    status: response.status,
    statusText: response.statusText,
    headers: response.headers,
  });
}

async function cacheFirst(request) {
  const cache = await caches.open(SHELL_CACHE);
  const hit = await cache.match(request);
  if (hit) return hit;
  const response = await fetch(request);
  if (response && response.ok && response.type === "basic") {
    await cache.put(request, response.clone());
  }
  return response;
}

async function staleWhileRevalidate(request, event) {
  const cache = await caches.open(SHELL_CACHE);
  const hit = await cache.match(request);
  const refresh = fetch(request)
    .then(async (response) => {
      if (response && response.ok && response.type === "basic") {
        await cache.put(request, response.clone());
      }
      return response;
    })
    .catch(() => undefined);
  if (hit) {
    event.waitUntil(refresh);
    return hit;
  }
  const fresh = await refresh;
  return fresh || Response.error();
}

/* ---- Notificaciones push: estructura lista, APAGADA --------------------------
 * Estos manejadores solo reaccionan si el navegador entrega un push a una
 * suscripción existente. Este archivo no crea suscripciones ni envía nada.
 */
self.addEventListener("push", (event) => {
  let payload = {
    title: "Donexto",
    body: "Nueva alerta de Donexto",
    url: "/",
    lang: "es",
    vibrate: [80, 40, 80, 40, 160],
  };

  try {
    if (event.data) {
      payload = { ...payload, ...event.data.json() };
    }
  } catch {
    if (event.data) payload.body = event.data.text();
  }

  const options = {
    body: payload.body,
    icon: "/icons/icon-192.png",
    badge: "/icons/icon-192.png",
    tag: payload.notificationId || payload.type || "donexto-alert",
    renotify: true,
    lang: payload.lang || "es",
    data: { url: payload.url || "/", lang: payload.lang || "es" },
    vibrate: Array.isArray(payload.vibrate) ? payload.vibrate : [80, 40, 80, 40, 160],
    actions: [{ action: "open", title: "Abrir Donexto" }],
  };

  event.waitUntil(
    (async () => {
      await self.registration.showNotification(payload.title || "Donexto", options);
      const windows = await clients.matchAll({
        type: "window",
        includeUncontrolled: true,
      });
      for (const client of windows) {
        client.postMessage({
          type: "donexto-alert",
          title: payload.title,
          body: payload.body,
          lang: payload.lang || "es",
        });
      }
    })(),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = new URL(event.notification.data?.url || "/", self.location.origin).href;

  event.waitUntil(
    clients.matchAll({ type: "window", includeUncontrolled: true }).then((windows) => {
      for (const client of windows) {
        if (client.url.startsWith(self.location.origin) && "focus" in client) {
          client.navigate(target);
          return client.focus();
        }
      }
      return clients.openWindow ? clients.openWindow(target) : undefined;
    }),
  );
});
