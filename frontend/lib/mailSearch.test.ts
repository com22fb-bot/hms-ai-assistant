import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  MAIL_SEARCH_MAX_LENGTH,
  createLatestRequestGuard,
  highlightSegments,
  isAbortError,
  normalizeSearchQuery,
  searchTerms,
} from "./mailSearch.ts";

test("normaliza espacios y limita la longitud", () => {
  assert.equal(normalizeSearchQuery("  factura   banco \n"), "factura banco");
  assert.equal(normalizeSearchQuery("   "), "");
  assert.equal(normalizeSearchQuery("a".repeat(500)).length, MAIL_SEARCH_MAX_LENGTH);
});

test("palabras: acentos, mayúsculas, signos pegados y comillas", () => {
  assert.deepEqual(searchTerms("Facturación"), ["facturacion"]);
  assert.deepEqual(searchTerms("JOSÉ"), ["jose"]);
  assert.deepEqual(searchTerms('"pedido"'), ["pedido"]);
  assert.deepEqual(searchTerms("factura, diciembre"), ["factura", "diciembre"]);
  assert.deepEqual(searchTerms("banco   factura banco"), ["banco", "factura"]);
  assert.deepEqual(searchTerms("¿Reunión?"), ["reunion"]);
});

test("comodines y caracteres especiales se conservan literales", () => {
  assert.deepEqual(searchTerms("%"), ["%"]);
  assert.deepEqual(searchTerms("_"), ["_"]);
  assert.deepEqual(searchTerms("50%"), ["50%"]);
  assert.deepEqual(searchTerms("a_b"), ["a_b"]);
  assert.deepEqual(searchTerms("..."), ["..."]);
  assert.deepEqual(searchTerms("hector@example.test"), ["hector@example.test"]);
});

test("máximo 10 palabras, igual que el servidor", () => {
  const q = Array.from({ length: 15 }, (_, i) => "p" + i).join(" ");
  assert.equal(searchTerms(q).length, 10);
});

test("resaltado sin distinguir acentos ni mayúsculas, conservando el texto original", () => {
  assert.deepEqual(highlightSegments("Facturación de José", "facturacion jose"), [
    { text: "Facturación", hit: true },
    { text: " de ", hit: false },
    { text: "José", hit: true },
  ]);
  assert.deepEqual(highlightSegments("Reunión", "reunion"), [{ text: "Reunión", hit: true }]);
  assert.deepEqual(highlightSegments("REUNIÓN", "reuni"), [{ text: "REUNI", hit: true }, { text: "ÓN", hit: false }]);
});

test("resaltado: búsquedas parciales, varias coincidencias y sin coincidencia", () => {
  assert.deepEqual(highlightSegments("banana", "an"), [
    { text: "b", hit: false },
    // Coincidencias contiguas se unen en un solo segmento.
    { text: "anan", hit: true },
    { text: "a", hit: false },
  ]);
  assert.deepEqual(highlightSegments("Pedido enviado", "factura"), [{ text: "Pedido enviado", hit: false }]);
  assert.deepEqual(highlightSegments("Pedido enviado", ""), [{ text: "Pedido enviado", hit: false }]);
  assert.deepEqual(highlightSegments("", "pedido"), []);
});

test("resaltado con caracteres especiales no usa expresiones regulares", () => {
  assert.deepEqual(highlightSegments("Descuento 50% hoy", "50%"), [
    { text: "Descuento ", hit: false },
    { text: "50%", hit: true },
    { text: " hoy", hit: false },
  ]);
  assert.deepEqual(highlightSegments("clave a_b", "a_b"), [
    { text: "clave ", hit: false },
    { text: "a_b", hit: true },
  ]);
  assert.deepEqual(highlightSegments("clave axb", "a_b"), [{ text: "clave axb", hit: false }]);
});

test("resaltado reconstruye siempre el texto completo", () => {
  for (const [text, q] of [["Ñandú ñandú", "nandu"], ["Correo de María José Pérez", "maria perez"], ["abc", "z"]]) {
    assert.equal(highlightSegments(text, q).map((s) => s.text).join(""), text);
  }
});

test("carreras: solo la petición más reciente puede actualizar la pantalla", () => {
  const guard = createLatestRequestGuard();
  const slow = guard.begin(); // búsqueda "fa" lenta
  const fast = guard.begin(); // búsqueda "factura" rápida
  assert.equal(guard.isLatest(fast), true);
  assert.equal(guard.isLatest(slow), false); // la lenta llega tarde y se descarta
  guard.cancelAll(); // se cierra la bandeja
  assert.equal(guard.isLatest(fast), false);
});

test("detecta peticiones canceladas", () => {
  const abort = new Error("abortado");
  abort.name = "AbortError";
  assert.equal(isAbortError(abort), true);
  assert.equal(isAbortError(new Error("otro")), false);
  assert.equal(isAbortError(null), false);
});

test("la bandeja cancela peticiones viejas, limpia en móvil y no cambia colores", () => {
  const inbox = readFileSync(new URL("../components/MailInbox.tsx", import.meta.url), "utf8");
  assert.match(inbox, /signal: controller\.signal/);
  assert.match(inbox, /listAbort\.current\?\.abort\(\)/);
  assert.match(inbox, /listGuard\.current\.isLatest\(requestId\)/);
  assert.match(inbox, /maxLength=\{MAIL_SEARCH_MAX_LENGTH\}/);
  assert.match(inbox, /renderHighlighted\(/);
  const css = readFileSync(new URL("../components/mail-inbox.css", import.meta.url), "utf8");
  assert.doesNotMatch(css, /button\.clear \{ display: none; \}/);
  const hit = css.slice(css.indexOf("mark.hms-mail-hit"));
  assert.match(hit, /background: transparent/);
  assert.match(hit, /color: inherit/);
});
