import assert from "node:assert/strict";
import test from "node:test";

import { nextoHiddenKey, nextoVisible, readNextoHidden, writeNextoHidden } from "./nextoVisibility.ts";

function mem() {
  const m = new Map<string, string>();
  return {
    getItem: (k: string) => m.get(k) ?? null,
    setItem: (k: string, v: string) => void m.set(k, v),
    removeItem: (k: string) => void m.delete(k),
    m,
  };
}

test("por defecto el robot no está oculto", () => {
  assert.equal(readNextoHidden(mem(), "u1"), false);
});

test("ocultar y volver a mostrar en este dispositivo", () => {
  const s = mem();
  writeNextoHidden(s, "u1", true);
  assert.equal(readNextoHidden(s, "u1"), true);
  writeNextoHidden(s, "u1", false);
  assert.equal(readNextoHidden(s, "u1"), false);
});

test("se guarda por usuario", () => {
  const s = mem();
  writeNextoHidden(s, "u1", true);
  assert.equal(readNextoHidden(s, "u2"), false);
  assert.notEqual(nextoHiddenKey("u1"), nextoHiddenKey("u2"));
});

test("almacenamiento bloqueado no rompe", () => {
  const bad = {
    getItem: () => { throw new Error("blocked"); },
    setItem: () => { throw new Error("blocked"); },
    removeItem: () => { throw new Error("blocked"); },
  };
  assert.equal(readNextoHidden(bad, "u1"), false);
  assert.doesNotThrow(() => writeNextoHidden(bad, "u1", true));
});

test("visible = preferencia del guía activa y no oculto localmente", () => {
  assert.equal(nextoVisible(true, false), true);
  assert.equal(nextoVisible(true, true), false);
  assert.equal(nextoVisible(false, false), false);
});
