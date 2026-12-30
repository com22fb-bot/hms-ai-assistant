"use client";

import { formatCount, PROGRESS_TEXT, progressLang, type ProgressView } from "@/lib/importProgressView";
import "./import-status-panel.css";

/** DON-105: avance único y compartido por el panel y el asistente de descarga. */
export function ImportProgressContent({
  view: pv,
  language,
  statusTestId = "import-progress-status",
  hideStatus = false,
  hideCount = false,
}: {
  view: ProgressView;
  language: string | null | undefined;
  statusTestId?: string;
  hideStatus?: boolean;
  hideCount?: boolean;
}) {
  const lang = progressLang(language);
  const t = PROGRESS_TEXT[lang];
  const countText = pv.expected > 0 && !hideCount
    ? formatCount(pv.processed, lang) + " " + t.of + " " + formatCount(pv.expected, lang)
    : "";
  return (
    <div className="dx-apple-progress" data-testid="import-progress" data-state={pv.kind}>
      {pv.indeterminate ? (
        <p className="dx-apple-count" data-testid="import-progress-count">{pv.status}</p>
      ) : countText ? (
        <p className="dx-apple-count" data-testid="import-progress-count">
          <span>{formatCount(pv.processed, lang)}</span>{" "}
          <span className="dx-apple-of">{t.of} {formatCount(pv.expected, lang)}</span>
        </p>
      ) : null}
      <div
        className={"hms-progress-track dx-apple-track" + (pv.indeterminate ? " is-indeterminate" : "")}
        role="progressbar"
        aria-label={t.progressLabel}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pv.indeterminate ? undefined : pv.percent}
        aria-valuetext={pv.indeterminate ? pv.status : countText || undefined}
      >
        <span style={pv.indeterminate ? undefined : { width: pv.percent + "%" }} />
      </div>
      {pv.indeterminate || hideStatus ? null : (
        <p className="dx-apple-status" data-testid={statusTestId}>{pv.status}</p>
      )}
      {pv.secondary ? <p className="dx-apple-secondary">{pv.secondary}</p> : null}
    </div>
  );
}
