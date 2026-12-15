/**
 * Sesión que no se cierra sola (app instalada y web).
 *
 * Decisión de Héctor (15-dic-2026): quien ya se registró y verificó su correo
 * abre la app instalada sin volver a entrar. La sesión solo termina si la
 * persona cierra sesión a propósito, si el servidor la revoca o si es un
 * equipo nuevo.
 *
 * Antes, al abrir la app sin internet (o si Supabase tardaba), la validación
 * fallaba y la app cerraba la sesión en TODOS los equipos (signOut global).
 * Ahora:
 *  - una falla de red NO cierra la sesión: se usa la sesión guardada y se
 *    vuelve a validar al regresar el internet;
 *  - solo un rechazo real del servidor (sesión revocada, usuario borrado)
 *    limpia la sesión, y solo en ese equipo;
 *  - «Cerrar sesión» cierra solo este equipo; los demás siguen abiertos.
 *
 * Interruptor: LOGIN_PERSISTENT_INSTALLED_ENABLED=false en Railway
 * (/auth/login/features) regresa al comportamiento anterior en la siguiente
 * apertura de la app.
 */

export type LoginFeatures = {
  persistentInstalled: boolean;
  passkey: boolean;
};

export const LOGIN_FEATURES_PATH = "/auth/login/features";
export const LOGIN_FEATURES_KEY = "donexto_login_features_v1";

/** Sin respuesta del servidor: sesión persistente sí, huella no (hasta confirmar). */
export const DEFAULT_LOGIN_FEATURES: LoginFeatures = {
  persistentInstalled: true,
  passkey: false,
};

type KeyValueStorage = Pick<Storage, "getItem" | "setItem">;

export function parseLoginFeatures(payload: unknown): LoginFeatures {
  if (!payload || typeof payload !== "object") {
    return { ...DEFAULT_LOGIN_FEATURES };
  }
  const record = payload as Record<string, unknown>;
  const persistent = record.persistent_installed ?? record.persistentInstalled;
  const passkey = record.passkey;
  return {
    persistentInstalled:
      typeof persistent === "boolean" ? persistent : DEFAULT_LOGIN_FEATURES.persistentInstalled,
    passkey: typeof passkey === "boolean" ? passkey : DEFAULT_LOGIN_FEATURES.passkey,
  };
}

export function readCachedLoginFeatures(storage: KeyValueStorage | null | undefined): LoginFeatures {
  if (!storage) {
    return { ...DEFAULT_LOGIN_FEATURES };
  }
  try {
    const raw = storage.getItem(LOGIN_FEATURES_KEY);
    return raw ? parseLoginFeatures(JSON.parse(raw)) : { ...DEFAULT_LOGIN_FEATURES };
  } catch {
    return { ...DEFAULT_LOGIN_FEATURES };
  }
}

export function writeCachedLoginFeatures(
  storage: KeyValueStorage | null | undefined,
  features: LoginFeatures,
): void {
  try {
    storage?.setItem(
      LOGIN_FEATURES_KEY,
      JSON.stringify({ persistent_installed: features.persistentInstalled, passkey: features.passkey }),
    );
  } catch {
    // Modo privado o almacenamiento lleno: se usan los valores por defecto.
  }
}

/**
 * Lee los interruptores del servidor y los guarda para la siguiente apertura
 * (la app instalada puede abrir sin internet). Si falla, devuelve lo guardado.
 */
export async function refreshLoginFeatures(
  fetchImpl: typeof fetch,
  url: string,
  storage: KeyValueStorage | null | undefined,
): Promise<LoginFeatures> {
  try {
    const response = await fetchImpl(url, { method: "GET", cache: "no-store" });
    if (!response.ok) {
      return readCachedLoginFeatures(storage);
    }
    const features = parseLoginFeatures(await response.json());
    writeCachedLoginFeatures(storage, features);
    return features;
  } catch {
    return readCachedLoginFeatures(storage);
  }
}

type DisplayWindow = {
  matchMedia?: (query: string) => { matches: boolean };
  navigator?: object;
};

/** App instalada: PWA (standalone/fullscreen/minimal-ui), TWA de Android, iOS. */
export function isInstalledDisplay(win: DisplayWindow | null | undefined): boolean {
  if (!win) {
    return false;
  }
  try {
    if ((win.navigator as { standalone?: boolean } | undefined)?.standalone) {
      return true;
    }
    const media = win.matchMedia;
    if (typeof media !== "function") {
      return false;
    }
    return ["standalone", "fullscreen", "minimal-ui", "window-controls-overlay"].some(
      (mode) => media.call(win, "(display-mode: " + mode + ")").matches,
    );
  } catch {
    return false;
  }
}

export type AuthFailureKind = "network" | "rejected";

type ErrorLike = { name?: unknown; status?: unknown; message?: unknown; code?: unknown };

/**
 * ¿La validación falló por la red (sin internet, servidor caído, tiempo de
 * espera) o porque el servidor rechazó la sesión?
 */
export function classifyAuthFailure(error: unknown, online: boolean): AuthFailureKind {
  if (!online) {
    return "network";
  }
  if (!error || typeof error !== "object") {
    return "rejected";
  }
  const item = error as ErrorLike;
  const name = typeof item.name === "string" ? item.name : "";
  if (name === "AuthSessionMissingError") {
    return "rejected";
  }
  if (name === "AuthRetryableFetchError" || name === "AbortError" || name === "TimeoutError") {
    return "network";
  }
  const status = typeof item.status === "number" ? item.status : null;
  if (status !== null && (status === 0 || status === 408 || status === 429 || status >= 500)) {
    return "network";
  }
  const message = typeof item.message === "string" ? item.message : "";
  if (status === null && /failed to fetch|networkerror|load failed|network request failed|fetch failed/i.test(message)) {
    return "network";
  }
  return "rejected";
}

export type BootstrapFailureAction = "keep_local" | "invalidate";

export function bootstrapFailureAction(input: {
  error: unknown;
  online: boolean;
  persistent: boolean;
}): BootstrapFailureAction {
  if (!input.persistent) {
    return "invalidate";
  }
  return classifyAuthFailure(input.error, input.online) === "network" ? "keep_local" : "invalidate";
}

/** Cerrar sesión: con la sesión persistente, solo en este equipo. */
export function signOutScope(persistent: boolean): "local" | "global" {
  return persistent ? "local" : "global";
}

export function supabaseStorageKey(supabaseUrl: string | undefined): string | null {
  if (!supabaseUrl) {
    return null;
  }
  try {
    const host = new URL(supabaseUrl).hostname;
    const ref = host.split(".")[0];
    return ref ? "sb-" + ref + "-auth-token" : null;
  } catch {
    return null;
  }
}

export type StoredSession = {
  access_token: string;
  refresh_token: string;
  expires_at?: number;
  user: { id: string; email?: string } & Record<string, unknown>;
} & Record<string, unknown>;

/** La sesión que Supabase dejó guardada en este equipo (sin red). */
export function readStoredSession(
  storage: Pick<Storage, "getItem"> | null | undefined,
  key: string | null,
): StoredSession | null {
  if (!storage || !key) {
    return null;
  }
  try {
    const raw = storage.getItem(key);
    if (!raw) {
      return null;
    }
    const parsed = JSON.parse(raw) as Record<string, unknown>;
    const candidate = (parsed.currentSession ?? parsed) as Record<string, unknown>;
    const user = candidate.user as Record<string, unknown> | undefined;
    if (
      typeof candidate.access_token !== "string"
      || typeof candidate.refresh_token !== "string"
      || !candidate.refresh_token
      || !user
      || typeof user.id !== "string"
      || !user.id
    ) {
      return null;
    }
    return candidate as StoredSession;
  } catch {
    return null;
  }
}
