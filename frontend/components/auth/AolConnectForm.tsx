"use client";

import { LoaderCircle } from "lucide-react";
import { FormEvent, useState } from "react";

import { useLanguage } from "@/lib/i18n/LanguageProvider";
import {
  AOL_ACCOUNT_SECURITY_URL,
  aolSteps,
  aolText,
} from "@/lib/i18n/aolConnect";

type AolConnectFormProps = {
  email: string;
  emailLocked?: boolean;
  busy?: boolean;
  error?: string | null;
  variant?: "login" | "modal";
  onSubmit: (email: string, appPassword: string) => Promise<void>;
  onBack?: () => void;
};

export function AolConnectForm({
  email,
  emailLocked = false,
  busy = false,
  error,
  variant = "modal",
  onSubmit,
  onBack,
}: AolConnectFormProps) {
  const { language } = useLanguage();
  const [draftEmail, setDraftEmail] = useState(email);
  const [appPassword, setAppPassword] = useState("");
  const [showSecret, setShowSecret] = useState(false);
  const steps = aolSteps(language);
  const shownEmail = emailLocked ? email : draftEmail;
  const login = variant === "login";

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) {
      return;
    }
    try {
      await onSubmit(shownEmail.trim().toLowerCase(), appPassword);
      setAppPassword("");
    } catch {
      // The parent surfaces the message. Keep the app password so the user can retry.
    }
  }

  return (
    <form
      className={login ? "dx-login__form dx-icloud" : "dx-connect-form dx-icloud"}
      onSubmit={(event) => {
        void handleSubmit(event);
      }}
    >
      <p className={login ? "dx-login__note" : "dx-connect-hint"}>
        {aolText(language, "intro")}
      </p>
      <a
        className={
          login
            ? "dx-login__secondary dx-mail-open"
            : "dx-connect-btn dx-connect-btn--secondary dx-mail-open"
        }
        href={AOL_ACCOUNT_SECURITY_URL}
        target="_blank"
        rel="noopener noreferrer"
      >
        {aolText(language, "openAol")}
      </a>
      <p className={login ? "dx-login__note" : "dx-connect-hint"}>
        {aolText(language, "openHint")}
      </p>
      <ol className="dx-icloud-steps">
        {steps.map((step) => (
          <li key={step}>{step}</li>
        ))}
      </ol>
      <label className={login ? "dx-login__field" : undefined}>
        <span>{aolText(language, "emailLabel")}</span>
        {login ? (
          <div className="dx-login__control">
            <input
              type="email"
              name="aol-email"
              value={shownEmail}
              autoComplete="username"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              readOnly={emailLocked}
              disabled={busy || emailLocked}
              onChange={(event) => setDraftEmail(event.target.value)}
            />
          </div>
        ) : (
          <input
            type="email"
            name="aol-email"
            value={shownEmail}
            autoComplete="username"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            readOnly={emailLocked}
            disabled={busy || emailLocked}
            onChange={(event) => setDraftEmail(event.target.value)}
          />
        )}
      </label>
      <label className={login ? "dx-login__field" : undefined}>
        <span>{aolText(language, "passwordLabel")}</span>
        {login ? (
          <div className="dx-login__control">
            <input
              type={showSecret ? "text" : "password"}
              name="aol-app-password"
              value={appPassword}
              autoComplete="off"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              placeholder={aolText(language, "passwordPlaceholder")}
              disabled={busy}
              onChange={(event) => setAppPassword(event.target.value)}
            />
            <button
              type="button"
              className="dx-icloud-reveal"
              onClick={() => setShowSecret((current) => !current)}
            >
              {aolText(language, showSecret ? "hidePassword" : "showPassword")}
            </button>
          </div>
        ) : (
          <span className="dx-icloud-secret">
            <input
              type={showSecret ? "text" : "password"}
              name="aol-app-password"
              value={appPassword}
              autoComplete="off"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              placeholder={aolText(language, "passwordPlaceholder")}
              disabled={busy}
              onChange={(event) => setAppPassword(event.target.value)}
            />
            <button
              type="button"
              className="dx-icloud-reveal"
              onClick={() => setShowSecret((current) => !current)}
            >
              {aolText(language, showSecret ? "hidePassword" : "showPassword")}
            </button>
          </span>
        )}
      </label>
      <p className={login ? "dx-login__note" : "dx-connect-hint"}>
        {aolText(language, "privacy")}
      </p>
      {error ? (
        <div className={login ? "dx-login__alert is-error" : "dx-connect-error"} role="alert">
          {error}
        </div>
      ) : null}
      <button
        type="submit"
        className={login ? "dx-login__submit" : "dx-connect-btn dx-connect-btn--primary"}
        disabled={busy || !shownEmail.trim() || appPassword.trim().length < 8}
      >
        {busy ? (
          <>
            <LoaderCircle size={18} className="app-spin" />
            {aolText(language, "submitting")}
          </>
        ) : (
          aolText(language, "submit")
        )}
      </button>
      {onBack ? (
        <button type="button" className="dx-connect-back" disabled={busy} onClick={onBack}>
          {aolText(language, "back")}
        </button>
      ) : null}
    </form>
  );
}
