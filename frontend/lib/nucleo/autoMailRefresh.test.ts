import assert from "node:assert/strict";
import test from "node:test";

import {
  createAutoRefreshLoop,
  normalizeAutoRefreshMinutes,
  runAutoRefreshCycle,
  type AutoCycleResult,
} from "./autoMailRefresh.ts";

function fakeClock() {
  let t = 0;
  return { now: () => t, sleep: async (ms: number) => { t += ms; } };
}

test("intervalo: solo 1, 5, 15 o 30 minutos; estándar 5", () => {
  for (const v of [1, 5, 15, 30]) assert.equal(normalizeAutoRefreshMinutes(v), v);
  for (const v of [0, 2, 60, "x", null, undefined, -5]) assert.equal(normalizeAutoRefreshMinutes(v), 5);
});

test("ciclo: interruptor apagado detiene el bucle", async () => {
  const c = fakeClock();
  const out = await runAutoRefreshCycle({ auto: async () => ({ status: "disabled" }), status: async () => ({}), ...c });
  assert.deepEqual(out, { kind: "stop" });
});

test("ciclo: reconectar no consulta el estado ni reintenta", async () => {
  const c = fakeClock();
  let polled = 0;
  const out = await runAutoRefreshCycle({
    auto: async () => ({ status: "reconnect_required", reason: "yahoo_required" }),
    status: async () => { polled += 1; return {}; },
    ...c,
  });
  assert.deepEqual(out, { kind: "reconnect", reason: "yahoo_required" });
  assert.equal(polled, 0);
});

test("ciclo: límite por minuto o error de red siguen esperando el próximo turno", async () => {
  const c = fakeClock();
  assert.deepEqual(await runAutoRefreshCycle({ auto: async () => ({ status: "rate_limited" }), status: async () => ({}), ...c }), { kind: "continue" });
  assert.deepEqual(await runAutoRefreshCycle({ auto: async () => { throw new Error("offline"); }, status: async () => ({}), ...c }), { kind: "continue" });
});

test("ciclo: sigue el trabajo hasta terminar y reporta correos nuevos", async () => {
  const c = fakeClock();
  const states = [{ active: { status: "running" } }, { active: null, latest: { status: "completed", messages_inserted: 3 } }];
  const out = await runAutoRefreshCycle({ auto: async () => ({ status: "started" }), status: async () => states.shift() ?? {}, ...c });
  assert.deepEqual(out, { kind: "done", inserted: 3 });
});

test("ciclo: trabajo fallido por permiso vencido pide reconectar", async () => {
  const c = fakeClock();
  const out = await runAutoRefreshCycle({
    auto: async () => ({ status: "already_active" }),
    status: async () => ({ active: null, latest: { status: "failed", last_error: "invalid_grant" } }),
    ...c,
  });
  assert.deepEqual(out, { kind: "reconnect", reason: "needs_reauth" });
});

function harness(results: AutoCycleResult[], visible = () => true) {
  const timers: { fn: () => void; ms: number }[] = [];
  const log = { cycles: 0, reconnect: [] as string[], mail: [] as number[] };
  const loop = createAutoRefreshLoop({
    runCycle: async () => { log.cycles += 1; return results.shift() ?? { kind: "continue" }; },
    setTimer: (fn, ms) => { const h = { fn, ms }; timers.push(h); return h; },
    clearTimer: (h) => { const i = timers.indexOf(h as never); if (i >= 0) timers.splice(i, 1); },
    isVisible: visible,
    onReconnect: (r) => log.reconnect.push(r),
    onNewMail: (n) => log.mail.push(n),
  });
  const flush = () => new Promise((r) => setTimeout(r, 0));
  return { loop, timers, log, flush };
}

test("bucle: corre al abrir y luego cada N minutos", async () => {
  const h = harness([{ kind: "done", inserted: 2 }, { kind: "continue" }]);
  h.loop.start(15);
  await h.flush();
  assert.equal(h.log.cycles, 1);
  assert.deepEqual(h.log.mail, [2]);
  assert.equal(h.timers.length, 1);
  assert.equal(h.timers[0].ms, 15 * 60_000);
  h.timers[0].fn();
  await h.flush();
  assert.equal(h.log.cycles, 2);
  assert.equal(h.timers.at(-1)?.ms, 15 * 60_000);
});

test("bucle: cambiar el intervalo reprograma el siguiente turno", async () => {
  const h = harness([]);
  h.loop.start(5);
  await h.flush();
  h.loop.setMinutes(1);
  assert.equal(h.timers.length, 1);
  assert.equal(h.timers[0].ms, 60_000);
});

test("bucle: reconectar avisa UNA sola vez y no vuelve a intentar", async () => {
  const h = harness([{ kind: "reconnect", reason: "needs_reauth" }]);
  h.loop.start(1);
  await h.flush();
  assert.deepEqual(h.log.reconnect, ["needs_reauth"]);
  assert.equal(h.timers.length, 0);
  assert.equal(h.loop.stopped, true);
  h.loop.start(1);
  h.loop.kick();
  await h.flush();
  assert.equal(h.log.cycles, 1);
  assert.deepEqual(h.log.reconnect, ["needs_reauth"]);
});

test("bucle: interruptor apagado detiene sin temporizadores", async () => {
  const h = harness([{ kind: "stop" }]);
  h.loop.start(5);
  await h.flush();
  assert.equal(h.timers.length, 0);
  assert.equal(h.loop.stopped, true);
});

test("bucle: con la app en segundo plano no consulta, solo reprograma", async () => {
  const h = harness([], () => false);
  h.loop.start(5);
  await h.flush();
  assert.equal(h.log.cycles, 0);
  assert.equal(h.timers.length, 1);
});
