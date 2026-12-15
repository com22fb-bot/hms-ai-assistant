import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  DEFAULT_LOGIN_FEATURES,
  LOGIN_FEATURES_KEY,
  bootstrapFailureAction,
  classifyAuthFailure,
  isInstalledDisplay,
  parseLoginFeatures,
  readCachedLoginFeatures,
  readStoredSession,
  refreshLoginFeatures,
  signOutScope,
  supabaseStorageKey,
  writeCachedLoginFeatures,
} from "./sessionPersistence.ts";

function memoryStorage(initial: Record<string, string> = {}) {
  const data = new Map(Object.entries(initial));
  return {
    getItem: (key: string) => (data.has(key) ? (data.get(key) as string) : null),
    setItem: (key: string, value: string) => {
      data.set(key, value);
    },
    data,
  };
}

class AuthRetryableFetchError extends Error {
  status = 0;
  constructor() {
    super("Failed to fetch");
    this.name = "AuthRetryableFetchError";
  }
}

function apiError(status: number, message: string) {
  return Object.assign(new Error(message), { name: "AuthApiError", status });
}

test("sin internet o con falla de red, la sesión se conserva (app instalada abre directo)", () => {
  assert.equal(bootstrapFailureAction({ error: new AuthRetryableFetchError(), online: true, persistent: true }), "keep_local");
  assert.equal(bootstrapFailureAction({ error: apiError(401, "x"), online: false, persistent: true }), "keep_local");
  assert.equal(bootstrapFailureAction({ error: apiError(503, "upstream"), online: true, persistent: true }), "keep_local");
  assert.equal(bootstrapFailureAction({ error: apiError(504, "timeout"), online: true, persistent: true }), "keep_local");
  assert.equal(bootstrapFailureAction({ error: new TypeError("Failed to fetch"), online: true, persistent: true }), "keep_local");
  assert.equal(bootstrapFailureAction({ error: Object.assign(new Error("t"), { name: "TimeoutError" }), online: true, persistent: true }), "keep_local");
});

test("un rechazo real del servidor sí limpia la sesión (revocada, usuario borrado)", () => {
  assert.equal(bootstrapFailureAction({ error: apiError(401, "invalid JWT"), online: true, persistent: true }), "invalidate");
  assert.equal(bootstrapFailureAction({ error: apiError(403, "session_not_found"), online: true, persistent: true }), "invalidate");
  assert.equal(bootstrapFailureAction({ error: apiError(400, "Invalid Refresh Token: Refresh Token Not Found"), online: true, persistent: true }), "invalidate");
  assert.equal(
    bootstrapFailureAction({ error: Object.assign(new Error("Auth session missing!"), { name: "AuthSessionMissingError", status: 400 }), online: true, persistent: true }),
    "invalidate",
  );
});

test("interruptor apagado: vuelve al comportamiento anterior (siempre invalida)", () => {
  assert.equal(bootstrapFailureAction({ error: new AuthRetryableFetchError(), online: false, persistent: false }), "invalidate");
  assert.equal(signOutScope(false), "global");
  assert.equal(signOutScope(true), "local");
});

test("classifyAuthFailure con valores raros no truena", () => {
  assert.equal(classifyAuthFailure(null, true), "rejected");
  assert.equal(classifyAuthFailure("boom", true), "rejected");
  assert.equal(classifyAuthFailure(undefined, false), "network");
  assert.equal(classifyAuthFailure(apiError(429, "slow down"), true), "network");
});

test("interruptores: por defecto sesión persistente sí y huella no hasta que el servidor confirme", () => {
  assert.deepEqual(DEFAULT_LOGIN_FEATURES, { persistentInstalled: true, passkey: false });
  assert.deepEqual(parseLoginFeatures(null), DEFAULT_LOGIN_FEATURES);
  assert.deepEqual(parseLoginFeatures({ persistent_installed: false, passkey: true }), { persistentInstalled: false, passkey: true });
  assert.deepEqual(parseLoginFeatures({ persistent_installed: "no" }), DEFAULT_LOGIN_FEATURES);
});

test("los interruptores se guardan para abrir sin internet", async () => {
  const storage = memoryStorage();
  const okFetch = (async () => ({ ok: true, json: async () => ({ status: "ok", persistent_installed: false, passkey: true }) })) as unknown as typeof fetch;
  assert.deepEqual(await refreshLoginFeatures(okFetch, "/api/hms/auth/login/features", storage), { persistentInstalled: false, passkey: true });
  assert.ok(storage.data.has(LOGIN_FEATURES_KEY));
  const offline = (async () => {
    throw new TypeError("Failed to fetch");
  }) as unknown as typeof fetch;
  assert.deepEqual(await refreshLoginFeatures(offline, "/x", storage), { persistentInstalled: false, passkey: true });
  const broken = memoryStorage({ [LOGIN_FEATURES_KEY]: "{not json" });
  assert.deepEqual(readCachedLoginFeatures(broken), DEFAULT_LOGIN_FEATURES);
  assert.deepEqual(readCachedLoginFeatures(null), DEFAULT_LOGIN_FEATURES);
  writeCachedLoginFeatures({ getItem: () => null, setItem: () => { throw new Error("quota"); } }, DEFAULT_LOGIN_FEATURES);
});

test("detecta la app instalada (PWA, TWA, Microsoft Store, iPhone)", () => {
  const media = (modes: string[]) => (query: string) => ({ matches: modes.some((mode) => query.includes(mode)) });
  assert.equal(isInstalledDisplay({ matchMedia: media(["standalone"]) }), true);
  assert.equal(isInstalledDisplay({ matchMedia: media(["fullscreen"]) }), true);
  assert.equal(isInstalledDisplay({ matchMedia: media(["window-controls-overlay"]) }), true);
  assert.equal(isInstalledDisplay({ matchMedia: media([]), navigator: { standalone: true } }), true);
  assert.equal(isInstalledDisplay({ matchMedia: media(["browser"]) }), false);
  assert.equal(isInstalledDisplay(null), false);
  assert.equal(isInstalledDisplay({ matchMedia: () => { throw new Error("x"); } }), false);
});

test("lee la sesión guardada por Supabase sin red", () => {
  const key = supabaseStorageKey("https://abcdefgh.supabase.co");
  assert.equal(key, "sb-abcdefgh-auth-token");
  assert.equal(supabaseStorageKey(undefined), null);
  assert.equal(supabaseStorageKey("not a url"), null);
  const stored = { access_token: "a", refresh_token: "r", expires_at: 1, user: { id: "u1", email: "x@example.com" } };
  const storage = memoryStorage({ "sb-abcdefgh-auth-token": JSON.stringify(stored) });
  assert.equal(readStoredSession(storage, key)?.user.id, "u1");
  const legacy = memoryStorage({ k: JSON.stringify({ currentSession: stored }) });
  assert.equal(readStoredSession(legacy, "k")?.refresh_token, "r");
  assert.equal(readStoredSession(memoryStorage({ k: JSON.stringify({ access_token: "a", user: { id: "u" } }) }), "k"), null);
  assert.equal(readStoredSession(memoryStorage({ k: "{oops" }), "k"), null);
  assert.equal(readStoredSession(memoryStorage(), "k"), null);
  assert.equal(readStoredSession(null, "k"), null);
});

test("useAppAuth: falla de red conserva la sesión y cerrar sesión respeta el interruptor", () => {
  const source = readFileSync(new URL("../hooks/useAppAuth.ts", import.meta.url), "utf8");
  // Arranque y cambios de auth: primero se pregunta si fue la red.
  const keeps = source.match(/keepSessionAfterNetworkFailure\(userError\)/g) ?? [];
  assert.equal(keeps.length, 2);
  assert.match(source, /storedSessionForOffline\(\)/);
  assert.match(source, /addEventListener\("online", handleOnline\)/);
  assert.match(source, /removeEventListener\("online", handleOnline\)/);
  assert.match(source, /scope: signOutScope\(persistentSessionOn\(\)\)/);
  assert.match(source, /signOut\(\{ scope: "local" \}\)\.catch/);
  // Nada de cierre por inactividad.
  assert.doesNotMatch(source, /idleTimeout|inactivityTimeout/i);
});
