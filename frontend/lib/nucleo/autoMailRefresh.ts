/**
 * Correo automático: trae correo nuevo al abrir la app y cada N minutos
 * mientras está abierta (N elegido por el usuario: 1, 5, 15 o 30; estándar 5).
 *
 * Usa POST /gmail/import/auto, que reutiliza la importación incremental
 * guiada (solo lectura), respeta "ya hay un trabajo activo" y limita a una
 * por cuenta por minuto. Lógica pura: reloj, temporizadores y peticiones se
 * inyectan para probarla sin navegador.
 */
import { jobOutcome, type ImportStatusPayload } from "./mailRefresh.ts";

export const AUTO_REFRESH_CHOICES = [1, 5, 15, 30] as const;
export const DEFAULT_AUTO_REFRESH_MINUTES = 5;

export function normalizeAutoRefreshMinutes(value: unknown): number {
  const minutes = Number(value);
  return (AUTO_REFRESH_CHOICES as readonly number[]).includes(minutes) ? minutes : DEFAULT_AUTO_REFRESH_MINUTES;
}

export type AutoRefreshResponse = {
  status?: string | null;
  reason?: string | null;
  retry_after_seconds?: number | null;
};

export type AutoCycleResult =
  | { kind: "stop" }
  | { kind: "reconnect"; reason: string }
  | { kind: "done"; inserted: number }
  | { kind: "continue" };

export type AutoCycleDeps = {
  auto: () => Promise<AutoRefreshResponse>;
  status: () => Promise<ImportStatusPayload>;
  sleep: (ms: number) => Promise<void>;
  now: () => number;
  pollMs?: number;
  timeoutMs?: number;
};

/** One automatic cycle: ask the backend, then follow the job if one runs. */
export async function runAutoRefreshCycle(deps: AutoCycleDeps): Promise<AutoCycleResult> {
  let response: AutoRefreshResponse;
  try {
    response = await deps.auto();
  } catch {
    return { kind: "continue" };
  }
  const status = String(response?.status || "");
  if (status === "disabled" || status === "no_mailbox") return { kind: "stop" };
  if (status === "reconnect_required") return { kind: "reconnect", reason: String(response.reason || "needs_reauth") };
  if (status !== "started" && status !== "already_active") return { kind: "continue" };

  const pollMs = deps.pollMs ?? 3000;
  const deadline = deps.now() + (deps.timeoutMs ?? 240_000);
  while (deps.now() < deadline) {
    await deps.sleep(pollMs);
    let payload: ImportStatusPayload;
    try {
      payload = await deps.status();
    } catch {
      continue;
    }
    const outcome = jobOutcome(payload);
    if (!outcome) continue;
    if (outcome.ok) return { kind: "done", inserted: outcome.inserted };
    if (outcome.reason === "auth") return { kind: "reconnect", reason: "needs_reauth" };
    return { kind: "continue" };
  }
  return { kind: "continue" };
}

export type AutoLoopDeps = {
  runCycle: () => Promise<AutoCycleResult>;
  setTimer: (fn: () => void, ms: number) => unknown;
  clearTimer: (handle: unknown) => void;
  isVisible?: () => boolean;
  onReconnect: (reason: string) => void;
  onNewMail: (inserted: number) => void;
};

export type AutoLoop = {
  start: (minutes: number) => void;
  setMinutes: (minutes: number) => void;
  kick: () => void;
  stop: () => void;
  readonly stopped: boolean;
};

/**
 * Runs a cycle right away (app opened) and then every N minutes. Stops for
 * good when the kill switch is off or the mailbox needs reconnecting; the
 * reconnect notice is raised once, never retried in a loop.
 */
export function createAutoRefreshLoop(deps: AutoLoopDeps): AutoLoop {
  let minutes = DEFAULT_AUTO_REFRESH_MINUTES;
  let timer: unknown = null;
  let running = false;
  let stopped = true;
  let reconnectNotified = false;

  const clear = () => {
    if (timer !== null) deps.clearTimer(timer);
    timer = null;
  };
  const schedule = () => {
    clear();
    if (!stopped) timer = deps.setTimer(() => void tick(), minutes * 60_000);
  };
  const tick = async () => {
    if (stopped) return;
    if (running || (deps.isVisible && !deps.isVisible())) {
      schedule();
      return;
    }
    running = true;
    try {
      const result = await deps.runCycle();
      if (result.kind === "stop") {
        stopped = true;
      } else if (result.kind === "reconnect") {
        stopped = true;
        if (!reconnectNotified) {
          reconnectNotified = true;
          deps.onReconnect(result.reason);
        }
      } else if (result.kind === "done" && result.inserted > 0) {
        deps.onNewMail(result.inserted);
      }
    } finally {
      running = false;
    }
    if (stopped) clear();
    else schedule();
  };

  return {
    start(next) {
      minutes = normalizeAutoRefreshMinutes(next);
      if (!stopped || reconnectNotified) return;
      stopped = false;
      void tick();
    },
    setMinutes(next) {
      minutes = normalizeAutoRefreshMinutes(next);
      if (!stopped && !running) schedule();
    },
    kick() {
      if (!stopped) void tick();
    },
    stop() {
      stopped = true;
      clear();
    },
    get stopped() {
      return stopped;
    },
  };
}
