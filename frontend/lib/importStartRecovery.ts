/**
 * DON-102: inicio de la descarga sin errores visibles por condiciones
 * transitorias o duplicadas.
 *
 * - Un solo inicio a la vez (un doble toque no manda dos POST).
 * - Si el POST falla, se agota el tiempo o responde 5xx/409, se consulta el
 *   estado: si la descarga ya existe (activa, en cola o pausada por el
 *   vigilante) se muestra su avance en lugar de un error.
 * - Las fallas transitorias se reintentan solas con espera creciente.
 * - Solo se muestra un error si el problema persiste tras varios intentos,
 *   y siempre con un texto amable (nunca el mensaje crudo del servidor).
 */

export type StartOutcome<S> =
  | { kind: "started"; status: S | null }
  | { kind: "failed"; message: string; reason: unknown };

export type StatusLike = {
  active?: unknown;
  job_status?: string | null;
  phase?: string | null;
  latest?: { status?: string | null } | null;
};

export const START_RETRY_DELAYS_MS = [1500, 4000, 8000];
export const START_STATUS_POLL_DELAYS_MS = [0, 1500, 3000, 5000];
export const START_REQUEST_TIMEOUT_MS = 45000;

export const START_PERSISTED_ERROR =
  "La descarga está tardando más de lo normal en comenzar. Seguimos intentándolo; revisa en un momento el avance en el panel.";

/** La descarga ya existe en el servidor: activa, en cola, corriendo o pausada. */
export function statusShowsStartedJob(status: StatusLike | null | undefined): boolean {
  if (!status) return false;
  if (status.active) return true;
  const jobStatus = String(status.job_status ?? status.latest?.status ?? "").toLowerCase();
  if (["queued", "running", "paused", "interrupted"].includes(jobStatus)) return true;
  return status.phase === "downloading" || status.phase === "classifying";
}

function errorStatus(reason: unknown): number | null {
  if (reason && typeof reason === "object" && "status" in reason) {
    const value = (reason as { status?: unknown }).status;
    return typeof value === "number" ? value : null;
  }
  return null;
}

/** Errores que el usuario debe ver de inmediato (sesión, permisos, reconectar Yahoo). */
export function isUserActionError(reason: unknown): boolean {
  const status = errorStatus(reason);
  if (status === 401 || status === 403) return true;
  if (status === 400 || status === 422) {
    const message = reason instanceof Error ? reason.message.toLowerCase() : "";
    return /contrase|password|conecta|reconect|autoriza|deshabilitad/.test(message);
  }
  return false;
}

export function isTransientStartError(reason: unknown): boolean {
  if (isUserActionError(reason)) return false;
  const status = errorStatus(reason);
  if (status === null) return true; // tiempo agotado, aborto o error de red
  if (status === 0 || status === 408 || status === 409 || status === 425 || status === 429) return true;
  return status >= 500;
}

export class StartTimeoutError extends Error {
  constructor() {
    super("start_timeout");
    this.name = "StartTimeoutError";
  }
}

export function withStartTimeout<T>(promise: Promise<T>, ms: number): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => reject(new StartTimeoutError()), ms);
    promise.then(
      (value) => {
        clearTimeout(timer);
        resolve(value);
      },
      (error) => {
        clearTimeout(timer);
        reject(error);
      },
    );
  });
}

const defaultSleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

export async function startImportWithRecovery<S extends StatusLike>(options: {
  postStart: () => Promise<unknown>;
  fetchStatus: () => Promise<S>;
  sleep?: (ms: number) => Promise<void>;
  retryDelaysMs?: number[];
  statusPollDelaysMs?: number[];
  timeoutMs?: number;
  persistedMessage?: string;
}): Promise<StartOutcome<S>> {
  const sleep = options.sleep ?? defaultSleep;
  const retryDelays = options.retryDelaysMs ?? START_RETRY_DELAYS_MS;
  const pollDelays = options.statusPollDelaysMs ?? START_STATUS_POLL_DELAYS_MS;
  const timeoutMs = options.timeoutMs ?? START_REQUEST_TIMEOUT_MS;
  const persisted = options.persistedMessage ?? START_PERSISTED_ERROR;

  const reconcile = async (): Promise<S | null> => {
    for (const delay of pollDelays) {
      if (delay) await sleep(delay);
      try {
        const status = await options.fetchStatus();
        if (statusShowsStartedJob(status)) return status;
      } catch {
        // El estado tampoco respondió: se vuelve a consultar en silencio.
      }
    }
    return null;
  };

  let lastError: unknown = null;
  for (let attempt = 0; attempt <= retryDelays.length; attempt += 1) {
    try {
      await withStartTimeout(options.postStart(), timeoutMs);
      return { kind: "started", status: null };
    } catch (reason) {
      lastError = reason;
      if (isUserActionError(reason)) {
        return { kind: "failed", message: reason instanceof Error ? reason.message : persisted, reason };
      }
      // ¿La descarga arrancó aunque la respuesta fallara o tardara?
      const status = await reconcile();
      if (status) return { kind: "started", status };
      if (!isTransientStartError(reason)) break;
      if (attempt < retryDelays.length) await sleep(retryDelays[attempt]);
    }
  }
  return { kind: "failed", message: persisted, reason: lastError };
}

/** Candado sincrónico contra doble toque (el estado de React llega tarde). */
export function createStartLock() {
  let locked = false;
  return {
    acquire(): boolean {
      if (locked) return false;
      locked = true;
      return true;
    },
    release(): void {
      locked = false;
    },
    get locked(): boolean {
      return locked;
    },
  };
}
