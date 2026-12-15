import assert from "node:assert/strict";
import { test } from "node:test";

import {
  cleanEmailCode,
  emailCodeErrorKey,
  emailCodeText,
  interpretVerifyResponse,
  isCompleteEmailCode,
  offersEmailCode,
  type EmailCodeCopyKey,
} from "./emailCodeLogin.ts";

const LANGS = ["es", "en", "fr", "it", "pt"] as const;

test("only accounts flagged by resolve get the code screen", () => {
  assert.equal(offersEmailCode({ email_code_available: true }), true);
  assert.equal(offersEmailCode({ email_code_available: false }), false);
  assert.equal(offersEmailCode({ email_code_available: "true" }), false);
  assert.equal(offersEmailCode({}), false);
  assert.equal(offersEmailCode(null), false);
});

test("code input keeps only six digits", () => {
  assert.equal(cleanEmailCode("123 456"), "123456");
  assert.equal(cleanEmailCode("12-34-56-78"), "123456");
  assert.equal(cleanEmailCode("abc"), "");
  assert.equal(isCompleteEmailCode("12345"), false);
  assert.equal(isCompleteEmailCode(" 123456 "), true);
});

test("verify response opens a session only with both tokens", () => {
  const ok = interpretVerifyResponse(true, 200, { access_token: "a", refresh_token: "r" });
  assert.deepEqual(ok, { kind: "session", session: { accessToken: "a", refreshToken: "r" } });
  assert.deepEqual(interpretVerifyResponse(true, 200, { access_token: "a" }), {
    kind: "error",
    code: "login_code_session_failed",
  });
});

test("backend error codes map to translated messages", () => {
  assert.equal(emailCodeErrorKey({ detail: { code: "too_many_attempts" } }, 429), "too_many_attempts");
  assert.equal(emailCodeErrorKey({ detail: { code: "expired" } }, 400), "expired");
  assert.equal(emailCodeErrorKey({}, 429), "rate_limited");
  assert.equal(emailCodeErrorKey({}, 503), "login_code_unavailable");
  assert.equal(emailCodeErrorKey({ detail: { code: "raro" } }, 400), "bad_code");
  assert.deepEqual(interpretVerifyResponse(false, 400, { detail: { code: "bad_code" } }), {
    kind: "error",
    code: "bad_code",
  });
});

test("every language has every text and no raw keys", () => {
  const keys: EmailCodeCopyKey[] = [
    "title", "intro", "send", "sending", "sent", "codeLabel", "enter", "entering", "resend",
    "resendIn", "changeEmail", "privacy", "bad_code", "expired", "too_many_attempts",
    "rate_limited", "login_code_unavailable", "login_code_session_failed", "network",
  ];
  for (const lang of LANGS) {
    for (const key of keys) {
      const text = emailCodeText(lang, key, { s: 42 });
      assert.ok(text.length > 0, `${lang}:${key}`);
      assert.notEqual(text, key);
      assert.ok(!text.includes("{s}"), `${lang}:${key}`);
    }
  }
  assert.equal(emailCodeText("es", "send"), "Enviarme un código");
  assert.match(emailCodeText("es", "resendIn", { s: 30 }), /30 s/);
  assert.match(emailCodeText("es", "privacy"), /10 minutos/);
});

test("generic sent message does not reveal whether the account exists", () => {
  for (const lang of LANGS) {
    const sent = emailCodeText(lang, "sent");
    assert.ok(/^(Si|If|Se)\b/.test(sent), `${lang} must be conditional: ${sent}`);
  }
});

test("la pantalla «Entra con un código» no ofrece volver a conectar el buzón", async () => {
  const { readFileSync } = await import("node:fs");
  const form = readFileSync(new URL("../components/auth/EmailCodeLoginForm.tsx", import.meta.url), "utf8");
  const screen = readFileSync(new URL("../components/auth/LoginScreen.tsx", import.meta.url), "utf8");
  assert.doesNotMatch(form, /useMailbox|onUseMailbox/);
  assert.doesNotMatch(screen, /connectMailboxInstead|onUseMailbox|codePayload/);
  // Sigue existiendo «Usar otro correo» y el envío del código.
  assert.match(form, /T\("changeEmail"\)/);
  assert.match(form, /T\("send"\)/);
  for (const lang of LANGS) {
    assert.doesNotMatch(
      emailCodeText(lang, "login_code_unavailable"),
      /conectar|connect|reconnect|ricolleg|caixa de novo|boîte/i,
      lang,
    );
  }
});
