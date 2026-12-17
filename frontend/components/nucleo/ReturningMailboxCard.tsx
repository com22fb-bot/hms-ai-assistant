"use client";

// 9.16 «Bienvenido de nuevo»: reactiva el buzón guardado tras confirmar el
// código de 6 dígitos. Solo usa clases y variables del tema actual.
import { useEffect, useState } from "react";
import { KeyRound } from "lucide-react";

import {
  cleanReturnCode,
  isCompleteCode,
  outcomeMessage,
  shouldOfferReactivation,
  vaultCopy,
  type ReturnOutcome,
} from "@/lib/accountVault";
import { loadReturnStatus, requestReturnCode, verifyReturnCode } from "@/lib/accountVaultClient";

type Step = "hidden" | "offer" | "code" | "done";

export function ReturningMailboxCard(props: {
  language: string;
  onReactivated?: () => void;
  onReconnect?: () => void;
}) {
  const copy = vaultCopy(props.language);
  const [step, setStep] = useState<Step>("hidden");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ text: string; error: boolean } | null>(null);
  const [outcome, setOutcome] = useState<ReturnOutcome | null>(null);

  useEffect(() => {
    let alive = true;
    loadReturnStatus()
      .then((status) => {
        if (alive && shouldOfferReactivation(status)) setStep("offer");
      })
      .catch(() => {
        // Sin bóveda o sin sesión: la tarjeta simplemente no aparece.
      });
    return () => {
      alive = false;
    };
  }, []);

  if (step === "hidden") return null;

  const sendCode = async () => {
    setBusy(true);
    setNote(null);
    try {
      await requestReturnCode();
      setStep("code");
      setNote({ text: copy.codeHint, error: false });
    } catch (error) {
      setNote({ text: error instanceof Error && error.message ? error.message : copy.genericError, error: true });
    } finally {
      setBusy(false);
    }
  };

  const verify = async () => {
    if (!isCompleteCode(code)) return;
    setBusy(true);
    setNote(null);
    try {
      const result = await verifyReturnCode(code);
      setOutcome(result);
      setStep("done");
      setNote({ text: outcomeMessage(result, copy), error: result !== "reactivated" });
      if (result === "reactivated") props.onReactivated?.();
    } catch (error) {
      setNote({ text: error instanceof Error && error.message ? error.message : copy.genericError, error: true });
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card set-card" data-help-key="returning-mailbox" aria-live="polite">
      <div className="card-h"><h3><KeyRound className="i" />{copy.title}</h3></div>
      {step !== "done" ? (
        <p style={{ padding: "0 20px 12px", color: "var(--text-2)", lineHeight: 1.5 }}>{copy.body}</p>
      ) : null}
      {step === "code" ? (
        <div className="field">
          <label htmlFor="nx-return-code">{copy.codeLabel}</label>
          <input
            id="nx-return-code"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={7}
            value={code}
            onChange={(event) => setCode(cleanReturnCode(event.target.value))}
          />
        </div>
      ) : null}
      {note ? (
        <p className={note.error ? "set-sync-note is-error" : "set-sync-note"} role={note.error ? "alert" : "status"} style={{ padding: "0 20px 12px", marginTop: 0 }}>{note.text}</p>
      ) : null}
      <div className="onboard-actions" style={{ padding: "0 20px 16px" }}>
        {step === "offer" ? (
          <button type="button" className="btn primary sm" disabled={busy} aria-busy={busy || undefined} onClick={sendCode}>{busy ? copy.sending : copy.sendCode}</button>
        ) : null}
        {step === "code" ? (
          <>
            <button type="button" className="btn primary sm" disabled={busy || !isCompleteCode(code)} aria-busy={busy || undefined} onClick={verify}>{busy ? copy.verifying : copy.verify}</button>
            <button type="button" className="btn sm" disabled={busy} onClick={sendCode}>{copy.sendCode}</button>
          </>
        ) : null}
        {step === "done" && outcome !== "reactivated" && props.onReconnect ? (
          <button type="button" className="btn primary sm" onClick={props.onReconnect}>{copy.reconnect}</button>
        ) : null}
      </div>
    </section>
  );
}
