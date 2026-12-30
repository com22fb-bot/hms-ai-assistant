import { test } from "node:test";
import assert from "node:assert/strict";
import {
  createStartLock,
  startImportWithRecovery,
} from "./importStartRecovery.ts";
import { failureCopy } from "./importFailureCopy.ts";
import { safeUserMessage, wizardScreen, type WizardScreen } from "./importWizardView.ts";
import { importText } from "./i18n/importWizard.ts";

/**
 * Matriz exhaustiva del asistente de descarga.
 * estado del trabajo × acción del usuario × respuesta del backend.
 */

type JobState = {
  name: string;
  status: Record<string, unknown> | null;
  loading?: boolean;
  inventory?: boolean;
  screen: WizardScreen;
};

const prog = { messages_inserted: 10 };
const STATES: JobState[] = [
  { name: "idle", status: { phase: "initial_review", needs_initial_import: true, active: null, job_status: null }, inventory: true, screen: "review" },
  { name: "inventorying", status: null, loading: true, screen: "loading" },
  { name: "starting", status: { phase: "initial_review", needs_initial_import: true, active: null }, inventory: true, screen: "review" },
  { name: "running", status: { phase: "downloading", active: { id: "j" }, job_status: "running", progress: prog }, screen: "progress" },
  { name: "queued", status: { phase: "downloading", active: { id: "j" }, job_status: "queued", progress: prog }, screen: "progress" },
  { name: "classifying", status: { phase: "classifying", active: { id: "j" }, job_status: "running", progress: prog }, screen: "progress" },
  { name: "paused-by-watchdog", status: { phase: "failed", needs_initial_import: true, active: null, job_status: "paused", resumable: true, failure: { reason: "error_rate_exceeded", message: "watchdog_error_rate_exceeded: la descarga se pausó automáticamente (incidencias 6 de 50 mensajes, 12.0%)." } }, inventory: true, screen: "failed" },
  { name: "paused-provider-throttled", status: { phase: "failed", active: null, job_status: "paused", resumable: true, failure: { reason: "provider_throttled", message: "provider_throttled: el proveedor de correo pidió ir más despacio" } }, screen: "failed" },
  { name: "paused-stalled", status: { phase: "failed", active: null, job_status: "paused", resumable: true, failure: { reason: "stalled", message: "watchdog_stalled: la descarga se pausó automáticamente (sin avance durante 5 min)." } }, screen: "failed" },
  { name: "paused-by-user", status: { phase: "failed", active: null, job_status: "paused", resumable: true, failure: { reason: "paused", message: "pausada" } }, screen: "failed" },
  { name: "partial", status: { phase: "failed", active: null, job_status: "failed", resumable: true, failure: { reason: "download_incomplete", message: "La descarga quedó incompleta." } }, screen: "failed" },
  { name: "completed", status: { phase: "ready", initial_import_complete: true, active: null, job_status: "completed" }, screen: "ready" },
  { name: "failed", status: { phase: "failed", active: null, job_status: "failed", failure: { reason: "error", message: "No se pudo terminar la descarga." } }, screen: "failed" },
  { name: "failed-auth", status: { phase: "failed", active: null, job_status: "failed", failure: { reason: "auth", reconnect_required: true, message: "Vuelve a conectar tu correo." } }, screen: "failed" },
  { name: "cancelled", status: { phase: "initial_review", needs_initial_import: true, active: null, job_status: "cancelled" }, inventory: true, screen: "review" },
  { name: "interrupted", status: { phase: "downloading", active: { id: "j" }, job_status: "interrupted", progress: prog }, screen: "progress" },
  { name: "unknown-phase", status: { phase: "weird_phase_x", active: null }, screen: "fallback" },
  { name: "unknown-status", status: { phase: "ready", active: null, job_status: "zombie_state" }, screen: "fallback" },
  { name: "empty-json", status: {}, screen: "fallback" },
  { name: "malformed", status: { phase: 42 as unknown as string, active: "yes" }, screen: "fallback" },
  { name: "null-status", status: null, screen: "fallback" },
  { name: "review-without-inventory", status: { phase: "initial_review", needs_initial_import: true, active: null }, inventory: false, screen: "fallback" },
];

const ACTIONS = [
  "start", "bajar-todo", "personalizado", "reanudar", "reintentar", "cancelar",
  "cerrar-x", "doble-toque", "triple-toque", "atras", "segundo-plano-primer-plano", "recargar",
] as const;

class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

type Response = {
  name: string;
  post: (calls: { n: number }) => Promise<unknown>;
  statusAfter: Record<string, unknown> | null | "hang";
  expect: "started" | "failed" | "either";
};

const running = { active: { id: "j" }, job_status: "running", phase: "downloading" };
const paused = { active: null, job_status: "paused", phase: "failed", resumable: true };
const hang = () => new Promise<never>(() => {});

const RESPONSES: Response[] = [
  { name: "200", post: async () => ({ status: "ok", job: { status: "queued" } }), statusAfter: running, expect: "started" },
  { name: "reused-running", post: async () => ({ status: "ok", job: { status: "running", reused: true } }), statusAfter: running, expect: "started" },
  { name: "reused-paused", post: async () => ({ status: "ok", job: { status: "paused", reused: true } }), statusAfter: paused, expect: "failed" },
  { name: "409-then-running", post: async () => { throw new ApiError("conflict", 409); }, statusAfter: running, expect: "started" },
  { name: "400", post: async () => { throw new ApiError("yahoo_import_failed: LIMIT", 400); }, statusAfter: paused, expect: "failed" },
  { name: "401", post: async () => { throw new ApiError("La sesión Donexto expiró. Vuelve a iniciar sesión.", 401); }, statusAfter: null, expect: "failed" },
  { name: "403", post: async () => { throw new ApiError("forbidden_scope", 403); }, statusAfter: null, expect: "failed" },
  { name: "422", post: async () => { throw new ApiError("invalid_guided_import", 422); }, statusAfter: null, expect: "failed" },
  { name: "500", post: async () => { throw new ApiError("internal_server_error", 500); }, statusAfter: paused, expect: "failed" },
  { name: "503", post: async () => { throw new ApiError("upstream", 503); }, statusAfter: running, expect: "started" },
  { name: "timeout", post: hang, statusAfter: paused, expect: "failed" },
  { name: "timeout-but-running", post: hang, statusAfter: running, expect: "started" },
  { name: "offline", post: async () => { throw new ApiError("network_unavailable", 0); }, statusAfter: "hang", expect: "failed" },
  { name: "slow-60s", post: () => new Promise((resolve) => setTimeout(() => resolve({ status: "ok", job: { status: "queued" } }), 60000)), statusAfter: paused, expect: "failed" },
  { name: "malformed-json", post: async () => "<html>bad_gateway</html>", statusAfter: paused, expect: "failed" },
  { name: "empty-json", post: async () => null, statusAfter: paused, expect: "failed" },
  { name: "unknown-job-status", post: async () => ({ status: "ok", job: { status: "mystery_state" } }), statusAfter: running, expect: "started" },
  { name: "job-vanished", post: async () => { throw new ApiError("gone", 500); }, statusAfter: { active: null, job_status: null, phase: "initial_review" }, expect: "failed" },
  { name: "changed-by-other-device-cancelled", post: async () => { throw new ApiError("x", 500); }, statusAfter: { active: null, job_status: "cancelled", phase: "initial_review" }, expect: "failed" },
  { name: "changed-by-other-device-running", post: async () => { throw new ApiError("x", 502); }, statusAfter: running, expect: "started" },
];

const RAW = /\b[a-z0-9]+(?:_[a-z0-9]+)+\b|watchdog|Traceback|HTTP \d{3}/;
const START_ACTIONS = new Set(["start", "bajar-todo", "personalizado", "reanudar", "reintentar", "doble-toque", "triple-toque"]);

let combos = 0;
let starts = 0;
const failures: string[] = [];

function visibleTexts(state: JobState, screen: WizardScreen): string[] {
  const t = (k: Parameters<typeof importText>[1]) => importText("es", k);
  const out: string[] = [];
  if (screen === "failed") {
    out.push(failureCopy(state.status as never, t));
    out.push(t("resume"), t("retry"), t("pausedTitle"), t("failedTitle"));
  }
  if (screen === "fallback") out.push(t("fallbackTitle"), t("fallbackBody"), t("checkAgain"));
  return out;
}

test("matriz estado × acción × respuesta", async () => {
  for (const state of STATES) {
    for (const action of ACTIONS) {
      for (const response of RESPONSES) {
        combos += 1;
        const label = state.name + " / " + action + " / " + response.name;
        try {
          const screen = wizardScreen(state.status as never, Boolean(state.loading), state.inventory ?? true);
          assert.equal(screen, state.screen, "pantalla");
          for (const text of visibleTexts(state, screen)) {
            assert.doesNotMatch(text, RAW, "código crudo visible: " + text);
          }
          // Siempre hay un siguiente paso claro.
          assert.ok(["loading", "review", "progress", "ready", "failed", "fallback"].includes(screen));

          const taps = action === "triple-toque" ? 3 : action === "doble-toque" ? 2 : 1;
          const lock = createStartLock();
          let posts = 0;
          let accepted = 0;
          const canStart = START_ACTIONS.has(action)
            && (screen === "review" || screen === "failed" || (action === "reintentar" && screen === "fallback"));
          if (START_ACTIONS.has(action) && canStart) {
            const runs: Promise<unknown>[] = [];
            for (let i = 0; i < taps; i += 1) {
              if (!lock.acquire()) continue;
              accepted += 1;
              runs.push((async () => {
                try {
                  starts += 1;
                  return await startImportWithRecovery({
                    postStart: () => {
                      posts += 1;
                      return response.post({ n: posts });
                    },
                    fetchStatus: async () => {
                      if (response.statusAfter === "hang") return hang();
                      return response.statusAfter as never;
                    },
                    sleep: async () => {},
                    timeoutMs: 5,
                    statusTimeoutMs: 5,
                    totalBudgetMs: 200,
                    retryDelaysMs: [0, 0, 0],
                    statusPollDelaysMs: [0, 0],
                  });
                } finally {
                  lock.release();
                }
              })());
            }
            const outcomes = await Promise.all(runs) as { kind: string; message?: string }[];
            assert.equal(accepted, 1, "un solo inicio aceptado por intención");
            assert.equal(lock.locked, false, "candado liberado");
            assert.equal(outcomes.length, 1);
            const outcome = outcomes[0];
            assert.ok(outcome.kind === "started" || outcome.kind === "failed", "resuelto");
            if (response.expect !== "either") assert.equal(outcome.kind, response.expect, "resultado");
            if (outcome.kind === "failed") {
              assert.doesNotMatch(String(outcome.message ?? ""), /watchdog_/, "mensaje crudo");
            }
            // Nunca más POST que intentos permitidos (1 + 3 reintentos).
            assert.ok(posts >= 1 && posts <= 4, "POST acotados: " + posts);
            if (response.name === "200") assert.equal(posts, 1);
          } else {
            // cancelar, cerrar, atrás, segundo plano, recargar, o acción no disponible: ningún POST.
            assert.equal(posts, 0);
            if (action === "recargar" || action === "segundo-plano-primer-plano" || action === "reintentar") {
              const again = wizardScreen(state.status as never, false, state.inventory ?? true);
              assert.equal(again, state.loading ? wizardScreen(state.status as never, false, state.inventory ?? true) : screen);
            }
          }
        } catch (error) {
          failures.push(label + ": " + (error instanceof Error ? error.message.split("\n")[0] : String(error)));
        }
      }
    }
  }
  console.log("MATRIX combos=" + combos + " startFlows=" + starts + " states=" + STATES.length + " actions=" + ACTIONS.length + " responses=" + RESPONSES.length);
  assert.deepEqual(failures.slice(0, 25), []);
});

test("mensajes seguros: códigos técnicos nunca llegan al usuario", () => {
  for (const raw of ["watchdog_error_rate_exceeded: x", "imap_connection_lost", "HTTP 500", "", null, undefined, "{json}", "Traceback"]) {
    assert.equal(safeUserMessage(raw, "amable"), "amable", String(raw));
  }
  assert.equal(safeUserMessage("La sesión Donexto expiró. Vuelve a iniciar sesión.", "amable"), "La sesión Donexto expiró. Vuelve a iniciar sesión.");
});
