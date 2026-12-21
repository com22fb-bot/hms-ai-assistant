"use client";

/**
 * Vista de metadatos de adjuntos sin descarga automática + descarga bajo demanda
 * respetando el límite de frecuencia S7 y la capa Plus (26. 9.8, 9.9 y S7).
 */
import { useEffect, useState } from "react";
import { Download, LoaderCircle, Paperclip, ShieldAlert, Sparkles } from "lucide-react";

import { hmsJson } from "@/lib/hmsApi";
import { useLanguage } from "@/lib/i18n/LanguageProvider";
import {
  attachmentDownloadUrl,
  attachmentListUrl,
  classifyAttachmentError,
  formatAttachmentSize,
  type AttachmentItem,
  type AttachmentListResponse,
} from "@/lib/nucleo/attachments";

const TXT = {
  es: {
    title: "Adjuntos",
    summary: "{n} adjunto(s) · sin descargar hasta que lo pidas",
    download: "Descargar",
    downloading: "Descargando…",
    blocked: "Bloqueado por seguridad",
    plusRequired: "Disponible en Plan Plus (hasta 50 MB)",
    tooLarge: "Supera el límite de descarga",
    rateLimited: "Demasiadas descargas seguidas. Espera un momento y vuelve a intentar.",
    errorGeneric: "No se pudo descargar el adjunto. Intenta de nuevo.",
    unnamed: "Adjunto",
  },
  en: {
    title: "Attachments",
    summary: "{n} attachment(s) · not downloaded until you request it",
    download: "Download",
    downloading: "Downloading…",
    blocked: "Blocked for security",
    plusRequired: "Available on Plus plan (up to 50 MB)",
    tooLarge: "Exceeds download size limit",
    rateLimited: "Too many downloads in a row. Please wait a moment and try again.",
    errorGeneric: "Could not download the attachment. Please try again.",
    unnamed: "Attachment",
  },
};

export function AttachmentList({
  messageId,
  preview = false,
}: {
  messageId: string | null | undefined;
  preview?: boolean;
}) {
  const { language } = useLanguage();
  const t = language === "es" ? TXT.es : TXT.en;
  const [items, setItems] = useState<AttachmentItem[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!messageId || preview) {
      setItems([]);
      setLoaded(true);
      return;
    }
    let cancelled = false;
    setLoaded(false);
    setErrorMsg(null);
    void hmsJson<AttachmentListResponse>(attachmentListUrl(messageId), { cache: "no-store" })
      .then((res) => {
        if (!cancelled) {
          setItems(Array.isArray(res?.attachments) ? res.attachments : []);
          setLoaded(true);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setItems([]);
          setLoaded(true);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [messageId, preview]);

  async function handleDownload(att: AttachmentItem) {
    setBusyId(att.id);
    setErrorMsg(null);
    try {
      const response = await fetch(attachmentDownloadUrl(att.id), {
        method: "GET",
        credentials: "include",
        cache: "no-store",
      });
      if (!response.ok) {
        let detailStatus: string | undefined;
        try {
          const body = (await response.json()) as { detail?: { status?: string } };
          detailStatus = body?.detail?.status;
        } catch {
          detailStatus = undefined;
        }
        const kind = classifyAttachmentError(response.status, detailStatus);
        if (kind === "rate_limited") setErrorMsg(t.rateLimited);
        else if (kind === "plus_required") setErrorMsg(t.plusRequired);
        else if (kind === "blocked_type") setErrorMsg(t.blocked);
        else if (kind === "too_large") setErrorMsg(t.tooLarge);
        else setErrorMsg(t.errorGeneric);
        return;
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = att.filename || t.unnamed;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch {
      setErrorMsg(t.errorGeneric);
    } finally {
      setBusyId(null);
    }
  }

  if (!loaded || items.length === 0) return null;

  return (
    <section className="card dx-attachments" data-testid="attachment-list" aria-label={t.title}>
      <div className="dx-attachments-h">
        <strong><Paperclip size={15} aria-hidden /> {t.title}</strong>
        <small>{t.summary.replace("{n}", String(items.length))}</small>
      </div>
      <ul className="dx-attachments-list">
        {items.map((att) => {
          const sizeLabel = formatAttachmentSize(att.size);
          const meta = [att.mime_type, sizeLabel].filter(Boolean).join(" · ");
          const downloading = busyId === att.id;
          return (
            <li key={att.id} className="dx-attachment-row">
              <div className="dx-attachment-info">
                <b>{att.filename || t.unnamed}</b>
                {meta ? <small>{meta}</small> : null}
              </div>
              {att.blocked ? (
                <span className="pill"><ShieldAlert size={13} aria-hidden /> {t.blocked}</span>
              ) : att.requires_plus ? (
                <span className="pill"><Sparkles size={13} aria-hidden /> {t.plusRequired}</span>
              ) : att.too_large ? (
                <span className="pill">{t.tooLarge}</span>
              ) : (
                <button
                  type="button"
                  className="btn sm"
                  data-testid="attachment-download"
                  disabled={downloading}
                  onClick={() => void handleDownload(att)}
                >
                  {downloading ? <LoaderCircle className="app-spin" size={14} aria-hidden /> : <Download size={14} aria-hidden />}
                  {" "}{downloading ? t.downloading : t.download}
                </button>
              )}
            </li>
          );
        })}
      </ul>
      {errorMsg ? <p className="dx-attachments-err" role="alert">{errorMsg}</p> : null}
    </section>
  );
}
