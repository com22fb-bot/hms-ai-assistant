/** Llamadas del navegador para la huella o cara (passkey). */
import { buildApiUrl } from "@/lib/apiBase";
import { hmsJson } from "@/lib/hmsApi";
import {
  PASSKEY_LOGIN_OPTIONS_PATH,
  PASSKEY_LOGIN_VERIFY_PATH,
  PASSKEY_REGISTER_OPTIONS_PATH,
  PASSKEY_REGISTER_VERIFY_PATH,
  PASSKEY_STATUS_PATH,
  assertionToJSON,
  interpretPasskeyLogin,
  registrationToJSON,
  toCreationOptions,
  toRequestOptions,
  type PasskeyErrorKey,
} from "@/lib/passkey";
import { isBrowserNetworkError, postPublicHms } from "@/lib/publicHms";

type OptionsPayload = { challenge_id?: string; options?: Record<string, unknown> };

export class PasskeyFlowError extends Error {
  key: PasskeyErrorKey;
  constructor(key: PasskeyErrorKey) {
    super(key);
    this.key = key;
  }
}

/** Entrar con huella o cara. Devuelve los tokens de la sesión Supabase. */
export async function loginWithPasskey(): Promise<{ accessToken: string; refreshToken: string }> {
  let start: { ok: boolean; status: number; payload: unknown };
  try {
    start = await postPublicHms(PASSKEY_LOGIN_OPTIONS_PATH, {});
  } catch (error) {
    throw new PasskeyFlowError(isBrowserNetworkError(error) ? "network" : "failed");
  }
  const options = start.payload as OptionsPayload;
  if (!start.ok || !options.challenge_id || !options.options) {
    throw new PasskeyFlowError(start.status === 503 ? "unavailable" : "failed");
  }
  const credential = await navigator.credentials.get({ publicKey: toRequestOptions(options.options) });
  if (!credential) {
    throw new PasskeyFlowError("cancelled");
  }
  let verified: { ok: boolean; status: number; payload: unknown };
  try {
    verified = await postPublicHms(PASSKEY_LOGIN_VERIFY_PATH, {
      challenge_id: options.challenge_id,
      credential: assertionToJSON(credential as unknown as Parameters<typeof assertionToJSON>[0]),
    });
  } catch (error) {
    throw new PasskeyFlowError(isBrowserNetworkError(error) ? "network" : "failed");
  }
  const outcome = interpretPasskeyLogin(verified.ok, verified.payload);
  if (!outcome.ok) {
    throw new PasskeyFlowError(outcome.key);
  }
  return { accessToken: outcome.accessToken, refreshToken: outcome.refreshToken };
}

export async function passkeyStatus(): Promise<{ enabled: boolean; hasPasskey: boolean }> {
  const payload = await hmsJson<{ enabled?: boolean; has_passkey?: boolean }>(buildApiUrl(PASSKEY_STATUS_PATH));
  return { enabled: Boolean(payload?.enabled), hasPasskey: Boolean(payload?.has_passkey) };
}

/** Activar huella o cara (con sesión). */
export async function enrollPasskey(): Promise<void> {
  const start = await hmsJson<OptionsPayload>(buildApiUrl(PASSKEY_REGISTER_OPTIONS_PATH), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });
  if (!start?.challenge_id || !start.options) {
    throw new PasskeyFlowError("unavailable");
  }
  const credential = await navigator.credentials.create({ publicKey: toCreationOptions(start.options) });
  if (!credential) {
    throw new PasskeyFlowError("cancelled");
  }
  await hmsJson(buildApiUrl(PASSKEY_REGISTER_VERIFY_PATH), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      challenge_id: start.challenge_id,
      credential: registrationToJSON(credential as unknown as Parameters<typeof registrationToJSON>[0]),
    }),
  });
}
