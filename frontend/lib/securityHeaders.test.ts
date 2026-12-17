// S9 (Paquete 2): la CSP mínima ya se aplica en app, admin y landing; la completa sigue en Report-Only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { APP_CSP, APP_CSP_ENFORCED, SECURITY_HEADERS } from "./securityHeaders.ts";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
const header = (key: string) => SECURITY_HEADERS.find((item) => item.key === key)?.value;

test("la app aplica la CSP mínima y conserva la completa en Report-Only", () => {
  assert.equal(header("Content-Security-Policy"), APP_CSP_ENFORCED);
  assert.equal(header("Content-Security-Policy-Report-Only"), APP_CSP);
  for (const rule of ["object-src 'none'", "base-uri 'self'", "frame-ancestors 'self'"]) {
    assert.ok(APP_CSP_ENFORCED.includes(rule), rule);
  }
});

test("la CSP aplicada no limita scripts, estilos, imágenes ni conexiones (no puede romper la app)", () => {
  for (const risky of ["default-src", "script-src", "style-src", "img-src", "connect-src", "font-src", "frame-src"]) {
    assert.ok(!APP_CSP_ENFORCED.includes(risky), risky);
  }
});

test("los _headers de la app y de la landing traen la misma CSP mínima", () => {
  const line = "Content-Security-Policy: object-src 'none'; base-uri 'self'; frame-ancestors 'self'";
  assert.ok(read("../public/_headers").includes(line));
  assert.ok(read("../../landing/donexto/_headers").includes(line));
  // La landing conserva su política completa en Report-Only.
  assert.ok(read("../../landing/donexto/_headers").includes("Content-Security-Policy-Report-Only:"));
});
