import assert from "node:assert/strict";
import test from "node:test";

import { reauthPrompt } from "./reauth.ts";

test("sin needs_reauth no hay aviso", () => {
  assert.equal(reauthPrompt(null), null);
  assert.equal(reauthPrompt({ connected: true, needs_reauth: true }), null);
  assert.equal(reauthPrompt({ connected: false }), null);
});

test("needs_reauth muestra proveedor y correo", () => {
  const p = reauthPrompt({ connected: false, needs_reauth: true, provider: "microsoft", email: "a@example.test" });
  assert.equal(p?.title, "Vuelve a conectar Outlook");
  assert.match(p?.detail || "", /a@example\.test/);
  assert.equal(reauthPrompt({ needs_reauth: true })?.title, "Vuelve a conectar Gmail");
});

test("Configuración › Correo no muestra «Conectar buzón» si el buzón ya está conectado", async () => {
  const { readFileSync } = await import("node:fs");
  const settings = readFileSync(new URL("../components/nucleo/SettingsView.tsx", import.meta.url), "utf8");
  assert.match(settings, /\{!props\.connected \? \(\s*<button[^>]*data-help-key="connect-mail"/);
  // «Importar correo» sigue disponible.
  assert.match(settings, /data-help-key="importMail" onClick=\{props\.onImport\}/);
});

test("el aviso «Vuelve a conectar» solo aparece con needs_reauth y sin conexión", () => {
  assert.equal(reauthPrompt({ connected: true, needs_reauth: false }), null);
  assert.ok(reauthPrompt({ connected: false, needs_reauth: true, provider: "yahoo" }));
});
