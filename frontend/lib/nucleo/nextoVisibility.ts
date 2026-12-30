/**
 * Ocultar el robot guía Nexto (pedido de Héctor, 8-dic-2026).
 *
 * Se guarda SOLO en este dispositivo, por usuario, en localStorage. No se envía
 * al servidor (evita escrituras en la base mientras el modo solo lectura está
 * activo). La preferencia "Asistente guía (robot)" de Configuración sigue igual.
 */

export function nextoHiddenKey(userId: string | null | undefined): string {
  return `donexto.nucleo.nexto.hidden.v1:${userId || "local"}`;
}

type StorageLike = Pick<Storage, "getItem" | "setItem" | "removeItem">;

export function readNextoHidden(storage: StorageLike | null | undefined, userId: string | null | undefined): boolean {
  try {
    return storage?.getItem(nextoHiddenKey(userId)) === "1";
  } catch {
    return false;
  }
}

export function writeNextoHidden(storage: StorageLike | null | undefined, userId: string | null | undefined, hidden: boolean): void {
  try {
    if (!storage) return;
    if (hidden) storage.setItem(nextoHiddenKey(userId), "1");
    else storage.removeItem(nextoHiddenKey(userId));
  } catch {
    /* almacenamiento bloqueado: el robot sigue visible en esta sesión */
  }
}

/** El robot se muestra solo si la preferencia del guía está activa y no se ocultó en este dispositivo. */
export function nextoVisible(guidePref: boolean, hiddenLocally: boolean): boolean {
  return guidePref && !hiddenLocally;
}

/** Elementos que tapan la pantalla: mientras alguno exista, Nexto y su globo se ocultan. */
export const NEXTO_BLOCKING_SELECTOR = [
  '[aria-modal="true"]',
  "dialog[open]",
  ".nx .hp-panel",
  '.nx [role="menu"]',
  ".nx .results",
  ".dx-passkey-prompt",
  ".hms-mail-detail-loading",
].join(", ");

export function nextoBlocked(state: {
  drawer: boolean;
  externalOverlay?: boolean;
  modal: boolean;
}): boolean {
  return state.drawer || Boolean(state.externalOverlay) || state.modal;
}
