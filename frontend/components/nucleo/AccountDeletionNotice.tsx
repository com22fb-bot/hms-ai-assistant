"use client";

// 9.16 Aviso claro: pausar/cancelar conserva la llave cifrada del buzón;
// eliminar la cuenta la borra para siempre (Apple 5.1.1(v), Google Play).
// Solo usa clases y variables del tema actual.
import { useState } from "react";
import { Pause, Trash2 } from "lucide-react";

import { deleteResultMessage, vaultCopy } from "@/lib/accountVault";
import { confirmAccountDeletion } from "@/lib/accountVaultClient";

export function AccountDeletionNotice(props: { language: string; onDeleted?: (accountDeleted: boolean) => void }) {
  const copy = vaultCopy(props.language);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ text: string; error: boolean } | null>(null);

  const confirm = async () => {
    setBusy(true);
    setNote(null);
    try {
      const result = await confirmAccountDeletion();
      setConfirming(false);
      setNote({ text: deleteResultMessage(result, copy), error: false });
      props.onDeleted?.(Boolean(result?.account_deleted));
    } catch (error) {
      setNote({ text: error instanceof Error && error.message ? error.message : copy.genericError, error: true });
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card set-card" data-help-key="delete-account">
      <div className="card-h"><h3><Trash2 className="i" />{copy.deleteTitle}</h3></div>
      <div className="set-row">
        <span className="ic"><Pause className="i" /></span>
        <div><div className="d">{copy.pauseExplainer}</div></div>
      </div>
      <div className="set-row">
        <span className="ic"><Trash2 className="i" /></span>
        <div><div className="d">{copy.deleteExplainer}</div></div>
      </div>
      {confirming ? (
        <p role="alert" style={{ padding: "0 20px 12px", color: "var(--text-2)", lineHeight: 1.5 }}>{copy.deleteConfirmQuestion}</p>
      ) : null}
      {note ? (
        <p className={note.error ? "set-sync-note is-error" : "set-sync-note"} role={note.error ? "alert" : "status"} style={{ padding: "0 20px 12px", marginTop: 0 }}>{note.text}</p>
      ) : null}
      <div className="onboard-actions" style={{ padding: "0 20px 16px" }}>
        {confirming ? (
          <>
            <button type="button" className="btn sm" disabled={busy} onClick={() => setConfirming(false)}>{copy.cancel}</button>
            <button type="button" className="btn primary sm" disabled={busy} aria-busy={busy || undefined} onClick={confirm}>{busy ? copy.deleting : copy.deleteForever}</button>
          </>
        ) : (
          <button type="button" className="btn sm" onClick={() => { setNote(null); setConfirming(true); }}>{copy.deleteOpen}</button>
        )}
      </div>
    </section>
  );
}
