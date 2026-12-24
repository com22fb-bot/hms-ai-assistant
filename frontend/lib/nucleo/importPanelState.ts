/**
 * Estado de visibilidad y cierre del panel «Descarga de tu correo» (24. D1–D5 / P3).
 * Garantiza que el panel se cierre automáticamente al terminar o cancelar la bajada,
 * y también permita cierre manual inmediato sin quedarse pegado en pantalla.
 */

export const IMPORT_PANEL_AUTO_CLOSE_MS = 4500;

export type ImportPanelState = {
  visible: boolean;
  wasActive: boolean;
  manuallyClosed: boolean;
  shouldScheduleAutoClose: boolean;
  justFinished: boolean;
};

const TERMINAL_JOB_STATUSES = new Set(["completed", "cancelled"]);

export function shouldAutoCloseImportPanel(
  active: boolean,
  jobStatus: string | null | undefined,
): boolean {
  if (active) return false;
  return TERMINAL_JOB_STATUSES.has(String(jobStatus ?? "").trim().toLowerCase());
}

export function nextImportPanelState(
  prev: Pick<ImportPanelState, "visible" | "wasActive" | "manuallyClosed">,
  incoming: { active: boolean; jobStatus?: string | null },
): ImportPanelState {
  const { active, jobStatus } = incoming;
  if (active) {
    return {
      visible: true,
      wasActive: true,
      manuallyClosed: false,
      shouldScheduleAutoClose: false,
      justFinished: false,
    };
  }
  if (prev.wasActive) {
    const autoClose = shouldAutoCloseImportPanel(false, jobStatus);
    return {
      visible: !prev.manuallyClosed,
      wasActive: false,
      manuallyClosed: prev.manuallyClosed,
      shouldScheduleAutoClose: !prev.manuallyClosed && autoClose,
      justFinished: true,
    };
  }
  return {
    visible: prev.visible && !prev.manuallyClosed,
    wasActive: false,
    manuallyClosed: prev.manuallyClosed,
    shouldScheduleAutoClose: false,
    justFinished: false,
  };
}

export function closeImportPanel(): ImportPanelState {
  return {
    visible: false,
    wasActive: false,
    manuallyClosed: true,
    shouldScheduleAutoClose: false,
    justFinished: false,
  };
}
