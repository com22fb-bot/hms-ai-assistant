// 9.16: llamadas al backend (con la sesión Donexto). Nunca envían ni reciben credenciales.
import { hmsJson } from "@/lib/hmsApi";
import {
  ACCOUNT_DELETE_CONFIRM_PATH,
  ACCOUNT_RETURN_CHECK_PATH,
  ACCOUNT_RETURN_STATUS_PATH,
  ACCOUNT_RETURN_VERIFY_PATH,
  DELETE_CONFIRMATION_WORD,
  cleanReturnCode,
  normalizeOutcome,
  type ReturnOutcome,
  type ReturnStatus,
} from "@/lib/accountVault";

const JSON_HEADERS = { "Content-Type": "application/json" };

export function loadReturnStatus(): Promise<ReturnStatus> {
  return hmsJson<ReturnStatus>(ACCOUNT_RETURN_STATUS_PATH, { cache: "no-store" });
}

export async function requestReturnCode(): Promise<void> {
  await hmsJson<{ status: string }>(ACCOUNT_RETURN_CHECK_PATH, { method: "POST", headers: JSON_HEADERS, body: "{}" });
}

export async function verifyReturnCode(code: string): Promise<ReturnOutcome> {
  const result = await hmsJson<{ status: string }>(ACCOUNT_RETURN_VERIFY_PATH, {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify({ code: cleanReturnCode(code) }),
  });
  return normalizeOutcome(result?.status);
}

export function confirmAccountDeletion(): Promise<{ status: string; account_deleted?: boolean }> {
  return hmsJson(ACCOUNT_DELETE_CONFIRM_PATH, {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify({ confirmation: DELETE_CONFIRMATION_WORD }),
  });
}
