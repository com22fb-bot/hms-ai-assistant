import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  assertionToJSON,
  base64urlToBytes,
  bytesToBase64url,
  interpretPasskeyLogin,
  markPromptDone,
  passkeyErrorKey,
  passkeySupported,
  passkeyText,
  promptDoneKey,
  readPromptDone,
  registrationToJSON,
  shouldOfferPasskeyEnrollment,
  shouldShowPasskeyLogin,
  toCreationOptions,
  toRequestOptions,
} from "./passkey.ts";

const bytes = (values: number[]) => new Uint8Array(values).buffer;

test("base64url ida y vuelta (igual que py_webauthn, sin relleno)", () => {
  const raw = new Uint8Array([0, 1, 250, 251, 252, 253, 254, 255, 62, 63]);
  const encoded = bytesToBase64url(raw);
  assert.doesNotMatch(encoded, /[+/=]/);
  assert.deepEqual([...base64urlToBytes(encoded)], [...raw]);
  assert.equal(bytesToBase64url(new TextEncoder().encode("Donexto")), "RG9uZXh0bw");
});

test("opciones de entrada: reto en bytes y sin lista de llaves (passkey descubrible)", () => {
  const options = toRequestOptions({ challenge: "AQID", rpId: "app.donexto.com", allowCredentials: [], userVerification: "required", timeout: 120000 });
  assert.deepEqual([...new Uint8Array(options.challenge as ArrayBuffer)], [1, 2, 3]);
  assert.equal("allowCredentials" in options, false);
  assert.equal(options.rpId, "app.donexto.com");
  const withList = toRequestOptions({ challenge: "AQID", allowCredentials: [{ id: "BAU", type: "public-key", transports: ["internal"] }] });
  assert.equal(withList.allowCredentials?.length, 1);
});

test("opciones de registro: reto, id de usuario y llaves excluidas en bytes", () => {
  const options = toCreationOptions({
    challenge: "AQID",
    rp: { id: "app.donexto.com", name: "Donexto" },
    user: { id: "BAUG", name: "x@example.com", displayName: "x@example.com" },
    pubKeyCredParams: [{ type: "public-key", alg: -7 }],
    excludeCredentials: [{ id: "BwgJ", type: "public-key" }],
    authenticatorSelection: { residentKey: "required", userVerification: "required" },
  });
  assert.deepEqual([...new Uint8Array(options.user.id as ArrayBuffer)], [4, 5, 6]);
  assert.deepEqual([...new Uint8Array(options.excludeCredentials?.[0].id as ArrayBuffer)], [7, 8, 9]);
  assert.equal(options.rp.id, "app.donexto.com");
  assert.equal(options.authenticatorSelection?.userVerification, "required");
});

test("respuestas del navegador se convierten al JSON que valida el servidor", () => {
  const assertion = assertionToJSON({
    id: "AQ",
    rawId: bytes([1]),
    type: "public-key",
    response: { clientDataJSON: bytes([2]), authenticatorData: bytes([3]), signature: bytes([4]), userHandle: bytes([5]) },
  });
  assert.deepEqual(assertion.response, { clientDataJSON: "Ag", authenticatorData: "Aw", signature: "BA", userHandle: "BQ" });
  const noHandle = assertionToJSON({ id: "AQ", rawId: bytes([1]), type: "public-key", response: { clientDataJSON: bytes([2]), userHandle: null } });
  assert.equal((noHandle.response as { userHandle: unknown }).userHandle, null);
  const registration = registrationToJSON({
    id: "AQ",
    rawId: bytes([1]),
    type: "public-key",
    response: { clientDataJSON: bytes([2]), attestationObject: bytes([6]), getTransports: () => ["internal", "hybrid"] },
  });
  assert.deepEqual(registration.response, { clientDataJSON: "Ag", attestationObject: "Bg", transports: ["internal", "hybrid"] });
});

test("el aviso «Activar huella o cara» sale una sola vez, solo en el navegador", () => {
  const base = { featureOn: true, supported: true, installed: false, hasPasskey: false, dismissed: false };
  assert.equal(shouldOfferPasskeyEnrollment(base), true);
  assert.equal(shouldOfferPasskeyEnrollment({ ...base, installed: true }), false);
  assert.equal(shouldOfferPasskeyEnrollment({ ...base, hasPasskey: true }), false);
  assert.equal(shouldOfferPasskeyEnrollment({ ...base, dismissed: true }), false);
  assert.equal(shouldOfferPasskeyEnrollment({ ...base, supported: false }), false);
  assert.equal(shouldOfferPasskeyEnrollment({ ...base, featureOn: false }), false);
});

test("«Ahora no» se recuerda por usuario en este equipo", () => {
  const data = new Map<string, string>();
  const storage = { getItem: (k: string) => data.get(k) ?? null, setItem: (k: string, v: string) => void data.set(k, v) };
  assert.equal(readPromptDone(storage, "u1"), false);
  markPromptDone(storage, "u1");
  assert.equal(readPromptDone(storage, "u1"), true);
  assert.equal(readPromptDone(storage, "u2"), false);
  assert.equal(promptDoneKey("u1"), "donexto_passkey_prompt_done:u1");
  // Sin almacenamiento no se puede recordar: no insistir.
  assert.equal(readPromptDone({ getItem: () => { throw new Error("blocked"); } }, "u1"), true);
});

test("botón de huella solo con soporte del navegador e interruptor encendido", () => {
  const credentials = { create: () => null, get: () => null };
  assert.equal(passkeySupported({ PublicKeyCredential: function PublicKeyCredential() {}, isSecureContext: true, navigator: { credentials } }), true);
  assert.equal(passkeySupported({ isSecureContext: true, navigator: { credentials } }), false);
  assert.equal(passkeySupported({ PublicKeyCredential: {}, isSecureContext: false, navigator: { credentials } }), false);
  assert.equal(passkeySupported({ PublicKeyCredential: {}, navigator: {} }), false);
  assert.equal(passkeySupported(null), false);
  assert.equal(shouldShowPasskeyLogin({ featureOn: true, supported: true }), true);
  assert.equal(shouldShowPasskeyLogin({ featureOn: false, supported: true }), false);
});

test("respuesta de entrada y errores", () => {
  assert.deepEqual(interpretPasskeyLogin(true, { access_token: "a", refresh_token: "r" }), { ok: true, accessToken: "a", refreshToken: "r" });
  assert.deepEqual(interpretPasskeyLogin(false, { detail: { code: "unknown_passkey" } }), { ok: false, key: "unknownPasskey" });
  assert.deepEqual(interpretPasskeyLogin(false, { detail: { code: "login_passkey_unavailable" } }), { ok: false, key: "unavailable" });
  assert.deepEqual(interpretPasskeyLogin(true, {}), { ok: false, key: "failed" });
  assert.equal(passkeyErrorKey(Object.assign(new Error("x"), { name: "NotAllowedError" })), "cancelled");
  assert.equal(passkeyErrorKey(Object.assign(new Error("x"), { name: "AbortError" })), "cancelled");
  assert.equal(passkeyErrorKey(new Error("x")), "failed");
});

test("textos en español e inglés; otros idiomas caen a español", () => {
  assert.equal(passkeyText("es", "enrollCta"), "Activar huella o cara");
  assert.equal(passkeyText("es", "enrollLater"), "Ahora no");
  assert.equal(passkeyText("en", "loginCta"), "Sign in with fingerprint or face");
  assert.equal(passkeyText("fr", "loginCta"), "Entrar con huella o cara");
  assert.equal(passkeyText(null, "loginCta"), "Entrar con huella o cara");
});

test("la pantalla de entrada y el tablero montan la huella sin tocar el código por correo", () => {
  const login = readFileSync(new URL("../components/auth/LoginScreen.tsx", import.meta.url), "utf8");
  assert.match(login, /<PasskeyLoginButton/);
  assert.match(login, /<EmailCodeLoginForm/);
  const page = readFileSync(new URL("../app/page.tsx", import.meta.url), "utf8");
  assert.match(page, /<PasskeyEnrollPrompt userId=\{session\.id\} \/>/);
  const prompt = readFileSync(new URL("../components/auth/PasskeyEnrollPrompt.tsx", import.meta.url), "utf8");
  assert.match(prompt, /isInstalledDisplay\(window\)/);
  assert.match(prompt, /markPromptDone/);
});
