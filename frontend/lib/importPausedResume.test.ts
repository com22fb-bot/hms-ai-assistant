import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  createStartLock,
  startImportWithRecovery,
  statusShowsStartedJob,
  statusShowsPausedJob,
} from "./importStartRecovery.ts";
import { failureCopy, isPausedDownload } from "./importFailureCopy.ts";
import { importText } from "./i18n/importWizard.ts";

const noSleep = async () => {};
const wizard = readFileSync(new URL("../components/GuidedImportWizard.tsx", import.meta.url), "utf8");

// Estado exacto de la pantalla de producción (30-dic 13:31 CDMX).
export const pausedScreen = {
  active: null,
  job_status: "paused",
  phase: "failed" as const,
  needs_initial_import: true,
  resumable: true,
  failure: {
    reason: "error_rate_exceeded",
    reconnect_required: false,
    message: "watchdog_error_rate_exceeded: la descarga se pausó automáticamente (incidencias 6 de 50 mensajes, 12.0%). Lo ya descargado se conserva; puedes reanudarla para continuar.",
  },
};

test("pantalla pausada: el texto nunca muestra el código crudo", () => {
  const copy = failureCopy(pausedScreen, (k) => importText("es", k));
  assert.equal(copy, "Pausamos la descarga para revisar unas fallas de conexión con tu correo. Lo ya descargado está a salvo.");
  assert.doesNotMatch(copy, /watchdog|error_rate|%/);
  assert.equal(isPausedDownload(pausedScreen), true);
  const en = failureCopy(pausedScreen, (k) => importText("en", k));
  assert.match(en, /paused the download/);
  const stalled = failureCopy({ ...pausedScreen, failure: { reason: "stalled", message: "watchdog_stalled: x" } }, (k) => importText("es", k));
  assert.match(stalled, /dejó de avanzar/);
  const raw = failureCopy({ phase: "failed", failure: { reason: "error", message: "imap_connection_lost: boom" } }, (k) => importText("es", k));
  assert.doesNotMatch(raw, /imap_connection_lost/);
});

test("pantalla pausada: la revisión no se muestra junto al aviso y el botón dice Reanudar", () => {
  assert.match(wizard, /screen === "review" && inventory/);
  assert.match(wizard, /T\("resume"\)/);
  assert.doesNotMatch(wizard, /\{status\.failure\?\.message\s*\|\|/);
});

test("Reanudar una descarga pausada manda exactamente un POST y termina", async () => {
  const lock = createStartLock();
  assert.equal(lock.acquire(), true);
  let posts = 0;
  let starting = true;
  try {
    assert.equal(lock.acquire(), false);
    const outcome = await startImportWithRecovery({
      postStart: async () => {
        posts += 1;
        return { status: "ok", job: { id: "663fbbb6", status: "queued", resumed: true, reused: false } };
      },
      fetchStatus: async () => pausedScreen,
      sleep: noSleep,
    });
    assert.equal(outcome.kind, "started");
  } finally {
    starting = false;
    lock.release();
  }
  assert.equal(posts, 1);
  assert.equal(starting, false);
  assert.equal(lock.locked, false);
});

test("trabajo pausado reutilizado no cuenta como iniciado: se reintenta la reanudación", async () => {
  assert.equal(statusShowsStartedJob(pausedScreen), false);
  assert.equal(statusShowsPausedJob(pausedScreen), true);
  assert.equal(statusShowsPausedJob({ status: "ok", job: { status: "paused" } }), true);
  let posts = 0;
  const outcome = await startImportWithRecovery({
    postStart: async () => {
      posts += 1;
      if (posts === 1) return { status: "ok", job: { status: "paused", reused: true } };
      return { status: "ok", job: { status: "queued", resumed: true } };
    },
    fetchStatus: async () => (posts >= 2 ? { active: { id: "j" }, job_status: "running" } : pausedScreen),
    sleep: noSleep,
  });
  assert.equal(posts, 2);
  assert.equal(outcome.kind, "started");
});

test("si sigue pausada tras los intentos, no se declara iniciada y el candado se libera", async () => {
  const lock = createStartLock();
  lock.acquire();
  let outcome;
  try {
    outcome = await startImportWithRecovery({
      postStart: async () => ({ status: "ok", job: { status: "paused", reused: true } }),
      fetchStatus: async () => pausedScreen,
      sleep: noSleep,
    });
  } finally {
    lock.release();
  }
  assert.equal(outcome?.kind, "failed");
  assert.doesNotMatch(outcome?.kind === "failed" ? outcome.message : "", /watchdog/);
  assert.equal(lock.locked, false);
});

test("candado liberado ante tiempo agotado aunque la consulta de estado se cuelgue", async () => {
  const lock = createStartLock();
  lock.acquire();
  let starting = true;
  try {
    const outcome = await startImportWithRecovery({
      postStart: () => new Promise(() => {}),
      fetchStatus: () => new Promise(() => {}),
      sleep: noSleep,
      timeoutMs: 5,
      statusTimeoutMs: 5,
      retryDelaysMs: [0],
    });
    assert.equal(outcome.kind, "failed");
  } finally {
    starting = false;
    lock.release();
  }
  assert.equal(starting, false);
  assert.equal(lock.locked, false);
  const start = wizard.slice(wizard.indexOf("async function start("), wizard.indexOf("async function retryInitialize"));
  assert.match(start, /finally \{\s*setStarting\(false\);\s*startLock\.current\.release\(\);/);
});
