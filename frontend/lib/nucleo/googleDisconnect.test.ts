import assert from "node:assert/strict";
import test from "node:test";

import { disconnectGoogleMailbox, isGoogleOAuthMailbox } from "./googleDisconnect.ts";

function fake(status: number, body: unknown, calls: { url: string; method?: string }[]) {
  return async (url: string, init?: { method?: string }) => {
    calls.push({ url, method: init?.method });
    return { ok: status >= 200 && status < 300, status, json: async () => body };
  };
}

test("botón solo con buzón Google OAuth conectado", () => {
  assert.equal(isGoogleOAuthMailbox(true, "google"), true);
  assert.equal(isGoogleOAuthMailbox(true, null), true);
  assert.equal(isGoogleOAuthMailbox(true, "GOOGLE"), true);
  for (const p of ["yahoo", "imap", "icloud", "gmail_imap", "microsoft"]) {
    assert.equal(isGoogleOAuthMailbox(true, p), false, p);
  }
  assert.equal(isGoogleOAuthMailbox(false, "google"), false);
});

test("desconectar OK: POST al endpoint y connected=false", async () => {
  const calls: { url: string; method?: string }[] = [];
  const r = await disconnectGoogleMailbox(fake(200, { connected: false }, calls), "/api/hms");
  assert.deepEqual(r, { ok: true });
  assert.deepEqual(calls, [{ url: "/api/hms/auth/google/disconnect", method: "POST" }]);
});

test("base con barra final no duplica", async () => {
  const calls: { url: string; method?: string }[] = [];
  await disconnectGoogleMailbox(fake(200, { connected: false }, calls), "/api/hms/");
  assert.equal(calls[0].url, "/api/hms/auth/google/disconnect");
});

test("423 bloqueado u otro error HTTP es fallo", async () => {
  for (const s of [401, 403, 423, 500]) {
    const r = await disconnectGoogleMailbox(fake(s, { detail: {} }, []), "/api/hms");
    assert.deepEqual(r, { ok: false, status: s, reason: "http" });
  }
});

test("200 pero el buzón activo es otro proveedor: no es éxito", async () => {
  const r = await disconnectGoogleMailbox(fake(200, { connected: true, provider: "yahoo" }, []), "/api/hms");
  assert.deepEqual(r, { ok: false, status: 200, reason: "not_google" });
});

test("error de red es fallo", async () => {
  const r = await disconnectGoogleMailbox(async () => {
    throw new Error("offline");
  }, "/api/hms");
  assert.deepEqual(r, { ok: false, status: 0, reason: "network" });
});
