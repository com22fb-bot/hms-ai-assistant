// Criterio 7: el semáforo se monta al entrar a /admin, fuera de cualquier pestaña, y su CSS es responsive.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const page = readFileSync(new URL("../app/admin/page.tsx", import.meta.url), "utf8");
const css = readFileSync(new URL("../app/admin/admin.css", import.meta.url), "utf8");

test("HealthBar se monta solo en la pestaña Sistema, no arriba de todas (16-dic-2026, Héctor)", () => {
  assert.equal(page.split("<HealthBar />").length - 1, 1);
  assert.ok(page.includes('{!forbidden && tab === "system" && <HealthBar />}'));
  assert.ok(page.indexOf("<HealthBar") > page.indexOf('<main className="dx-admin__main">'));
  // Nada fijo entre la cabecera y las pestañas.
  const head = page.indexOf('<header className="dx-admin__header">');
  const nav = page.indexOf('<nav className="dx-admin__nav"');
  assert.doesNotMatch(page.slice(head, nav), /<(PaymentsAgenda|HealthBar)/);
});
test("CSS sin anchos fijos: envuelve en móvil y tablet", () => {
  assert.match(css, /\.dx-health__bar \{[^}]*flex-wrap: wrap/);
  assert.match(css, /@media \(max-width: 640px\)/);
  assert.match(css, /\.dx-health__note \{[^}]*min-width: 0/);
});
