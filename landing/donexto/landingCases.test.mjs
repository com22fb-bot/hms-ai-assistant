// Regresión del rediseño de la landing (www.donexto.com) enfocado en casos.
// Ejecutar: node --test landing/donexto/landingCases.test.mjs
import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const here = (name) => new URL(name, import.meta.url);
const read = (name) => readFileSync(here(name), "utf8");

const html = read("./index.html");
const js = read("./app.js");
const LANGS = ["es", "en", "fr", "it", "pt"];

function loadStrings() {
  const start = js.indexOf("const strings = {");
  const end = js.indexOf("\n};", start) + 3;
  assert.ok(start >= 0 && end > start, "no se encontró el diccionario de textos");
  const ctx = {};
  vm.runInNewContext(js.slice(start, end).replace("const strings =", "strings ="), ctx);
  return ctx.strings;
}

// Texto visible: sin etiquetas, scripts ni estilos.
function visibleText(source) {
  return source
    .replace(/<script[\s\S]*?<\/script>/gi, " ")
    .replace(/<style[\s\S]*?<\/style>/gi, " ")
    .replace(/<!--[\s\S]*?-->/g, " ")
    .replace(/<[^>]+>/g, " ");
}

const LEVEL_CODES = /\b[RN][123]\b/g;
const CLASSIFICATION_JARGON =
  /clasificaci[oó]n|clasificad|clasifica\b|classification|classified|classement|class[ée]e?\b|classificazione|classificat|classifica[cç][aã]o|classificad/gi;

test("la landing no muestra códigos internos R1/R2/R3 (ni N1/N2/N3) en HTML ni textos", () => {
  const strings = loadStrings();
  const hitsHtml = visibleText(html).match(LEVEL_CODES) ?? [];
  assert.deepEqual(hitsHtml, [], "códigos internos en index.html");
  for (const lang of LANGS) {
    const hits = Object.values(strings[lang]).join("\n").match(LEVEL_CODES) ?? [];
    assert.deepEqual(hits, [], `códigos internos en textos ${lang}`);
  }
  const shots = js.slice(js.indexOf("const storyShots"));
  assert.deepEqual(shots.match(LEVEL_CODES) ?? [], [], "códigos internos en la historia de 40 s");
});

test("la landing no usa jerga de clasificaciones en ningún idioma", () => {
  const strings = loadStrings();
  assert.deepEqual(visibleText(html).match(CLASSIFICATION_JARGON) ?? [], [], "jerga en index.html");
  for (const lang of LANGS) {
    const hits = Object.values(strings[lang]).join("\n").match(CLASSIFICATION_JARGON) ?? [];
    assert.deepEqual(hits, [], `jerga en textos ${lang}`);
  }
});

test("se quitaron las secciones internas (esferas, tres ritmos, prototipos de consola)", () => {
  for (const id of ["alcance", "criterio", "consola", "market"]) {
    assert.doesNotMatch(html, new RegExp(`id="${id}"`), `sigue la sección #${id}`);
  }
  assert.doesNotMatch(html, /href="#(criterio|consola)"/);
});

test("los enlaces clave siguen intactos", () => {
  assert.match(html, /href="\/instalar-android"/);
  assert.match(html, /href="\/descargas\/donexto-android\.apk"/);
  assert.ok((html.match(/href="https:\/\/app\.donexto\.com"/g) ?? []).length >= 3);
  assert.match(html, /href="https:\/\/app\.donexto\.com\/\?instalar=1"/);
  assert.match(html, /data-testid="landing-install-link"/);
  assert.match(html, /data-testid="landing-android-install-link"/);
  for (const page of ["./privacidad.html", "./terminos.html", "./cookies.html"]) {
    assert.ok(html.includes(`href="${page}"`), `falta enlace a ${page}`);
    assert.ok(existsSync(here(page)), `falta archivo ${page}`);
  }
  assert.ok(existsSync(here("./instalar-android.html")));
  assert.ok(existsSync(here("./descargas/donexto-android.apk")));
  // En Android/Huawei el botón «Instalar la app» sigue llevando a la página del APK.
  assert.match(js, /instalar-android\.html/);
});

test("la nueva landing explica casos, avisos, pasos y dispositivos", () => {
  for (const id of ["ayuda", "avisos", "how", "dispositivos", "precio", "video", "waitlist"]) {
    assert.match(html, new RegExp(`id="${id}"`), `falta la sección #${id}`);
  }
  assert.match(html, /id="waitForm"/);
  assert.match(html, /id="storyPlayer"/);
  assert.match(html, /id="langSelect"/);
});

test("todos los textos data-i18n existen en los 5 idiomas", () => {
  const strings = loadStrings();
  const keys = [...html.matchAll(/data-i18n(?:-placeholder)?="([^"]+)"/g)].map((m) => m[1]);
  assert.ok(keys.length > 40);
  for (const lang of LANGS) {
    const missing = keys.filter((k) => strings[lang][k] == null);
    assert.deepEqual(missing, [], `faltan textos en ${lang}`);
  }
  const esKeys = Object.keys(strings.es).sort();
  for (const lang of LANGS) assert.deepEqual(Object.keys(strings[lang]).sort(), esKeys, `claves distintas en ${lang}`);
});

test("la paleta oscura oficial de la landing no cambia", () => {
  const css = read("./styles.css");
  const root = css.slice(css.indexOf(":root"), css.indexOf("}") + 1);
  for (const token of [
    "--ink: #eef7f8;",
    "--muted: #8aa4b0;",
    "--cyan: #24c8ca;",
    "--magenta: #d63d8e;",
    "--bg: #070b12;",
    "color-scheme: dark;",
  ]) {
    assert.ok(root.includes(token), `cambió el token ${token}`);
  }
  assert.match(html, /<meta name="theme-color" content="#070b12" \/>/);
});
