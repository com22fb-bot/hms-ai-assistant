"use client";

import { Fingerprint, LoaderCircle, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { buildApiUrl } from "@/lib/apiBase";
import { useLanguage } from "@/lib/i18n/LanguageProvider";
import {
  markPromptDone,
  passkeyErrorKey,
  passkeySupported,
  passkeyText,
  readPromptDone,
  shouldOfferPasskeyEnrollment,
  type PasskeyCopyKey,
} from "@/lib/passkey";
import { PasskeyFlowError, enrollPasskey, passkeyStatus } from "@/lib/passkeyClient";
import { LOGIN_FEATURES_PATH, isInstalledDisplay, refreshLoginFeatures } from "@/lib/sessionPersistence";
import { useModalClose } from "@/hooks/useModalClose";

/**
 * Aviso único «Activar huella o cara» (solo navegador). Si la persona toca
 * «Ahora no» o ya la activó, no vuelve a salir en este equipo.
 */
export function PasskeyEnrollPrompt({ userId }: { userId: string }) {
  const { language } = useLanguage();
  const T = (key: PasskeyCopyKey) => passkeyText(language, key);
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    let cancelled = false;
    const supported = passkeySupported(window);
    const installed = isInstalledDisplay(window);
    const dismissed = readPromptDone(window.localStorage, userId);
    if (!supported || installed || dismissed) {
      return;
    }
    void (async () => {
      try {
        const features = await refreshLoginFeatures(fetch, buildApiUrl(LOGIN_FEATURES_PATH), window.localStorage);
        if (!features.passkey) {
          return;
        }
        const status = await passkeyStatus();
        if (cancelled) {
          return;
        }
        const offer = shouldOfferPasskeyEnrollment({
          featureOn: status.enabled,
          supported,
          installed,
          hasPasskey: status.hasPasskey,
          dismissed,
        });
        if (!offer && status.hasPasskey) {
          markPromptDone(window.localStorage, userId);
        }
        setShow(offer);
      } catch {
        // Sin red o sin servidor: no se muestra; se intenta en la siguiente apertura.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [userId]);

  const passkeyRef = useRef<HTMLElement>(null);
  // DON-93: Escape o tocar fuera equivale a «Más tarde».
  useModalClose(later, { enabled: show, outsideRef: passkeyRef });

  if (!show) {
    return null;
  }

  function later() {
    markPromptDone(window.localStorage, userId);
    setShow(false);
  }

  async function activate() {
    if (busy) {
      return;
    }
    setBusy(true);
    setMessage(null);
    try {
      await enrollPasskey();
      markPromptDone(window.localStorage, userId);
      setMessage({ kind: "ok", text: T("enrollDone") });
      window.setTimeout(() => setShow(false), 4000);
    } catch (problem) {
      const key = problem instanceof PasskeyFlowError ? problem.key : passkeyErrorKey(problem);
      setMessage({ kind: "error", text: T(key === "unknownPasskey" ? "failed" : key) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <aside
      ref={passkeyRef}
      data-dx-outside=""
      className="dx-passkey-prompt"
      role="dialog"
      aria-live="polite"
      aria-label={T("enrollTitle")}
      style={{
        position: "fixed",
        left: "50%",
        bottom: "calc(16px + env(safe-area-inset-bottom, 0px))",
        transform: "translateX(-50%)",
        zIndex: 60,
        width: "min(440px, calc(100vw - 24px))",
        background: "#ffffff",
        color: "#102027",
        border: "1px solid #e6e1d6",
        borderRadius: 16,
        boxShadow: "0 12px 32px rgba(16, 32, 39, 0.18)",
        padding: "16px 16px 14px",
      }}
    >
      <button
        type="button"
        onClick={later}
        aria-label={T("enrollLater")}
        data-dx-close=""
        style={{ position: "absolute", top: 8, right: 8, minWidth: 44, minHeight: 44, background: "none", border: 0, padding: 6, cursor: "pointer", color: "#5c6b70" }}
      >
        <X size={18} aria-hidden />
      </button>
      <p style={{ margin: "0 28px 6px 0", fontWeight: 700, fontSize: 16, display: "flex", alignItems: "center", gap: 8 }}>
        <Fingerprint size={20} aria-hidden style={{ color: "#0b6e66" }} />
        {T("enrollTitle")}
      </p>
      <p style={{ margin: "0 0 12px", fontSize: 14, lineHeight: 1.4, color: "#24343a" }}>{T("enrollBody")}</p>
      {message ? (
        <p role="status" style={{ margin: "0 0 10px", fontSize: 14, color: message.kind === "ok" ? "#0b6e66" : "#b42318" }}>
          {message.text}
        </p>
      ) : null}
      {message?.kind === "ok" ? null : (
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button
            type="button"
            onClick={() => void activate()}
            disabled={busy}
            style={{
              flex: "1 1 auto",
              minHeight: 44,
              borderRadius: 12,
              border: 0,
              background: "#0b6e66",
              color: "#ffffff",
              fontWeight: 700,
              fontSize: 15,
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              gap: 8,
              cursor: busy ? "default" : "pointer",
            }}
          >
            {busy ? <LoaderCircle size={18} aria-hidden /> : <Fingerprint size={18} aria-hidden />}
            {busy ? T("enrollBusy") : T("enrollCta")}
          </button>
          <button
            type="button"
            onClick={later}
            disabled={busy}
            style={{ minHeight: 44, borderRadius: 12, border: "1px solid #cfd8d6", background: "#ffffff", color: "#24343a", fontSize: 15, padding: "0 16px", cursor: "pointer" }}
          >
            {T("enrollLater")}
          </button>
        </div>
      )}
    </aside>
  );
}
