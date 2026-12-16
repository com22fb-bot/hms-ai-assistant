// Guardia de temas (15-dic-2026): Héctor pidió que los colores y el tema por defecto
// NUNCA cambien. Si esta prueba falla porque cambiaste un tema a propósito, necesitas
// la confirmación explícita de Héctor antes de actualizar la huella.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import test from "node:test";

import { DEFAULT_PREFS, NUCLEO_THEMES, mergePrefs } from "./prefs.ts";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
const sha = (text: string) => createHash("sha256").update(text).digest("hex");

test("los tokens de todos los temas son exactamente los de antes del tablero A+C", () => {
  const css = read("../../components/nucleo/nucleo.css") + "\n" + read("../../components/nucleo/shell.css") + "\n";
  const blocks = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)]
    .map((match) => [match[1].trim(), match[2]] as const)
    .filter(([selector]) => selector.includes("data-theme") || selector === ".nx" || selector === ":root");
  assert.equal(blocks.length, 173);
  assert.equal(sha(blocks.map(([s, b]) => s + "{" + b + "}").join("\n")), "aa0bc0f37f3ca56373c2f045fcd9ebb8d3426532d7f3bd6df33a00eff285661d");
});

test("la lista de temas y el tema por defecto no cambian", () => {
  assert.deepEqual([...NUCLEO_THEMES], ["nucleo", "nucleo-claro", "command", "day"]);
  assert.equal(DEFAULT_PREFS.theme, "nucleo");
  // Sesión nueva: sin preferencias guardadas.
  assert.equal(mergePrefs(null).theme, "nucleo");
  assert.equal(mergePrefs({}).theme, "nucleo");
  // Sesión existente: respeta el tema que el usuario eligió.
  for (const theme of NUCLEO_THEMES) assert.equal(mergePrefs({ theme }).theme, theme);
  // Preferencias viejas sin tema: cae al mismo por defecto.
  assert.equal(mergePrefs({ language: "es" }).theme, "nucleo");
});

test("el tablero A+C no define colores propios: solo usa variables del tema", () => {
  const css = read("../../components/nucleo/dashboard-ac.css");
  const colors = css.match(/#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(|:\s*(white|black)\b/g) ?? [];
  assert.deepEqual(colors, []);
  for (const file of ["../../components/nucleo/DashboardAC.tsx"]) {
    assert.doesNotMatch(read(file), /style=\{\{|#[0-9a-fA-F]{6}\b/);
  }
});
