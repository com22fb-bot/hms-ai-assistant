import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  cumulativeProgress,
  PROGRESS_TEXT,
  progressView,
  type ProgressStatusData,
} from "./importProgressView.ts";

const read = (rel: string) => readFileSync(new URL(rel, import.meta.url), "utf8");
const now = Date.parse("2026-12-30T21:00:00Z");
const ago = (s: number) => new Date(now - s * 1000).toISOString();

const running: ProgressStatusData = {
  phase: "downloading", job_status: "running", provider: "yahoo",
  active: { id: "j", status: "running", metadata: {} },
  heartbeat_at: ago(5), server_time: new Date(now).toISOString(),
  progress: { expected: 16969, found: 3000, processed: 3000, downloaded: 2900 },
};

test("preparando: inventario aún sin total muestra barra indeterminada y «Preparando tus correos…»", () => {
  const v = progressView({ ...running, job_status: "queued", progress: { expected: 0, found: 0 } }, "es");
  assert.equal(v.kind, "preparing");
  assert.equal(v.indeterminate, true);
  assert.equal(v.status, "Preparando tus correos…");
});

test("preparando: total conocido pero nada revisado todavía no muestra «0 de N»", () => {
  const v = progressView({ ...running, progress: { expected: 16969, found: 0, processed: 0, downloaded: 0 } }, "es");
  assert.equal(v.kind, "preparing");
  assert.equal(v.indeterminate, true);
});

test("revisando: conteo real y «Revisando tus correos…»", () => {
  const v = progressView(running, "es");
  assert.equal(v.kind, "reviewing");
  assert.equal(v.indeterminate, false);
  assert.equal(v.processed, 3000);
  assert.equal(v.expected, 16969);
  assert.equal(v.percent, 18);
  assert.equal(v.status, "Revisando tus correos…");
  assert.equal(v.secondary, "Puedes cerrar la app; seguimos trabajando.");
});

test("creando casos: fase de clasificación", () => {
  const v = progressView({ ...running, phase: "classifying" }, "es");
  assert.equal(v.status, "Creando tus casos…");
});

test("proveedor lento: texto tranquilo con el nombre del proveedor", () => {
  const v = progressView({ ...running, failure: { reason: "provider_throttled" } }, "es");
  assert.equal(v.kind, "provider_slow");
  assert.equal(v.status, "Yahoo va lento; seguimos en un momento.");
  const g = progressView({ ...running, provider: "otro", failure: { reason: "provider_throttled" } }, "es");
  assert.equal(g.status, "Tu correo va lento; seguimos en un momento.");
});

test("sin señal corta: se absorbe en silencio, sin aviso", () => {
  const v = progressView({ ...running, heartbeat_at: ago(150) }, "es");
  assert.equal(v.kind, "reviewing");
  assert.equal(v.status, "Revisando tus correos…");
  const off = progressView(running, "es", { offline: true, offlineSeconds: 120 });
  assert.equal(off.status, "Seguimos trabajando…");
});

test("sin señal larga (>10 min): línea amable, sin Reintentar", () => {
  const v = progressView({ ...running, heartbeat_at: ago(11 * 60) }, "es");
  assert.equal(v.kind, "slow");
  assert.equal(v.status, "Tardando más de lo normal; ya lo estamos revisando.");
  const off = progressView(running, "es", { offline: true, offlineSeconds: 900 });
  assert.equal(off.kind, "slow");
});

test("pausada y detenida: texto tranquilo", () => {
  const paused = progressView({ ...running, active: null, phase: "failed", job_status: "paused", resumable: true }, "es");
  assert.equal(paused.kind, "paused");
  assert.equal(paused.status, "Descarga en pausa. Lo ya descargado está a salvo.");
  const stopped = progressView({ ...running, active: null, job_status: "cancelled" }, "es");
  assert.equal(stopped.status, "Descarga detenida. Lo ya descargado se conserva.");
});

test("terminada: 100 % y «Listo»", () => {
  const v = progressView({ ...running, active: null, phase: "ready", job_status: "completed" }, "es");
  assert.equal(v.kind, "done");
  assert.equal(v.percent, 100);
  assert.equal(v.status, "Listo. Tu correo ya está ordenado.");
});

test("reanudada en Yahoo: suma el avance de intentos anteriores, no vuelve a 0 %", () => {
  const resumed: ProgressStatusData = {
    ...running,
    active: { id: "j", status: "running", metadata: { resume_history: [
      { messages_found: 1760, messages_inserted: 1700 },
      { messages_found: 900, messages_inserted: 880 },
    ] } },
    progress: { expected: 14309, found: 0, processed: 0, downloaded: 0 },
  };
  const c = cumulativeProgress(resumed);
  assert.equal(c.processed, 2660);
  assert.equal(c.expected, 16969);
  assert.equal(c.resumed, true);
  const v = progressView(resumed, "es");
  assert.equal(v.indeterminate, false);
  assert.ok(v.percent > 0);
  const later = progressView({ ...resumed, progress: { expected: 14309, found: 500, processed: 500 } }, "es");
  assert.equal(later.processed, 3160);
});

test("reanudada en Gmail: nunca retrocede por debajo del avance previo", () => {
  const resumed: ProgressStatusData = {
    ...running, provider: "google",
    active: { id: "j", status: "queued", metadata: { resume_history: [{ messages_found: 4000, messages_inserted: 3900 }] } },
    job_status: "queued",
    progress: { expected: 16969, found: 0, processed: 0 },
  };
  assert.equal(cumulativeProgress(resumed).processed, 4000);
  assert.equal(cumulativeProgress(resumed).expected, 16969);
  assert.equal(cumulativeProgress({ ...resumed, progress: { expected: 16969, found: 9000 } }).processed, 9000);
});

test("todos los textos existen en es, en, fr, it y pt, sin códigos técnicos ni promesas de aviso", () => {
  const langs = ["es", "en", "fr", "it", "pt"] as const;
  assert.deepEqual(Object.keys(PROGRESS_TEXT).sort(), [...langs].sort());
  const keys = Object.keys(PROGRESS_TEXT.es).sort();
  for (const lang of langs) {
    assert.deepEqual(Object.keys(PROGRESS_TEXT[lang]).sort(), keys, lang);
    for (const text of Object.values(PROGRESS_TEXT[lang])) {
      assert.ok(text.trim().length > 0, lang);
      assert.doesNotMatch(text, /[a-z]+_[a-z]+|watchdog|avisamos|notify/i);
    }
  }
  assert.equal(progressView(running, "fr").status, "Analyse de vos e-mails…");
  assert.equal(progressView(running, "de").status, "Reviewing your emails…");
});

test("el panel es una sola superficie mínima: sin pasos, sin lista de casos, sin mensajes/min ni avisos técnicos", () => {
  const panel = read("../components/ImportStatusPanel.tsx");
  assert.doesNotMatch(panel, /ImportInstallerSteps|recent_cases|mensajes\/min|messages\/min|Sin señal|role="alert"|AlertTriangle/);
  assert.match(panel, /<ImportProgressContent/);
  assert.match(read("../components/ImportProgressContent.tsx"), /role="progressbar"/);
  assert.match(panel, /aria-live="polite"/);
  assert.match(panel, /if \(wizardOpen\) return null;/);
  assert.match(read("../components/GuidedImportWizard.tsx"), /hms:import-wizard-open/);
  const css = read("../components/import-status-panel.css");
  const apple = css.slice(css.indexOf("DON-105"));
  assert.deepEqual(apple.match(/#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(/g), null);
});

test("DON-101: usa el total y el avance acumulado estables del servidor", () => {
  const resumed: ProgressStatusData = {
    ...running,
    active: { id: "j", status: "running", metadata: { resume_history: [{ messages_found: 1760 }] } },
    progress: { expected: 14309, found: 40, processed: 40, total: 16969, processed_total: 2700, stored: 2660 },
  };
  const c = cumulativeProgress(resumed);
  assert.equal(c.processed, 2700);
  assert.equal(c.expected, 16969);
  const listing = progressView({ ...resumed, download_phase: "listing", progress: { expected: 0, total: 0, processed_total: 0 } }, "es");
  assert.equal(listing.indeterminate, true);
  assert.equal(listing.status, "Preparando tus correos…");
});
