// 9.16 Historial de cuentas y bóveda cifrada para usuarios que regresan.
// Lógica pura (sin red) para la tarjeta «Bienvenido de nuevo» y el aviso
// «Pausar o cancelar suscripción» vs «Eliminar cuenta». Las llamadas viven en
// accountVaultClient.ts. Nunca se recibe ni se muestra la credencial.

export const ACCOUNT_RETURN_STATUS_PATH = "/api/hms/account/return/status";
export const ACCOUNT_RETURN_CHECK_PATH = "/api/hms/account/return/check";
export const ACCOUNT_RETURN_VERIFY_PATH = "/api/hms/account/return/verify";
export const ACCOUNT_DELETE_CONFIRM_PATH = "/api/hms/account/delete/confirm";

/** Lo que el backend espera para «Eliminar definitivamente». */
export const DELETE_CONFIRMATION_WORD = "ELIMINAR";

export type ReturnStatus = {
  status: string;
  has_history: boolean;
  mailbox_active: boolean;
  offer_reactivation: boolean;
  first_registered_at?: string | null;
};

export type ReturnOutcome = "reactivated" | "reconnection_required" | "no_history";

export type VaultCopy = {
  title: string;
  body: string;
  sendCode: string;
  codeLabel: string;
  codeHint: string;
  verify: string;
  sending: string;
  verifying: string;
  reactivated: string;
  reconnectionRequired: string;
  noHistory: string;
  reconnect: string;
  deleteTitle: string;
  pauseExplainer: string;
  deleteExplainer: string;
  deleteOpen: string;
  deleteConfirmQuestion: string;
  cancel: string;
  deleteForever: string;
  deleting: string;
  deletedVault: string;
  deletedAccount: string;
  genericError: string;
};

export const VAULT_COPY_ES: VaultCopy = {
  title: "Bienvenido de nuevo",
  body: "Encontramos una conexión guardada para tu buzón. Confirma tu identidad con el código que enviamos a tu correo para intentar reactivarla.",
  sendCode: "Enviarme el código",
  codeLabel: "Código de 6 dígitos",
  codeHint: "Revisa tu bandeja de entrada y la de spam.",
  verify: "Confirmar y reactivar",
  sending: "Enviando…",
  verifying: "Reactivando…",
  reactivated: "Tu conexión fue reactivada. No necesitas crear una nueva contraseña de aplicación.",
  reconnectionRequired: "La conexión guardada ya no es válida. Puedes reconectar tu buzón o usar el plan alternativo disponible.",
  noHistory: "No encontramos una conexión guardada para tu correo.",
  reconnect: "Reconectar buzón",
  deleteTitle: "Pausar o cancelar suscripción vs. Eliminar cuenta",
  pauseExplainer: "Si pausas o cancelas tu suscripción, Donexto conserva cifrada la llave de tu buzón para que, si regresas, recuperes tu conexión sin crear una nueva contraseña de aplicación.",
  deleteExplainer: "Si eliminas tu cuenta, borramos de forma permanente la credencial guardada de tu buzón. Si algún día regresas, tendrás que conectar tu buzón desde cero.",
  deleteOpen: "Eliminar cuenta",
  deleteConfirmQuestion: "¿Seguro que quieres eliminar tu cuenta? Esta acción borra para siempre la credencial guardada de tu buzón y no se puede deshacer.",
  cancel: "Cancelar",
  deleteForever: "Eliminar definitivamente",
  deleting: "Eliminando…",
  deletedVault: "Borramos de forma permanente la credencial guardada de tu buzón. Para terminar de borrar el resto de tu cuenta y tus datos, escribe a support@donexto.com.",
  deletedAccount: "Tu cuenta y la credencial guardada de tu buzón se eliminaron de forma permanente.",
  genericError: "No se pudo completar. Inténtalo de nuevo en unos minutos.",
};

export const VAULT_COPY_EN: VaultCopy = {
  title: "Welcome back",
  body: "We found a saved connection for your mailbox. Confirm it is you with the code we sent to your email to try to reactivate it.",
  sendCode: "Send me the code",
  codeLabel: "6-digit code",
  codeHint: "Check your inbox and spam folder.",
  verify: "Confirm and reactivate",
  sending: "Sending…",
  verifying: "Reactivating…",
  reactivated: "Your connection was reactivated. You don't need to create a new app password.",
  reconnectionRequired: "The saved connection is no longer valid. You can reconnect your mailbox or use the available alternative plan.",
  noHistory: "We couldn't find a saved connection for your email.",
  reconnect: "Reconnect mailbox",
  deleteTitle: "Pause or cancel subscription vs. Delete account",
  pauseExplainer: "If you pause or cancel your subscription, Donexto keeps your mailbox key encrypted so that, if you come back, you recover your connection without creating a new app password.",
  deleteExplainer: "If you delete your account, we permanently erase your mailbox's saved credential. If you ever come back, you will connect your mailbox from scratch.",
  deleteOpen: "Delete account",
  deleteConfirmQuestion: "Are you sure you want to delete your account? This permanently erases your mailbox's saved credential and cannot be undone.",
  cancel: "Cancel",
  deleteForever: "Delete permanently",
  deleting: "Deleting…",
  deletedVault: "We permanently erased your mailbox's saved credential. To finish deleting the rest of your account and data, write to support@donexto.com.",
  deletedAccount: "Your account and your mailbox's saved credential were permanently deleted.",
  genericError: "Could not complete. Try again in a few minutes.",
};

export function vaultCopy(language: string | null | undefined): VaultCopy {
  return (language || "").toLowerCase().startsWith("en") ? VAULT_COPY_EN : VAULT_COPY_ES;
}

/** Solo dígitos, máximo 6 (pegar «123 456» funciona). */
export function cleanReturnCode(raw: string): string {
  return (raw || "").replace(/\D/g, "").slice(0, 6);
}

export function isCompleteCode(raw: string): boolean {
  return cleanReturnCode(raw).length === 6;
}

/** La tarjeta solo aparece si hay historial y no hay buzón activo. */
export function shouldOfferReactivation(status: ReturnStatus | null | undefined): boolean {
  return Boolean(status && status.has_history && !status.mailbox_active && status.offer_reactivation !== false);
}

export function normalizeOutcome(raw: unknown): ReturnOutcome {
  return raw === "reactivated" || raw === "no_history" ? raw : "reconnection_required";
}

export function outcomeMessage(outcome: ReturnOutcome, copy: VaultCopy): string {
  if (outcome === "reactivated") return copy.reactivated;
  if (outcome === "no_history") return copy.noHistory;
  return copy.reconnectionRequired;
}

export function deleteResultMessage(result: { account_deleted?: boolean } | null | undefined, copy: VaultCopy): string {
  return result?.account_deleted ? copy.deletedAccount : copy.deletedVault;
}
