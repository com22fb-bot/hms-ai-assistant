// Paquete F: helpers puros para 9.15 (reenvío inbound), borrado de cuenta (Apple 5.1.1(v) / Google Play)
// y Digital Asset Links (/.well-known/assetlinks.json).

export const INBOUND_FORWARD_PATH = "/api/hms/mail/inbound-forwarding";
export const SELF_DELETE_ACCOUNT_PATH = "/api/hms/account";
export const DEFAULT_ANDROID_PACKAGE = "com.donexto.app";
export const DEFAULT_PLAY_SHA256_PLACEHOLDER = "REPLACE_WITH_GOOGLE_PLAY_APP_SIGNING_SHA256";

export interface InboundInstruction {
  provider: string;
  title: string;
  steps: string;
}

export interface InboundForwardConfig {
  status: string;
  enabled: boolean;
  only_new_mail: boolean;
  requires_app_password: boolean;
  address: string;
  is_active: boolean;
  instructions: InboundInstruction[];
}

export interface AssetLinkStatement {
  relation: string[];
  target: {
    namespace: "android_app";
    package_name: string;
    sha256_cert_fingerprints: string[];
  };
}

export function isValidDeleteConfirmation(raw: string): boolean {
  const normalized = (raw || "").trim().toUpperCase();
  return normalized === "ELIMINAR" || normalized === "DELETE";
}

export function buildAssetLinksPayload(
  packageName = DEFAULT_ANDROID_PACKAGE,
  sha256Csv = DEFAULT_PLAY_SHA256_PLACEHOLDER,
): AssetLinkStatement[] {
  const pkg = (packageName || DEFAULT_ANDROID_PACKAGE).trim() || DEFAULT_ANDROID_PACKAGE;
  const fingerprints = (sha256Csv || DEFAULT_PLAY_SHA256_PLACEHOLDER)
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  return [
    {
      relation: ["delegate_permission/common.handle_all_urls"],
      target: {
        namespace: "android_app",
        package_name: pkg,
        sha256_cert_fingerprints:
          fingerprints.length > 0 ? fingerprints : [DEFAULT_PLAY_SHA256_PLACEHOLDER],
      },
    },
  ];
}

export function paqueteFCopy(language: string) {
  const isEn = (language || "es").toLowerCase().startsWith("en");
  if (isEn) {
    return {
      inboundTitle: "Plan B: Forward new emails (no app passwords)",
      inboundDesc: "Forward new messages from Yahoo, Gmail, Outlook or iCloud to your personal Donexto address without sharing passwords.",
      inboundAddressLabel: "Your Donexto forwarding address",
      inboundCopy: "Copy address",
      inboundCopied: "Copied",
      inboundOnlyNew: "Only new forwarded emails are processed. Your original mailbox is never modified.",
      inboundDisabledBadge: "Channel ready (inactive until enabled)",
      inboundEnabledBadge: "Active",
      deleteRowTitle: "Delete my account permanently",
      deleteRowDesc: "Permanently erases your Donexto data (emails stored in Donexto, cases, attachments, tokens and plan). Your original external mailbox is never touched.",
      deleteBtn: "Delete account",
      deleteStep1Title: "Delete your Donexto account?",
      deleteStep1Body: "This action permanently deletes your Donexto account, stored emails, cases, attachments, OAuth tokens, and preferences. Your original Gmail, Yahoo, Outlook or iCloud mailbox will NOT be touched.",
      deleteContinue: "Continue",
      deleteCancel: "Cancel",
      deleteStep2Prompt: "Type DELETE (or ELIMINAR) to confirm permanent deletion:",
      deletePlaceholder: "DELETE",
      deleteConfirmBtn: "Delete my account permanently",
      deleteBusy: "Deleting…",
      deleteGenericError: "Could not delete the account right now. Please try again.",
    };
  }
  return {
    inboundTitle: "Plan B: Reenviar correo nuevo (sin contraseñas de app)",
    inboundDesc: "Reenvía tus correos nuevos desde Yahoo, Gmail, Outlook o iCloud a tu dirección propia de Donexto sin compartir contraseñas.",
    inboundAddressLabel: "Tu dirección de reenvío Donexto",
    inboundCopy: "Copiar dirección",
    inboundCopied: "Copiada",
    inboundOnlyNew: "Solo se procesan correos nuevos reenviados. Tu buzón original nunca se toca.",
    inboundDisabledBadge: "Canal listo (apagado hasta activarlo)",
    inboundEnabledBadge: "Activo",
    deleteRowTitle: "Eliminar mi cuenta permanentemente",
    deleteRowDesc: "Borra todos tus datos dentro de Donexto (correos guardados, casos, adjuntos, tokens y plan). Tu buzón original externo jamás se toca.",
    deleteBtn: "Eliminar cuenta",
    deleteStep1Title: "¿Eliminar tu cuenta de Donexto?",
    deleteStep1Body: "Esta acción borra permanentemente tu cuenta de Donexto, correos guardados, casos, adjuntos, tokens OAuth y preferencias. Tu buzón original de Gmail, Yahoo, Outlook o iCloud NO se toca.",
    deleteContinue: "Continuar",
    deleteCancel: "Cancelar",
    deleteStep2Prompt: "Escribe ELIMINAR (o DELETE) para confirmar el borrado permanente:",
    deletePlaceholder: "ELIMINAR",
    deleteConfirmBtn: "Eliminar mi cuenta permanentemente",
    deleteBusy: "Eliminando…",
    deleteGenericError: "No se pudo eliminar la cuenta en este momento. Intenta de nuevo.",
  };
}
