"use client";

import { KeyRound, LoaderCircle } from "lucide-react";
import { FormEvent, useEffect, useRef, useState } from "react";

import {
  EMAIL_CODE_LENGTH,
  EMAIL_CODE_REQUEST_PATH,
  EMAIL_CODE_RESEND_SECONDS,
  EMAIL_CODE_VERIFY_PATH,
  cleanEmailCode,
  emailCodeErrorKey,
  emailCodeText,
  interpretVerifyResponse,
  isCompleteEmailCode,
  type EmailCodeCopyKey,
} from "@/lib/emailCodeLogin";
import { useLanguage } from "@/lib/i18n/LanguageProvider";
import { isBrowserNetworkError, postPublicHms } from "@/lib/publicHms";

type EmailCodeLoginFormProps = {
  email: string;
  onSession: (accessToken: string, refreshToken: string) => Promise<void>;
  onUseMailbox: () => void;
  onChangeEmail: () => void;
};

/**
 * Cuenta existente con buzón conectado: entrar con un código de 6 dígitos.
 * No pide la contraseña de app ni reconecta el buzón.
 */
export function EmailCodeLoginForm({
  email,
  onSession,
  onUseMailbox,
  onChangeEmail,
}: EmailCodeLoginFormProps) {
  const { language } = useLanguage();
  const T = (key: EmailCodeCopyKey, vars?: Record<string, string | number>) =>
    emailCodeText(language, key, vars);
  const [sent, setSent] = useState(false);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [cooldown, setCooldown] = useState(0);
  const codeRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (cooldown <= 0) {
      return;
    }
    const timer = window.setTimeout(() => setCooldown((value) => value - 1), 1000);
    return () => window.clearTimeout(timer);
  }, [cooldown]);

  async function sendCode() {
    if (busy || cooldown > 0) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const resolved = await postPublicHms(EMAIL_CODE_REQUEST_PATH, {
        email,
        lang: language,
      });
      if (!resolved.ok) {
        setError(T(emailCodeErrorKey(resolved.payload, resolved.status)));
        setBusy(false);
        return;
      }
      setSent(true);
      setCode("");
      setNotice(T("sent"));
      setCooldown(EMAIL_CODE_RESEND_SECONDS);
      setBusy(false);
      window.requestAnimationFrame(() => codeRef.current?.focus());
    } catch (requestError) {
      setError(T(isBrowserNetworkError(requestError) ? "network" : "login_code_unavailable"));
      setBusy(false);
    }
  }

  async function verify(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) {
      return;
    }
    if (!sent) {
      await sendCode();
      return;
    }
    if (!isCompleteEmailCode(code)) {
      setError(T("bad_code"));
      codeRef.current?.focus();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const resolved = await postPublicHms(EMAIL_CODE_VERIFY_PATH, {
        email,
        code: cleanEmailCode(code),
      });
      const outcome = interpretVerifyResponse(resolved.ok, resolved.status, resolved.payload);
      if (outcome.kind === "error") {
        setError(T(outcome.code));
        if (outcome.code === "too_many_attempts") {
          setCode("");
        }
        setBusy(false);
        return;
      }
      await onSession(outcome.session.accessToken, outcome.session.refreshToken);
    } catch (requestError) {
      setError(T(isBrowserNetworkError(requestError) ? "network" : "login_code_session_failed"));
      setBusy(false);
    }
  }

  return (
    <form
      className="dx-login__form dx-email-code"
      onSubmit={(event) => {
        void verify(event);
      }}
      noValidate
    >
      <p className="dx-login__confirm-email">{email}</p>
      <p className="dx-login__note">{T("intro")}</p>

      {error ? (
        <div className="dx-login__alert is-error" role="alert">
          <span>{error}</span>
        </div>
      ) : null}
      {notice && !error ? (
        <div className="dx-login__alert is-ok" role="status">
          <span>{notice}</span>
        </div>
      ) : null}

      {sent ? (
        <label className="dx-login__field">
          <span>{T("codeLabel")}</span>
          <div className="dx-login__control">
            <KeyRound size={18} aria-hidden />
            <input
              ref={codeRef}
              type="text"
              name="one-time-code"
              value={code}
              inputMode="numeric"
              autoComplete="one-time-code"
              pattern="[0-9]*"
              maxLength={EMAIL_CODE_LENGTH + 2}
              placeholder={T("codePlaceholder")}
              disabled={busy}
              onChange={(event) => setCode(cleanEmailCode(event.target.value))}
            />
          </div>
        </label>
      ) : null}

      <div className="dx-login__actions">
        <button type="submit" className="dx-login__submit" disabled={busy}>
          {busy ? (
            <>
              <LoaderCircle className="dx-login__spin" size={18} />
              {sent ? T("entering") : T("sending")}
            </>
          ) : sent ? (
            T("enter")
          ) : (
            T("send")
          )}
        </button>
        {sent ? (
          <button
            type="button"
            className="dx-login__secondary"
            disabled={busy || cooldown > 0}
            onClick={() => {
              void sendCode();
            }}
          >
            {cooldown > 0 ? T("resendIn", { s: cooldown }) : T("resend")}
          </button>
        ) : null}
        <button type="button" className="dx-login__later" disabled={busy} onClick={onUseMailbox}>
          {T("useMailbox")}
        </button>
        <button type="button" className="dx-login__later" disabled={busy} onClick={onChangeEmail}>
          {T("changeEmail")}
        </button>
      </div>
      <p className="dx-login__note">{T("privacy")}</p>
    </form>
  );
}
