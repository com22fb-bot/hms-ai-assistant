import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  installerLang,
  installerView,
  NOTICES,
  CLOSE_APP_NOTICE,
  INSTALLER_TEXT,
  installerNotice,
  stableEtaSeconds,
  STEP_COPY,
} from "./importInstallerSteps.ts";

const read = (p: string) => readFileSync(new URL(p, import.meta.url), "utf8");

test("pasos derivados del estado real", () => {
  assert.equal(installerView({ active: { id: "j" }, job_status: "queued", progress: { found: 0 } }).current, "connect");
  assert.equal(installerView({ active: { id: "j" }, job_status: "running", phase: "downloading", progress: { found: 0, downloaded: 0 } }).current, "count");
  const dl = installerView({ active: { id: "j" }, job_status: "running", phase: "downloading", progress: { found: 80, downloaded: 40, expected: 160 } });
  assert.equal(dl.current, "download");
  assert.equal(dl.percent, 50);
  assert.deepEqual(dl.steps.map((s) => s.state), ["done", "done", "current", "pending", "pending", "pending"]);
  assert.equal(installerView({ active: { id: "j" }, job_status: "running", phase: "classifying", progress: { downloaded: 100, classified: 0 } }).current, "classify");
  assert.equal(installerView({ active: { id: "j" }, job_status: "running", phase: "classifying", progress: { downloaded: 100, classified: 20, created_cases: 3 } }).current, "cases");
  const done = installerView({ active: null, job_status: "completed", phase: "ready", progress: {} });
  assert.equal(done.current, "done");
  assert.ok(done.steps.every((s) => s.state === "done"));
});

test("pausa del vigilante: marca pausa y no inventa avance", () => {
  const v = installerView({ active: null, job_status: "paused", phase: "failed", resumable: true, progress: { found: 50, expected: 100 } });
  assert.equal(v.paused, true);
  assert.equal(v.current, "download");
  assert.equal(v.percent, 50);
});

test("estados raros no rompen los pasos", () => {
  for (const s of [null, undefined, {}, { phase: "weird" }, { job_status: "zombie", progress: { found: Number.NaN } }] as never[]) {
    const v = installerView(s);
    assert.equal(v.steps.length, 6);
  }
});

test("tiempo restante solo con ritmo estable", () => {
  assert.equal(stableEtaSeconds([{ at: 0, processed: 0 }], 100), null);
  assert.equal(stableEtaSeconds([{ at: 0, processed: 0 }, { at: 10000, processed: 10 }, { at: 20000, processed: 20 }], 100), 80);
  assert.equal(stableEtaSeconds([{ at: 0, processed: 0 }, { at: 10000, processed: 30 }, { at: 20000, processed: 32 }], 100), null);
  assert.equal(stableEtaSeconds([{ at: 0, processed: 0 }, { at: 10000, processed: 0 }, { at: 20000, processed: 0 }], 100), null);
});

test("textos ES/EN completos y sin códigos", () => {
  assert.equal(installerLang("fr"), "en");
  assert.equal(installerLang("es"), "es");
  for (const lang of ["es", "en"] as const) {
    for (const id of ["connect", "count", "download", "classify", "cases", "done"] as const) {
      assert.ok(STEP_COPY[lang][id].title && STEP_COPY[lang][id].detail);
      assert.ok(NOTICES[lang][id].length >= 1);
      for (const text of [STEP_COPY[lang][id].title, STEP_COPY[lang][id].detail, ...NOTICES[lang][id]]) {
        assert.doesNotMatch(text, /[a-z]+_[a-z]+/);
      }
    }
  }
  assert.equal(STEP_COPY.es.connect.title, "Conectando de forma segura con tu correo");
});

test("componente accesible, movimiento reducido y sin colores propios", () => {
  const c = read("../components/ImportInstallerSteps.tsx");
  assert.match(c, /aria-live="polite"/);
  assert.match(c, /aria-current=\{state === "current" \? "step"/);
  const css = read("../components/import-installer.css");
  assert.match(css, /prefers-reduced-motion: reduce/);
  assert.deepEqual(css.match(/#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(/g), null);
  // DON-105: el panel ya no lista pasos; es una sola barra con una línea de estado.
  assert.doesNotMatch(read("../components/ImportStatusPanel.tsx"), /<ImportInstallerSteps/);
  assert.match(read("../components/GuidedImportWizard.tsx"), /<ImportInstallerSteps status=\{status\} \/>/);
});

test("ningún aviso de descarga promete notificaciones: las push están apagadas", () => {
  const promise = /avisamos|avisaremos|te aviso|notific|notif(y|ies)|let you know|préviendrons|avvert|avviser|informaremos|avisar/i;
  const texts: string[] = [];
  for (const lang of ["es", "en"] as const) {
    for (const list of Object.values(NOTICES[lang])) texts.push(...list);
    for (const copy of Object.values(STEP_COPY[lang])) texts.push(copy.title, copy.detail);
    texts.push(...Object.values(INSTALLER_TEXT[lang]));
  }
  texts.push(...Object.values(CLOSE_APP_NOTICE));
  const wizardDict = read("./i18n/importWizard.ts");
  const panel = read("../components/ImportStatusPanel.tsx");
  assert.deepEqual(Object.keys(CLOSE_APP_NOTICE).sort(), ["en", "es", "fr", "it", "pt"]);
  for (const text of texts) assert.doesNotMatch(text, promise);
  for (const source of [wizardDict, panel]) {
    assert.doesNotMatch(source, /te avisamos al terminar|te avisaremos|we'll notify you|we will notify you|let you know when/i);
  }
  for (const language of ["es", "en", "fr", "it", "pt"]) {
    assert.equal(installerNotice(language, "count", 0), CLOSE_APP_NOTICE[language]);
  }
});
