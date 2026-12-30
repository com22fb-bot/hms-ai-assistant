import { test } from "node:test";
import assert from "node:assert/strict";
import {
  createStartLock,
  startImportWithRecovery,
  statusShowsStartedJob,
  START_PERSISTED_ERROR,
} from "./importStartRecovery.ts";

class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

const noSleep = async () => {};

test("doble toque: el candado solo deja pasar un inicio", () => {
  const lock = createStartLock();
  assert.equal(lock.acquire(), true);
  assert.equal(lock.acquire(), false);
  lock.release();
  assert.equal(lock.acquire(), true);
});

test("inicio duplicado (500 por choque): si la descarga ya corre, se muestra su avance sin error", async () => {
  let posts = 0;
  const outcome = await startImportWithRecovery({
    postStart: async () => {
      posts += 1;
      throw new ApiError("No fue posible establecer el contexto seguro de la cuenta Donexto.", 500);
    },
    fetchStatus: async () => ({ active: { id: "job-1" }, phase: "downloading" }),
    sleep: noSleep,
  });
  assert.equal(outcome.kind, "started");
  assert.equal(posts, 1);
});

test("tiempo agotado del inicio: se reconcilia con el estado", async () => {
  const outcome = await startImportWithRecovery({
    postStart: () => new Promise(() => {}),
    fetchStatus: async () => ({ active: null, job_status: "queued" }),
    sleep: noSleep,
    timeoutMs: 5,
  });
  assert.equal(outcome.kind, "started");
});

test("descarga pausada por el vigilante NO cuenta como iniciada: hay que reanudarla", () => {
  assert.equal(statusShowsStartedJob({ active: null, job_status: "paused", phase: "failed" }), false);
  assert.equal(statusShowsStartedJob({ active: null, job_status: null, phase: "initial_review" }), false);
});

test("falla transitoria sin trabajo: reintenta sola y termina bien", async () => {
  let posts = 0;
  const outcome = await startImportWithRecovery({
    postStart: async () => {
      posts += 1;
      if (posts < 3) throw new ApiError("HTTP 503", 503);
      return { status: "ok" };
    },
    fetchStatus: async () => ({ active: null, phase: "initial_review" }),
    sleep: noSleep,
  });
  assert.equal(outcome.kind, "started");
  assert.equal(posts, 3);
});

test("si persiste, muestra texto amable y nunca el mensaje crudo", async () => {
  let posts = 0;
  const outcome = await startImportWithRecovery({
    postStart: async () => {
      posts += 1;
      throw new ApiError("No fue posible establecer el contexto seguro de la cuenta Donexto.", 500);
    },
    fetchStatus: async () => ({ active: null, phase: "initial_review" }),
    sleep: noSleep,
  });
  assert.equal(outcome.kind, "failed");
  assert.equal(posts, 4);
  if (outcome.kind === "failed") {
    assert.equal(outcome.message, START_PERSISTED_ERROR);
    assert.doesNotMatch(outcome.message, /contexto seguro/);
  }
});

test("error de sesión o de credenciales se informa sin reintentar", async () => {
  let posts = 0;
  const outcome = await startImportWithRecovery({
    postStart: async () => {
      posts += 1;
      throw new ApiError("La sesión Donexto expiró. Vuelve a iniciar sesión.", 401);
    },
    fetchStatus: async () => ({ active: { id: "x" } }),
    sleep: noSleep,
  });
  assert.equal(outcome.kind, "failed");
  assert.equal(posts, 1);
});
