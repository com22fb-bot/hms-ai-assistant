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

const LEVEL_CODES = /\b[RN][1-4]\b/g;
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
  for (const id of ["ayuda", "avisos", "how", "dispositivos", "vistas", "proveedores", "seguridad", "precio", "waitlist"]) {
    assert.match(html, new RegExp(`id="${id}"`), `falta la sección #${id}`);
  }
  assert.match(html, /id="waitForm"/);
  assert.doesNotMatch(html, /id="storyPlayer"|id="video"|video-section/, "el video viejo de 40 s debe estar fuera de la landing");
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

const INTERNAL_JARGON =
  /IA ·|criterio N|\b0[.,]9[0-9]\b|\b0[.,]22\b|>\s?60\s?%|modelo propone|model proposes|hip[oó]tesis de producto|product hypothes|prototipos?\b|prototypes?\b|prototipi|no verificada|not verified|non v[ée]rifi|non verificata|não verificad|Mail\.Read|gmail\.readonly|mail-r|puede equivocarse|can be wrong|voz en off|voiceover|voix off|copione|puntaje|confidence score/gi;

test("la landing no muestra puntajes, porcentajes internos ni jerga técnica auditada", () => {
  const strings = loadStrings();
  const hits = visibleText(html).match(INTERNAL_JARGON) ?? [];
  assert.deepEqual(hits, [], "jerga interna en index.html");
  for (const lang of LANGS) {
    const h = Object.values(strings[lang]).join("\n").match(INTERNAL_JARGON) ?? [];
    assert.deepEqual(h, [], `jerga interna en textos ${lang}`);
  }
  const shots = js.slice(js.indexOf("const storyShots"));
  assert.deepEqual(shots.match(INTERNAL_JARGON) ?? [], [], "jerga interna en la historia de 40 s");
});

test("la landing presenta la categorización estandarizada y las categorías personalizadas", () => {
  const strings = loadStrings();
  assert.match(html, /id="categorias"/);
  assert.match(html, /href="#categorias"/);
  for (const lang of LANGS) {
    assert.ok(strings[lang].cats_1_t && strings[lang].cats_2_t && strings[lang].cats_2_p, `faltan textos de categorías en ${lang}`);
  }
  assert.match(strings.es.cats_lede, /categorías estandarizadas/);
  assert.match(strings.es.cats_lede, /categorías personalizadas/);
  assert.match(strings.es.cats_lede, /Próximamente/, "las categorías personalizadas se anuncian como próximas");
});

test("las páginas legales están actualizadas al 27 de diciembre de 2026 y sin botón de desconectar buzón", () => {
  const pages = [
    "./privacidad.html", "./terminos.html", "./cookies.html",
    "./legal/privacidad.en.html", "./legal/privacidad.fr.html", "./legal/privacidad.it.html", "./legal/privacidad.pt.html",
    "./legal/terminos.en.html", "./legal/terminos.fr.html", "./legal/terminos.it.html", "./legal/terminos.pt.html",
    "./legal/cookies.en.html", "./legal/cookies.fr.html", "./legal/cookies.it.html", "./legal/cookies.pt.html",
  ];
  for (const page of pages) {
    const text = read(page);
    assert.match(text, /27 (de diciembre|décembre|dicembre|de dezembro)( de)? 2026|December 27, 2026/, "fecha nueva en " + page);
    assert.doesNotMatch(text, /9 (de octubre|October|octobre|ottobre|de outubro)( de)? 2026/, "fecha vieja en " + page);
    assert.doesNotMatch(text, /\b13 (áreas|areas|domaines|aree)\b/, "13 áreas en " + page);
    assert.doesNotMatch(text, /anexo\.|annex will be published|annexe sera publiée|verrà pubblicato un allegato|será publicado um anexo/, "UE como futura en " + page);
  }
  const disconnect = /desconect\w* el buzón en Donexto|disconnect\w* the mailbox in Donexto|déconnect\w* la boîte dans Donexto|scolleg\w* la casella in Donexto|desconect\w* a caixa na Donexto/i;
  for (const page of pages) {
    assert.doesNotMatch(read(page), disconnect, "menciona desconectar el buzón en " + page);
  }
  for (const page of ["./privacidad.html", "./legal/privacidad.en.html", "./legal/privacidad.fr.html", "./legal/privacidad.it.html", "./legal/privacidad.pt.html"]) {
    const text = read(page);
    assert.match(text, /id="eu"/, "falta anexo UE en " + page);
    assert.match(text, /Cloudflare R2/);
    assert.match(text, /30 (días|days|jours|giorni|dias)/);
    assert.match(text, /90 (días|days|jours|giorni|dias)/);
  }
  for (const page of ["./terminos.html", "./legal/terminos.en.html", "./legal/terminos.fr.html", "./legal/terminos.it.html", "./legal/terminos.pt.html"]) {
    assert.match(read(page), /16 (áreas|standardized areas|domaines|aree|áreas)/, "faltan 16 áreas en " + page);
  }
});
