/**
 * Qué pantalla muestra el asistente de descarga. Función pura para poder
 * probar cada estado del trabajo contra cada acción.
 */
export type WizardStatusLike = {
  phase?: string | null;
  active?: unknown;
  needs_initial_import?: boolean | null;
  initial_import_complete?: boolean | null;
  job_status?: string | null;
  resumable?: boolean | null;
  progress?: unknown;
} | null | undefined;

export type WizardScreen = "loading" | "review" | "progress" | "ready" | "failed" | "fallback";

export function wizardScreen(
  status: WizardStatusLike,
  loading: boolean,
  hasInventory: boolean,
): WizardScreen {
  if (loading) return "loading";
  if (!status || typeof status !== "object") return "fallback";
  const phase = String(status.phase ?? "");
  if (phase === "failed") return "failed";
  if (status.active && status.progress) return "progress";
  if (
    status.needs_initial_import
    && !status.active
    && hasInventory
    && (phase === "initial_review" || phase === "")
  ) {
    return "review";
  }
  if (status.initial_import_complete && !status.active && phase === "ready") return "ready";
  return "fallback";
}

/** Texto visible seguro: oculta códigos técnicos (snake_case) y mensajes vacíos. */
export function safeUserMessage(message: unknown, fallback: string): string {
  const text = typeof message === "string" ? message.trim() : "";
  if (!text) return fallback;
  if (/\b[a-z0-9]+(?:_[a-z0-9]+)+\b/.test(text)) return fallback;
  if (/^(?:error|exception|traceback|http \d{3})\b/i.test(text) && !/[áéíóúñ]/i.test(text)) return fallback;
  if (/[{}\[\]<>]/.test(text)) return fallback;
  return text;
}
