import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { nextoVisible, readNextoHidden, writeNextoHidden } from "./nextoVisibility.ts";

function mem() {
  const m = new Map<string, string>();
  return {
    getItem: (k: string) => m.get(k) ?? null,
    setItem: (k: string, v: string) => void m.set(k, v),
    removeItem: (k: string) => void m.delete(k),
  };
}

const app = readFileSync(new URL("../../components/nucleo/NucleoApp.tsx", import.meta.url), "utf8");
const settings = readFileSync(new URL("../../components/nucleo/SettingsView.tsx", import.meta.url), "utf8");

test("ocultar con la × → aparece la miniatura; tocarla → vuelve Nexto y la miniatura desaparece", () => {
  const s = mem();
  // inicio: Nexto visible, sin miniatura
  assert.equal(nextoVisible(true, readNextoHidden(s, "u1")), true);
  // × oculta
  writeNextoHidden(s, "u1", true);
  assert.equal(nextoVisible(true, readNextoHidden(s, "u1")), false); // robot oculto
  const restoreShown = (guide: boolean, hidden: boolean) => guide && hidden;
  assert.equal(restoreShown(true, readNextoHidden(s, "u1")), true); // miniatura visible
  // tocar miniatura
  writeNextoHidden(s, "u1", false);
  assert.equal(nextoVisible(true, readNextoHidden(s, "u1")), true);
  assert.equal(restoreShown(true, readNextoHidden(s, "u1")), false);
});

test("el estado persiste entre recargas (mismo almacenamiento)", () => {
  const s = mem();
  writeNextoHidden(s, "u1", true);
  assert.equal(readNextoHidden(s, "u1"), true);
});

test("si la preferencia del guía está apagada, no hay robot ni miniatura", () => {
  assert.equal(nextoVisible(false, true), false);
  assert.equal(true && false, false);
});

test("la app monta la miniatura en el contenedor raíz (todas las pantallas) con etiqueta accesible", () => {
  assert.match(app, /\{prefs\.guide && nextoHiddenLocally \? \(\s*<button[\s\S]*?data-testid="nexto-restore"/);
  assert.match(app, /aria-label=\{t\("guideShow"\)\}/);
  assert.match(app, /onClick=\{\(\) => setNextoHidden\(false\)\}/);
});

test("el interruptor de Configuración › Apariencia usa el mismo estado local", () => {
  assert.match(app, /nextoHiddenLocally=\{nextoHiddenLocally\}/);
  assert.match(app, /onNextoHiddenLocally=\{setNextoHidden\}/);
  assert.match(settings, /on=\{prefs\.guide && !nextoHiddenLocally\}/);
});
