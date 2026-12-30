"use client";

import { ChevronDown, Maximize2, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { hmsJson } from "@/lib/hmsApi";
import { downloadIssueFrom, type DownloadIssue } from "@/lib/nucleo/dashboardV3";
import { useLanguage } from "@/lib/i18n/LanguageProvider";
import "./import-responsive.css";
import { createStatusOrder, notifyImportChanged, subscribeImportRefresh } from "@/lib/importCrossDevice";
import {
  closeImportPanel,
  IMPORT_PANEL_AUTO_CLOSE_MS,
  nextImportPanelState,
} from "@/lib/nucleo/importPanelState";
import {
  expandPanel,
  IMPORT_PANEL_MINIMIZED_KEY,
  initialPanelMemory,
  minimizePanel,
  nextPanelMemory,
  panelOnImportStarted,
  panelView,
  type ImportPanelMemory,
} from "@/lib/nucleo/importUiState";
import "./import-status-panel.css";
import { formatCount, PROGRESS_TEXT, progressLang, progressView, type ProgressStatusData } from "@/lib/importProgressView";
import { useEscapeClose } from "@/hooks/useModalClose";
import { NoticeCloseButton } from "@/components/FloatingNotice";

/** Estado REAL de la importación guiada, leído del job en el servidor (nada simulado). */
type Status = Omit<ProgressStatusData, "phase"> & {
  phase?: string;
  needs_initial_import?: boolean;
  initial_import_complete?: boolean;
};

/** El asistente avisa cuando está abierto, para que solo haya una superficie de avance. */
export const WIZARD_OPEN_EVENT = "hms:import-wizard-open";

export function ImportStatusPanel({ onFinished, onStatus, onServerStatus }: { onFinished?: () => void; onStatus?: (issue: DownloadIssue) => void; onServerStatus?: (status: Status) => void }) {
  const { language } = useLanguage();
  const lang = progressLang(language);
  const t = PROGRESS_TEXT[lang];
  const [status, setStatus] = useState<Status | null>(null);
  const [offline, setOffline] = useState(false);
  const offlineSince = useRef<number | null>(null);
  const [offlineSeconds, setOfflineSeconds] = useState(0);
  const [wizardOpen, setWizardOpen] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [visible, setVisible] = useState(false);
  const wasActive = useRef(false);
  const manuallyClosed = useRef(false);
  const autoCloseTimer = useRef<number | undefined>(undefined);
  const statusOrder = useRef(createStatusOrder());
  // Minimizado por el usuario durante la descarga activa (no detiene la descarga).
  const [memory, setMemory] = useState<ImportPanelMemory>(() => {
    const base = initialPanelMemory();
    if (typeof window === "undefined") return base;
    try {
      if (window.sessionStorage.getItem(IMPORT_PANEL_MINIMIZED_KEY) === "1") base.minimized = true;
    } catch {
      /* sin almacenamiento: se usa el estado en memoria */
    }
    return base;
  });
  const [dismissed, setDismissed] = useState<boolean>(() => {
    if (typeof window === "undefined") return false;
    try {
      return window.sessionStorage.getItem("donexto.importPanel.dismissed") === "1";
    } catch {
      return false;
    }
  });
  const rememberDismissed = useCallback((value: boolean) => {
    setDismissed(value);
    try {
      if (value) window.sessionStorage.setItem("donexto.importPanel.dismissed", "1");
      else window.sessionStorage.removeItem("donexto.importPanel.dismissed");
    } catch {
      /* ignorar */
    }
  }, []);
  const rememberMinimized = useCallback((minimized: boolean) => {
    try {
      if (minimized) window.sessionStorage.setItem(IMPORT_PANEL_MINIMIZED_KEY, "1");
      else window.sessionStorage.removeItem(IMPORT_PANEL_MINIMIZED_KEY);
    } catch {
      /* ignorar */
    }
  }, []);
  const handleMinimize = useCallback(() => {
    setMemory((current) => minimizePanel(current));
    rememberMinimized(true);
  }, [rememberMinimized]);
  const handleExpand = useCallback(() => {
    setMemory((current) => expandPanel(current));
    rememberMinimized(false);
  }, [rememberMinimized]);

  const clearAutoClose = useCallback(() => {
    if (autoCloseTimer.current !== undefined) {
      window.clearTimeout(autoCloseTimer.current);
      autoCloseTimer.current = undefined;
    }
  }, []);

  const handleClose = useCallback(() => {
    clearAutoClose();
    const closed = closeImportPanel();
    wasActive.current = closed.wasActive;
    manuallyClosed.current = closed.manuallyClosed;
    setVisible(closed.visible);
  }, [clearAutoClose]);

  const load = useCallback(async () => {
    const ticket = statusOrder.current.begin();
    try {
      const data = await hmsJson<Status>("/api/hms/gmail/import/status", { cache: "no-store" });
      if (!statusOrder.current.accept(ticket)) return wasActive.current;
      offlineSince.current = null;
      setOfflineSeconds(0);
      setOffline(false);
      setStatus(data);
      onStatus?.(downloadIssueFrom(data as Parameters<typeof downloadIssueFrom>[0]));
      onServerStatus?.(data);
      const active = Boolean(data.active);
      if (!active) rememberDismissed(false);
      setMemory((current) => nextPanelMemory(current, active));
      const next = nextImportPanelState(
        { visible, wasActive: wasActive.current, manuallyClosed: manuallyClosed.current },
        { active, jobStatus: data.job_status },
      );
      wasActive.current = next.wasActive;
      manuallyClosed.current = next.manuallyClosed;
      setVisible(next.visible);
      if (active) {
        clearAutoClose();
      } else if (next.justFinished) {
        onFinished?.();
        if (next.shouldScheduleAutoClose) {
          clearAutoClose();
          autoCloseTimer.current = window.setTimeout(() => {
            setVisible(false);
            autoCloseTimer.current = undefined;
          }, IMPORT_PANEL_AUTO_CLOSE_MS);
        }
      }
      return active;
    } catch {
      if (!statusOrder.current.accept(ticket)) return wasActive.current;
      if (offlineSince.current === null) offlineSince.current = Date.now();
      setOfflineSeconds((Date.now() - offlineSince.current) / 1000);
      setOffline(true);
      return wasActive.current;
    }
  }, [clearAutoClose, onFinished, onStatus, onServerStatus, visible, rememberDismissed]);

  useEffect(() => () => clearAutoClose(), [clearAutoClose]);

  useEffect(() => {
    const onWizard = (event: Event) => {
      setWizardOpen(Boolean((event as CustomEvent<{ open?: boolean }>).detail?.open));
    };
    window.addEventListener(WIZARD_OPEN_EVENT, onWizard);
    return () => window.removeEventListener(WIZARD_OPEN_EVENT, onWizard);
  }, []);

  useEffect(() => {
    let stop = false;
    let timer: number | undefined;
    let generation = 0;
    const tick = async () => {
      const mine = ++generation;
      const active = await load();
      if (!stop && mine === generation) {
        window.clearTimeout(timer);
        // En reposo también se consulta para reflejar lo que hizo otro dispositivo.
        const hidden = document.visibilityState === "hidden";
        timer = window.setTimeout(tick, active ? 5000 : hidden ? 20000 : 10000);
      }
    };
    void tick();
    const kick = () => {
      window.clearTimeout(timer);
      void tick();
    };
    const started = () => {
      rememberDismissed(false);
      setMemory((current) => panelOnImportStarted(current));
      rememberMinimized(false);
      kick();
    };
    let coalesce: number | undefined;
    const refresh = () => {
      if (coalesce !== undefined) return;
      coalesce = window.setTimeout(() => {
        coalesce = undefined;
        if (!stop) kick();
      }, 100);
    };
    window.addEventListener("hms:import-started", started);
    const unsubscribe = subscribeImportRefresh(refresh);
    return () => {
      stop = true;
      window.clearTimeout(timer);
      window.clearTimeout(coalesce);
      window.removeEventListener("hms:import-started", started);
      unsubscribe();
    };
  }, [load, rememberMinimized, rememberDismissed]);

  async function stopDownload() {
    setStopping(true);
    try {
      await hmsJson("/api/hms/gmail/import/cancel", { method: "POST" });
      statusOrder.current.invalidate();
      await load();
      notifyImportChanged();
    } finally {
      setStopping(false);
    }
  }

  const active = Boolean(status?.active);
  const view = panelView(memory, active, visible);
  // DON-93: Escape minimiza el panel durante la descarga (sin detenerla) o lo cierra al terminar.
  useEscapeClose(active ? handleMinimize : handleClose, Boolean(status) && view === "expanded" && !wizardOpen, true);
  if (!status) return null;
  if (view === "hidden") return null;
  // Una sola superficie de avance: con el asistente abierto, el panel espera.
  if (wizardOpen) return null;
  const pv = progressView(status, language, {
    offline,
    offlineSeconds,
  });
  const countText = pv.expected > 0
    ? formatCount(pv.processed, lang) + " " + t.of + " " + formatCount(pv.expected, lang)
    : "";
  if (view === "minimized") {
    if (dismissed) return null;
    return (
      <div className="hms-import-pill-group">
      <button
        type="button"
        className="hms-import-status-panel is-minimized"
        data-testid="import-status-minimized"
        aria-label={t.expand}
        title={t.expand}
        onClick={handleExpand}
      >
        <span>{t.title}</span>
        {pv.indeterminate ? null : <span>{pv.percent}%</span>}
        <Maximize2 size={16} aria-hidden />
      </button>
      <NoticeCloseButton label={t.close} testId="import-status-minimized-close" onClose={() => rememberDismissed(true)} />
      </div>
    );
  }

  return (
    <section
      className="hms-import-status-panel is-apple"
      data-testid="import-status-panel"
      data-state={pv.kind}
      aria-label={t.title}
      aria-live="polite"
    >
      <header className="hms-import-status-head">
        <strong>{t.title}</strong>
        <div className="hms-import-status-actions">
          {active ? (
            <>
              <button
                type="button"
                className="hms-import-status-icon dx-modal-close"
                data-dx-close=""
                data-testid="import-status-minimize"
                aria-label={t.minimize}
                title={t.minimize}
                onClick={handleMinimize}
              >
                <ChevronDown size={18} aria-hidden />
              </button>
              <NoticeCloseButton label={t.close} testId="import-status-dismiss-active" onClose={() => { handleMinimize(); rememberDismissed(true); }} />
            </>
          ) : (
            <button type="button" className="hms-import-status-icon dx-modal-close" data-dx-close="" data-testid="import-status-close" aria-label={t.close} onClick={handleClose}>
              <X size={16} aria-hidden />
            </button>
          )}
        </div>
      </header>

      <div className="dx-apple-progress">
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
        {pv.indeterminate ? null : (
          <p className="dx-apple-status" data-testid="import-progress-status">{pv.status}</p>
        )}
        {pv.secondary ? <p className="dx-apple-secondary">{pv.secondary}</p> : null}
      </div>

      {active ? (
        <div className="dx-apple-actions">
          <button type="button" className="hms-import-status-stop dx-apple-pause" onClick={() => void stopDownload()} disabled={stopping}>
            <span>{stopping ? t.pausing : t.pause}</span>
          </button>
        </div>
      ) : null}
    </section>
  );
}
