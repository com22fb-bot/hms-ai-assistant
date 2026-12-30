import type { ImportKey } from "@/lib/i18n/importWizard";

export type FailureStatus = {
  phase?: string | null;
  job_status?: string | null;
  resumable?: boolean | null;
  failure?: { reason?: string | null; reconnect_required?: boolean; message?: string | null } | null;
};

/** Descarga pausada o incompleta que se puede reanudar. */
export function isPausedDownload(status: FailureStatus | null | undefined): boolean {
  if (!status || status.failure?.reconnect_required) return false;
  if (String(status.job_status ?? "").toLowerCase() === "paused") return true;
  return status.phase === "failed" && Boolean(status.resumable);
}

const RAW_CODE = /\b[a-z]+(?:_[a-z0-9]+)+\b/;

/** Texto amable para el usuario: nunca un código técnico ni last_error crudo. */
export function failureCopy(
  status: FailureStatus | null | undefined,
  t: (key: ImportKey) => string,
): string {
  const reason = String(status?.failure?.reason ?? "").toLowerCase().replace(/^watchdog_/, "");
  if (status?.failure?.reconnect_required || reason === "auth") return t("failedBody");
  if (reason === "error_rate_exceeded") return t("pausedErrorRate");
  if (reason === "stalled") return t("pausedStalled");
  if (reason === "provider_throttled") return t("pausedProvider");
  if (isPausedDownload(status) || reason === "download_incomplete" || reason === "paused") {
    return t("pausedGeneric");
  }
  const message = String(status?.failure?.message ?? "");
  if (message && !RAW_CODE.test(message)) return message;
  return t("failedBody");
}

