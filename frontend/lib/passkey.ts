/**
 * Entrar con huella o cara (passkey / WebAuthn) en la versión web.
 *
 * - La huella o la cara nunca salen del teléfono o la computadora: el
 *   servidor solo guarda la llave pública.
 * - Se ofrece activarla UNA vez, después de entrar, en el navegador (no en la
 *   app instalada, que ya abre sin pedir nada). «Ahora no» la oculta para
 *   siempre en ese equipo.
 * - El código por correo sigue como respaldo.
 * Interruptor: LOGIN_PASSKEY_ENABLED=false en Railway.
 */
import type { AppLanguage } from "./i18n/languages.ts";

export const PASSKEY_LOGIN_OPTIONS_PATH = "/auth/login/passkey/options";
export const PASSKEY_LOGIN_VERIFY_PATH = "/auth/login/passkey/verify";
export const PASSKEY_STATUS_PATH = "/identity/passkey/status";
export const PASSKEY_REGISTER_OPTIONS_PATH = "/identity/passkey/register/options";
export const PASSKEY_REGISTER_VERIFY_PATH = "/identity/passkey/register/verify";
export const PASSKEY_PROMPT_DISMISSED_PREFIX = "donexto_passkey_prompt_done:";

// ---------------------------------------------------------------------------
// base64url
// ---------------------------------------------------------------------------

export function bytesToBase64url(input: ArrayBuffer | ArrayBufferView): string {
  const bytes =
    input instanceof ArrayBuffer
      ? new Uint8Array(input)
      : new Uint8Array(input.buffer, input.byteOffset, input.byteLength);
  let binary = "";
  for (let index = 0; index < bytes.length; index += 1) {
    binary += String.fromCharCode(bytes[index]);
  }
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function base64urlToBytes(value: string): Uint8Array<ArrayBuffer> {
  const normalized = value.replace(/-/g, "+").replace(/_/g, "/");
  const padded = normalized + "=".repeat((4 - (normalized.length % 4)) % 4);
  const binary = atob(padded);
  const bytes = new Uint8Array(new ArrayBuffer(binary.length));
  for (let index = 0; index < binary.length; index += 1) {
    bytes[index] = binary.charCodeAt(index);
  }
  return bytes;
}

// ---------------------------------------------------------------------------
// Opciones del servidor -> API del navegador
// ---------------------------------------------------------------------------

type JsonDescriptor = { id: string; type?: string; transports?: string[] };

function descriptors(list: unknown): PublicKeyCredentialDescriptor[] | undefined {
  if (!Array.isArray(list)) {
    return undefined;
  }
  return (list as JsonDescriptor[])
    .filter((item) => item && typeof item.id === "string")
    .map((item) => ({
      id: base64urlToBytes(item.id),
      type: "public-key" as const,
      ...(Array.isArray(item.transports)
        ? { transports: item.transports as AuthenticatorTransport[] }
        : {}),
    }));
}

export function toCreationOptions(json: Record<string, unknown>): PublicKeyCredentialCreationOptions {
  const user = json.user as { id: string; name: string; displayName: string };
  return {
    ...(json as object),
    challenge: base64urlToBytes(String(json.challenge)),
    user: { ...user, id: base64urlToBytes(user.id) },
    excludeCredentials: descriptors(json.excludeCredentials),
  } as unknown as PublicKeyCredentialCreationOptions;
}

export function toRequestOptions(json: Record<string, unknown>): PublicKeyCredentialRequestOptions {
  const allow = descriptors(json.allowCredentials);
  const options: Record<string, unknown> = {
    ...(json as object),
    challenge: base64urlToBytes(String(json.challenge)),
  };
  if (allow && allow.length) {
    options.allowCredentials = allow;
  } else {
    delete options.allowCredentials;
  }
  return options as unknown as PublicKeyCredentialRequestOptions;
}

// ---------------------------------------------------------------------------
// Respuesta del navegador -> JSON para el servidor
// ---------------------------------------------------------------------------

type BrowserCredential = {
  id: string;
  rawId: ArrayBuffer;
  type: string;
  authenticatorAttachment?: string | null;
  response: {
    clientDataJSON: ArrayBuffer;
    attestationObject?: ArrayBuffer;
    authenticatorData?: ArrayBuffer;
    signature?: ArrayBuffer;
    userHandle?: ArrayBuffer | null;
    getTransports?: () => string[];
  };
};

export function registrationToJSON(credential: BrowserCredential): Record<string, unknown> {
  const response = credential.response;
  let transports: string[] = [];
  try {
    transports = typeof response.getTransports === "function" ? response.getTransports() : [];
  } catch {
    transports = [];
  }
  return {
    id: credential.id,
    rawId: bytesToBase64url(credential.rawId),
    type: credential.type,
    authenticatorAttachment: credential.authenticatorAttachment ?? undefined,
    response: {
      clientDataJSON: bytesToBase64url(response.clientDataJSON),
      attestationObject: bytesToBase64url(response.attestationObject ?? new ArrayBuffer(0)),
      transports,
    },
    clientExtensionResults: {},
  };
}

export function assertionToJSON(credential: BrowserCredential): Record<string, unknown> {
  const response = credential.response;
  return {
    id: credential.id,
    rawId: bytesToBase64url(credential.rawId),
    type: credential.type,
    authenticatorAttachment: credential.authenticatorAttachment ?? undefined,
    response: {
      clientDataJSON: bytesToBase64url(response.clientDataJSON),
      authenticatorData: bytesToBase64url(response.authenticatorData ?? new ArrayBuffer(0)),
      signature: bytesToBase64url(response.signature ?? new ArrayBuffer(0)),
      userHandle: response.userHandle ? bytesToBase64url(response.userHandle) : null,
    },
    clientExtensionResults: {},
  };
}

// ---------------------------------------------------------------------------
// Cuándo mostrar
// ---------------------------------------------------------------------------

type PasskeyWindow = {
  PublicKeyCredential?: unknown;
  isSecureContext?: boolean;
  navigator?: { credentials?: { create?: unknown; get?: unknown } };
};

export function passkeySupported(win: PasskeyWindow | null | undefined): boolean {
  if (!win || !win.PublicKeyCredential || win.isSecureContext === false) {
    return false;
  }
  const credentials = win.navigator?.credentials;
  return typeof credentials?.create === "function" && typeof credentials?.get === "function";
}

/** Botón «Entrar con huella o cara» en la pantalla de entrada. */
export function shouldShowPasskeyLogin(input: { featureOn: boolean; supported: boolean }): boolean {
  return input.featureOn && input.supported;
}

/**
 * Aviso «Activar huella o cara»: una sola vez, en el navegador, si todavía no
 * tiene passkey y no lo descartó en este equipo.
 */
export function shouldOfferPasskeyEnrollment(input: {
  featureOn: boolean;
  supported: boolean;
  installed: boolean;
  hasPasskey: boolean;
  dismissed: boolean;
}): boolean {
  return input.featureOn && input.supported && !input.installed && !input.hasPasskey && !input.dismissed;
}

export function promptDoneKey(userId: string): string {
  return PASSKEY_PROMPT_DISMISSED_PREFIX + userId;
}

export function readPromptDone(storage: Pick<Storage, "getItem"> | null | undefined, userId: string): boolean {
  try {
    return storage?.getItem(promptDoneKey(userId)) === "1";
  } catch {
    // Sin almacenamiento no se puede recordar: mejor no insistir.
    return true;
  }
}

export function markPromptDone(storage: Pick<Storage, "setItem"> | null | undefined, userId: string): void {
  try {
    storage?.setItem(promptDoneKey(userId), "1");
  } catch {
    // ignorar
  }
}

// ---------------------------------------------------------------------------
// Errores y textos
// ---------------------------------------------------------------------------

export type PasskeyErrorKey = "cancelled" | "unavailable" | "failed" | "network" | "unknownPasskey";

export function passkeyErrorKey(error: unknown): PasskeyErrorKey {
  if (error && typeof error === "object") {
    const name = (error as { name?: unknown }).name;
    if (name === "NotAllowedError" || name === "AbortError") {
      return "cancelled";
    }
    if (name === "InvalidStateError") {
      return "failed";
    }
    const code = (error as { code?: unknown }).code;
    if (code === "login_passkey_unavailable") {
      return "unavailable";
    }
    if (code === "unknown_passkey") {
      return "unknownPasskey";
    }
    if (code === "network") {
      return "network";
    }
  }
  return "failed";
}

export type PasskeyCopyKey =
  | "loginCta"
  | "loginBusy"
  | "or"
  | "enrollTitle"
  | "enrollBody"
  | "enrollCta"
  | "enrollBusy"
  | "enrollLater"
  | "enrollDone"
  | PasskeyErrorKey;

const es: Record<PasskeyCopyKey, string> = {
  loginCta: "Entrar con huella o cara",
  loginBusy: "Esperando tu huella o cara…",
  or: "o con tu correo",
  enrollTitle: "Entra más rápido la próxima vez",
  enrollBody: "Activa tu huella o cara y entra a Donexto sin esperar un código. Tu huella o cara nunca sale de este equipo.",
  enrollCta: "Activar huella o cara",
  enrollBusy: "Activando…",
  enrollLater: "Ahora no",
  enrollDone: "Listo. La próxima vez entra con tu huella o cara.",
  cancelled: "Se canceló. Puedes intentarlo otra vez o entrar con un código por correo.",
  unavailable: "Entrar con huella o cara no está disponible ahora. Entra con un código por correo.",
  failed: "No funcionó con tu huella o cara. Inténtalo otra vez o entra con un código por correo.",
  network: "Sin conexión con Donexto. Revisa tu internet e inténtalo otra vez.",
  unknownPasskey: "Esta huella o cara no está activada en Donexto. Entra con un código por correo y actívala.",
};

const en: Record<PasskeyCopyKey, string> = {
  loginCta: "Sign in with fingerprint or face",
  loginBusy: "Waiting for your fingerprint or face…",
  or: "or with your email",
  enrollTitle: "Sign in faster next time",
  enrollBody: "Turn on fingerprint or face and open Donexto without waiting for a code. Your fingerprint or face never leaves this device.",
  enrollCta: "Turn on fingerprint or face",
  enrollBusy: "Turning on…",
  enrollLater: "Not now",
  enrollDone: "Done. Next time, sign in with your fingerprint or face.",
  cancelled: "Cancelled. Try again or sign in with an email code.",
  unavailable: "Fingerprint or face sign-in is not available right now. Sign in with an email code.",
  failed: "Fingerprint or face did not work. Try again or sign in with an email code.",
  network: "No connection to Donexto. Check your internet and try again.",
  unknownPasskey: "This fingerprint or face is not set up in Donexto. Sign in with an email code and turn it on.",
};

const COPY: Partial<Record<AppLanguage, Record<PasskeyCopyKey, string>>> = { es, en };

export function passkeyText(language: AppLanguage | string | null | undefined, key: PasskeyCopyKey): string {
  const table = COPY[(language || "es") as AppLanguage] ?? es;
  return table[key] ?? es[key];
}

/** Respuesta de /auth/login/passkey/verify. */
export function interpretPasskeyLogin(
  ok: boolean,
  payload: unknown,
): { ok: true; accessToken: string; refreshToken: string } | { ok: false; key: PasskeyErrorKey } {
  const record = (payload && typeof payload === "object" ? payload : {}) as Record<string, unknown>;
  if (ok && typeof record.access_token === "string" && typeof record.refresh_token === "string") {
    return { ok: true, accessToken: record.access_token, refreshToken: record.refresh_token };
  }
  const detail = (record.detail && typeof record.detail === "object" ? record.detail : record) as Record<string, unknown>;
  return { ok: false, key: passkeyErrorKey({ code: detail.code }) };
}
