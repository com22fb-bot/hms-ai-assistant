// 9.16: tarjeta «Bienvenido de nuevo» y aviso pausar/cancelar vs eliminar cuenta.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  ACCOUNT_DELETE_CONFIRM_PATH,
  ACCOUNT_RETURN_CHECK_PATH,
  ACCOUNT_RETURN_STATUS_PATH,
  ACCOUNT_RETURN_VERIFY_PATH,
  DELETE_CONFIRMATION_WORD,
  VAULT_COPY_EN,
  VAULT_COPY_ES,
  cleanReturnCode,
  deleteResultMessage,
  isCompleteCode,
  normalizeOutcome,
  outcomeMessage,
  shouldOfferReactivation,
  vaultCopy,
} from "./accountVault.ts";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");

test("textos en español exactos de simpl.ai", () => {
  assert.equal(VAULT_COPY_ES.title, "Bienvenido de nuevo");
  assert.equal(
    VAULT_COPY_ES.body,
    "Encontramos una conexión guardada para tu buzón. Confirma tu identidad con el código que enviamos a tu correo para intentar reactivarla.",
  );
  assert.equal(VAULT_COPY_ES.reactivated, "Tu conexión fue reactivada. No necesitas crear una nueva contraseña de aplicación.");
  assert.equal(
    VAULT_COPY_ES.reconnectionRequired,
    "La conexión guardada ya no es válida. Puedes reconectar tu buzón o usar el plan alternativo disponible.",
  );
  assert.equal(VAULT_COPY_ES.cancel, "Cancelar");
  assert.equal(VAULT_COPY_ES.deleteForever, "Eliminar definitivamente");
  assert.match(VAULT_COPY_ES.pauseExplainer, /conserva cifrada la llave de tu buzón/);
  assert.match(VAULT_COPY_ES.deleteExplainer, /borramos de forma permanente la credencial guardada/);
});

test("idioma: inglés para en-*, español para todo lo demás", () => {
  assert.equal(vaultCopy("en"), VAULT_COPY_EN);
  assert.equal(vaultCopy("en-US"), VAULT_COPY_EN);
  assert.equal(vaultCopy("es"), VAULT_COPY_ES);
  assert.equal(vaultCopy("fr"), VAULT_COPY_ES);
  assert.equal(vaultCopy(null), VAULT_COPY_ES);
  assert.deepEqual(Object.keys(VAULT_COPY_EN).sort(), Object.keys(VAULT_COPY_ES).sort());
});

test("código de 6 dígitos", () => {
  assert.equal(cleanReturnCode("123 456"), "123456");
  assert.equal(cleanReturnCode("12-34-56-78"), "123456");
  assert.equal(isCompleteCode("12345"), false);
  assert.equal(isCompleteCode(" 123456 "), true);
});

test("la tarjeta solo aparece con historial y sin buzón activo", () => {
  assert.equal(shouldOfferReactivation(null), false);
  assert.equal(shouldOfferReactivation({ status: "ok", has_history: false, mailbox_active: false, offer_reactivation: false }), false);
  assert.equal(shouldOfferReactivation({ status: "ok", has_history: true, mailbox_active: true, offer_reactivation: false }), false);
  assert.equal(shouldOfferReactivation({ status: "ok", has_history: true, mailbox_active: false, offer_reactivation: true }), true);
});

test("resultados: cualquier cosa rara cae en reconexión, nunca en éxito", () => {
  assert.equal(normalizeOutcome("reactivated"), "reactivated");
  assert.equal(normalizeOutcome("no_history"), "no_history");
  assert.equal(normalizeOutcome("error"), "reconnection_required");
  assert.equal(normalizeOutcome(undefined), "reconnection_required");
  assert.equal(outcomeMessage("reactivated", VAULT_COPY_ES), VAULT_COPY_ES.reactivated);
  assert.equal(outcomeMessage("reconnection_required", VAULT_COPY_ES), VAULT_COPY_ES.reconnectionRequired);
  assert.equal(deleteResultMessage({ account_deleted: true }, VAULT_COPY_ES), VAULT_COPY_ES.deletedAccount);
  assert.equal(deleteResultMessage({ account_deleted: false }, VAULT_COPY_ES), VAULT_COPY_ES.deletedVault);
});

test("rutas del backend y palabra de confirmación", () => {
  assert.equal(ACCOUNT_RETURN_STATUS_PATH, "/api/hms/account/return/status");
  assert.equal(ACCOUNT_RETURN_CHECK_PATH, "/api/hms/account/return/check");
  assert.equal(ACCOUNT_RETURN_VERIFY_PATH, "/api/hms/account/return/verify");
  assert.equal(ACCOUNT_DELETE_CONFIRM_PATH, "/api/hms/account/delete/confirm");
  assert.equal(DELETE_CONFIRMATION_WORD, "ELIMINAR");
});

test("los componentes nuevos no definen colores propios: solo clases y variables del tema", () => {
  for (const file of ["../components/nucleo/ReturningMailboxCard.tsx", "../components/nucleo/AccountDeletionNotice.tsx"]) {
    const src = read(file);
    const colors = src.match(/#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(|color:\s*"(?!var\()/g) ?? [];
    assert.deepEqual(colors, [], file);
    assert.doesNotMatch(src, /data-theme|className="[^"]*theme/, file);
  }
});

test("nunca se muestra ni se envía una credencial desde el cliente", () => {
  const client = read("./accountVaultClient.ts");
  assert.doesNotMatch(client, /app_password|access_token|credential/i);
  const card = read("../components/nucleo/ReturningMailboxCard.tsx");
  assert.doesNotMatch(card, /app_password|access_token|credential_/i);
});

test("Ajustes muestra la tarjeta en Correo y el aviso en Privacidad", () => {
  const settings = read("../components/nucleo/SettingsView.tsx");
  assert.match(settings, /props\.tab === "mail" \? \(\s*<ReturningMailboxCard/);
  assert.match(settings, /props\.tab === "privacy" \? \(\s*<AccountDeletionNotice/);
});
