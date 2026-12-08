/**
 * Botón "Desconectar Google" (Configuración › Correo).
 *
 * Solo se muestra cuando el buzón activo es Google por OAuth. El backend
 * (POST /auth/google/disconnect) borra únicamente las credenciales OAuth
 * guardadas de ese buzón y lo marca "disconnected"; no borra correos ni casos.
 * Si el buzón activo es de otro proveedor responde 200 con connected=true y un
 * mensaje: eso NO es éxito.
 */

export type DisconnectFetch = (
  input: string,
  init?: { method?: string; cache?: RequestCache },
) => Promise<{ ok: boolean; status: number; json: () => Promise<unknown> }>;

export function isGoogleOAuthMailbox(
  connected: boolean,
  provider: string | null | undefined,
): boolean {
  if (!connected) return false;
  const value = (provider ?? "google").trim().toLowerCase();
  return value === "" || value === "google";
}

export type DisconnectResult =
  | { ok: true }
  | { ok: false; status: number; reason: "http" | "not_google" | "network" };

export async function disconnectGoogleMailbox(
  fetcher: DisconnectFetch,
  apiBase: string,
): Promise<DisconnectResult> {
  const base = apiBase.endsWith("/") ? apiBase : `${apiBase}/`;
  let response: Awaited<ReturnType<DisconnectFetch>>;
  try {
    response = await fetcher(`${base}auth/google/disconnect`, {
      method: "POST",
      cache: "no-store",
    });
  } catch {
    return { ok: false, status: 0, reason: "network" };
  }
  if (!response.ok) {
    return { ok: false, status: response.status, reason: "http" };
  }
  let payload: { connected?: unknown; provider?: unknown } = {};
  try {
    payload = ((await response.json()) ?? {}) as typeof payload;
  } catch {
    payload = {};
  }
  // El backend no desconectó porque el buzón activo es de otro proveedor.
  if (payload.connected === true) {
    return { ok: false, status: response.status, reason: "not_google" };
  }
  return { ok: true };
}
