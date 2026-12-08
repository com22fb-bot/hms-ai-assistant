/**
 * Registro del service worker (/sw.js). Solo en producción: en desarrollo los
 * archivos no llevan hash y la caché confundiría las pruebas.
 *
 * Un solo service worker para todo el sitio (alcance "/"): el mismo archivo
 * atiende la caché de la app y las notificaciones (que siguen apagadas hasta
 * que el usuario las active en Configuración).
 */
export const SW_URL = "/sw.js";

export function shouldRegisterServiceWorker(env: {
  nodeEnv: string | undefined;
  hasServiceWorker: boolean;
  secure: boolean;
  forceDev?: boolean;
}): boolean {
  if (!env.hasServiceWorker || !env.secure) return false;
  if (env.nodeEnv === "development" && !env.forceDev) return false;
  return true;
}

export async function registerDonextoServiceWorker(win: Window): Promise<ServiceWorkerRegistration | null> {
  const ok = shouldRegisterServiceWorker({
    nodeEnv: process.env.NODE_ENV,
    hasServiceWorker: "serviceWorker" in win.navigator,
    secure: win.isSecureContext,
    forceDev: process.env.NEXT_PUBLIC_PWA_DEV === "1",
  });
  if (!ok) return null;
  try {
    const registration = await win.navigator.serviceWorker.register(SW_URL, {
      scope: "/",
      updateViaCache: "none",
    });
    // Busca versión nueva al volver a la pestaña (cada despliegue se detecta).
    win.document.addEventListener("visibilitychange", () => {
      if (win.document.visibilityState === "visible") void registration.update().catch(() => undefined);
    });
    return registration;
  } catch {
    return null;
  }
}
