"use client";

import { PROGRESS_TEXT, progressLang } from "@/lib/importProgressView";
import "./import-status-panel.css";

/** Barra fina indeterminada para avisos compactos de búsqueda de correo. */
export function ImportMiniProgress({ language }: { language: string | null | undefined }) {
  return (
    <div
      className="hms-progress-track dx-apple-track dx-apple-mini is-indeterminate"
      role="progressbar"
      aria-label={PROGRESS_TEXT[progressLang(language)].progressLabel}
      aria-valuemin={0}
      aria-valuemax={100}
    >
      <span />
    </div>
  );
}
