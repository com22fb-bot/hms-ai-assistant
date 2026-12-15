"use client";

import { Fingerprint, LoaderCircle } from "lucide-react";
import { useEffect, useState } from "react";

import { useLanguage } from "@/lib/i18n/LanguageProvider";
import { passkeyErrorKey, passkeySupported, passkeyText, shouldShowPasskeyLogin, type PasskeyCopyKey } from "@/lib/passkey";
import { PasskeyFlowError, loginWithPasskey } from "@/lib/passkeyClient";
import { buildApiUrl } from "@/lib/apiBase";
import { LOGIN_FEATURES_PATH, refreshLoginFeatures } from "@/lib/sessionPersistence";

type PasskeyLoginButtonProps = {
  onSession: (accessToken: string, refreshToken: string) => Promise<void>;
};

/**
 * «Entrar con huella o cara» (passkey). Solo aparece si el navegador lo
 * soporta y el interruptor LOGIN_PASSKEY_ENABLED está encendido en el servidor.
 */
export function PasskeyLoginButton({ onSession }: PasskeyLoginButtonProps) {
  const { language } = useLanguage();
  const T = (key: PasskeyCopyKey) => passkeyText(language, key);
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const supported = passkeySupported(window);
    if (!supported) {
      return;
    }
    // Sin red, refreshLoginFeatures devuelve lo guardado de la última vez.
    void refreshLoginFeatures(fetch, buildApiUrl(LOGIN_FEATURES_PATH), window.localStorage).then((features) => {
      if (!cancelled) {
        setVisible(shouldShowPasskeyLogin({ featureOn: features.passkey, supported }));
      }
    });
    return () => {
      cancelled = true;
    };
  }, []);

  if (!visible) {
    return null;
  }

  async function enter() {
    if (busy) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const tokens = await loginWithPasskey();
      await onSession(tokens.accessToken, tokens.refreshToken);
    } catch (problem) {
      const key = problem instanceof PasskeyFlowError ? problem.key : passkeyErrorKey(problem);
      setError(T(key));
      setBusy(false);
    }
  }

  return (
    <div className="dx-login__passkey">
      {error ? (
        <div className="dx-login__alert is-error" role="alert">
          {error}
        </div>
      ) : null}
      <button type="button" className="dx-login__secondary" disabled={busy} onClick={() => void enter()}>
        {busy ? <LoaderCircle className="dx-login__spin" size={18} aria-hidden /> : <Fingerprint size={18} aria-hidden />}
        <span>{busy ? T("loginBusy") : T("loginCta")}</span>
      </button>
      <p className="dx-login__note">{T("or")}</p>
    </div>
  );
}
