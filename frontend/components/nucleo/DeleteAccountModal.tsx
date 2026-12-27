"use client";

// Eliminación autogestionada de cuenta en dos pasos (Apple 5.1.1(v) y Google Play).
// Usa exclusivamente variables del tema actual (sin colores hardcodeados).
import { useState } from "react";
import { AlertTriangle, Trash2 } from "lucide-react";

import { hmsJson } from "@/lib/hmsApi";
import {
  SELF_DELETE_ACCOUNT_PATH,
  isValidDeleteConfirmation,
  paqueteFCopy,
} from "@/lib/nucleo/paqueteF";
import { useModalClose } from "@/hooks/useModalClose";
import { ModalCloseButton } from "@/components/ModalCloseButton";

export function DeleteAccountSection(props: {
  language: string;
  onDeleted: () => void;
}) {
  const copy = paqueteFCopy(props.language);
  const [step, setStep] = useState<"closed" | "warn" | "confirm">("closed");
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const close = () => {
    if (busy) return;
    setStep("closed");
    setConfirmation("");
    setError(null);
  };
  // DON-93: mientras se borra (busy) no se cierra, para no dejar la operación a medias.
  const { backdropProps } = useModalClose(close, { enabled: step !== "closed" && !busy });

  const submit = async () => {
    if (!isValidDeleteConfirmation(confirmation) || busy) return;
    setBusy(true);
    setError(null);
    try {
      await hmsJson<{ status: string; account_deleted?: boolean }>(SELF_DELETE_ACCOUNT_PATH, {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirmation: confirmation.trim().toUpperCase() }),
      });
      setStep("closed");
      props.onDeleted();
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : copy.deleteGenericError);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="set-row" data-help-key="delete-account-self">
        <span className="ic"><Trash2 className="i" /></span>
        <div>
          <div className="t">{copy.deleteRowTitle}</div>
          <div className="d">{copy.deleteRowDesc}</div>
        </div>
        <button
          type="button"
          className="btn sm"
          onClick={() => setStep("warn")}
        >
          <Trash2 className="i sm" aria-hidden />
          {copy.deleteBtn}
        </button>
      </div>

      {step !== "closed" ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="nx-delete-acc-title"
          {...backdropProps}
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 90,
            display: "grid",
            placeItems: "center",
            padding: 16,
            background: "rgba(0, 0, 0, 0.55)",
          }}
        >
          <div
            className="card set-card"
            style={{
              width: "min(480px, 100%)",
              padding: 20,
              display: "flex",
              flexDirection: "column",
              gap: 14,
              position: "relative",
            }}
          >
            <ModalCloseButton onClose={close} label={copy.deleteCancel} disabled={busy} />
            <div style={{ display: "flex", alignItems: "center", gap: 10, paddingRight: 48 }}>
              <AlertTriangle className="i" aria-hidden />
              <h3 id="nx-delete-acc-title" style={{ margin: 0 }}>{copy.deleteStep1Title}</h3>
            </div>
            <p style={{ margin: 0, color: "var(--text-2)", lineHeight: 1.5 }}>
              {copy.deleteStep1Body}
            </p>

            {step === "confirm" ? (
              <div className="field" style={{ padding: 0 }}>
                <label htmlFor="nx-delete-confirm-input">{copy.deleteStep2Prompt}</label>
                <input
                  id="nx-delete-confirm-input"
                  value={confirmation}
                  placeholder={copy.deletePlaceholder}
                  onChange={(e) => setConfirmation(e.target.value)}
                  disabled={busy}
                  autoComplete="off"
                />
              </div>
            ) : null}

            {error ? (
              <p className="error-line" role="alert" style={{ margin: 0 }}>{error}</p>
            ) : null}

            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, flexWrap: "wrap" }}>
              <button type="button" className="btn sm" onClick={close} disabled={busy}>
                {copy.deleteCancel}
              </button>
              {step === "warn" ? (
                <button
                  type="button"
                  className="btn primary sm"
                  onClick={() => setStep("confirm")}
                >
                  {copy.deleteContinue}
                </button>
              ) : (
                <button
                  type="button"
                  className="btn primary sm"
                  disabled={!isValidDeleteConfirmation(confirmation) || busy}
                  onClick={() => void submit()}
                >
                  {busy ? copy.deleteBusy : copy.deleteConfirmBtn}
                </button>
              )}
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
