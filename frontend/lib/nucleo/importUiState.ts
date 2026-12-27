/**
 * Navegación durante la descarga inicial (27-dic-2026).
 *
 * Héctor quedó atrapado: al cerrar con X el modal de importación en curso, el
 * panel «Descarga de tu correo» tapaba el menú inferior en móvil y no se podía
 * minimizar; además el banner «Importa tu correo · Empezar importación» seguía
 * visible aunque la descarga ya estaba corriendo.
 */

/** El banner «Importa tu correo» solo aparece si falta la primera descarga y NO hay una en curso. */
export function shouldShowImportBanner(
  importPending: boolean,
  downloadIssue: { kind?: string } | null | undefined,
): boolean {
  if (!importPending) return false;
  return downloadIssue?.kind !== "running";
}

/**
 * Abrir el correo mientras la primera descarga no terminó: si ya hay una
 * descarga en curso se muestra la bandeja (con lo ya guardado); si no, se abre
 * el asistente para iniciarla.
 */
export function mailOpenAction(
  initialImportComplete: boolean | undefined,
  downloadRunning: boolean,
): "mail" | "wizard" {
  if (initialImportComplete === false && !downloadRunning) return "wizard";
  return "mail";
}

export type ImportPanelView = "hidden" | "expanded" | "minimized";

export type ImportPanelMemory = {
  /** El usuario minimizó/cerró el panel durante la descarga en curso. */
  minimized: boolean;
  wasActive: boolean;
};

export const IMPORT_PANEL_MINIMIZED_KEY = "donexto.importPanel.minimized";

export function initialPanelMemory(): ImportPanelMemory {
  return { minimized: false, wasActive: false };
}

/** Minimizar u ocultar el panel nunca detiene la descarga: solo cambia la vista. */
export function minimizePanel(memory: ImportPanelMemory): ImportPanelMemory {
  return { ...memory, minimized: true };
}

export function expandPanel(memory: ImportPanelMemory): ImportPanelMemory {
  return { ...memory, minimized: false };
}

/** Nueva descarga iniciada por el usuario: el panel vuelve a mostrarse. */
export function panelOnImportStarted(memory: ImportPanelMemory): ImportPanelMemory {
  return { ...memory, minimized: false };
}

export function nextPanelMemory(memory: ImportPanelMemory, active: boolean): ImportPanelMemory {
  if (active) return { minimized: memory.minimized, wasActive: true };
  // Al terminar, la siguiente descarga empieza con el panel visible.
  if (memory.wasActive) return { minimized: false, wasActive: false };
  return { ...memory, wasActive: false };
}

export function panelView(memory: ImportPanelMemory, active: boolean, finishedVisible: boolean): ImportPanelView {
  if (active) return memory.minimized ? "minimized" : "expanded";
  return finishedVisible ? "expanded" : "hidden";
}
