"use client";

import { AlertTriangle, ChevronDown, LoaderCircle, Maximize2, Square, X } from "lucide-react";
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
import { ImportInstallerSteps } from "@/components/ImportInstallerSteps";
import { safeUserMessage } from "@/lib/importWizardView";
import { useEscapeClose } from "@/hooks/useModalClose";
import { NoticeCloseButton } from "@/components/FloatingNotice";

/** Estado REAL de la importación guiada, leído del job en el servidor (nada simulado). */
type Status = {
  phase?: string;
  job_status?: string | null;
  last_error?: string | null;
  heartbeat_at?: string | null;
  server_time?: string;
  active?: unknown;
  failure?: { message?: string } | null;
  needs_initial_import?: boolean;
  initial_import_complete?: boolean;
  cap_reached?: boolean;
  max_emails_cap?: number | null;
  recent_cases?: { id: string; title: string; priority?: string }[];
  progress?: {
    expected: number;
    processed?: number;
    downloaded: number;
    classified: number;
    created_cases: number;
    errors: number;
    rate_per_min?: number;
    eta_seconds?: number | null;
  };
};

const TXT = {
  es: {
    title: "Descarga de tu correo",
    identifying: "Correos revisados",
    of: "de",
    rate: "{n} mensajes/min",
    eta: "Faltan ~{t}",
    etaCalc: "Calculando tiempo restante…",
    cases: "Casos creados",
    identified: "",
    stop: "Detener descarga",
    stopping: "Deteniendo…",
    stopped: "Descarga detenida. Lo ya descargado se conserva.",
    done: "Descarga terminada.",
    capNotice: "Se importaron los últimos {n} correos más recientes. Los correos nuevos seguirán llegando normalmente.",
    offline: "Sin conexión con el servidor. Reintentando; la descarga sigue en el servidor.",
    restart: "El servicio se reinició; la descarga se reanudará donde quedó.",
    stale: "Sin señal del proceso desde hace {t}.",
    failed: "La descarga falló.",
    lastError: "Último error: {e}",
    errors: "{n} incidencias",
    close: "Cerrar",
    minimize: "Minimizar",
    expand: "Mostrar avance de la descarga",
  },
  en: {
    title: "Downloading your mail",
    identifying: "Emails reviewed",
    of: "of",
    rate: "{n} messages/min",
    eta: "~{t} left",
    etaCalc: "Estimating time left…",
    cases: "Cases created",
    identified: "",
    stop: "Stop download",
    stopping: "Stopping…",
    stopped: "Download stopped. What was already downloaded is kept.",
    done: "Download finished.",
    capNotice: "The latest {n} emails were imported. New emails will keep arriving normally.",
    offline: "No connection to the server. Retrying; the download keeps running on the server.",
    restart: "The service restarted; the download will resume where it left off.",
    stale: "No signal from the process for {t}.",
    failed: "The download failed.",
    lastError: "Last error: {e}",
    errors: "{n} issues",
    close: "Close",
    minimize: "Minimize",
    expand: "Show download progress",
  },
};

function fmt(s: string, vars: Record<string, string | number>) {
  return s.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? ""));
}

function duration(seconds: number) {
  if (seconds < 60) return `${Math.max(1, Math.round(seconds))} s`;
  const m = Math.round(seconds / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
}

export function ImportStatusPanel({ onFinished, onStatus, onServerStatus }: { onFinished?: () => void; onStatus?: (issue: DownloadIssue) => void; onServerStatus?: (status: Status) => void }) {
  const { language } = useLanguage();
  const t = language === "es" ? TXT.es : TXT.en;
  const [status, setStatus] = useState<Status | null>(null);
  const [offline, setOffline] = useState(false);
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
      setOffline(false);
      setStatus(data);
      onStatus?.(downloadIssueFrom(data));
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
      setOffline(true);
      return wasActive.current;
    }
  }, [clearAutoClose, onFinished, onStatus, onServerStatus, visible, rememberDismissed]);

  useEffect(() => () => clearAutoClose(), [clearAutoClose]);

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
  useEscapeClose(active ? handleMinimize : handleClose, Boolean(status) && view === "expanded", true);
  if (!status) return null;
  const p = status.progress;
  if (view === "hidden") return null;
  const expectedNow = p?.expected || 0;
  const processedNow = p?.processed ?? p?.downloaded ?? 0;
  const pctNow = expectedNow ? Math.min(100, Math.round((processedNow * 100) / expectedNow)) : 0;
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
        <LoaderCircle className="app-spin" size={16} aria-hidden />
        <span>{t.title}</span>
        <span>{pctNow}%</span>
        <Maximize2 size={16} aria-hidden />
      </button>
      <NoticeCloseButton label={t.close} testId="import-status-minimized-close" onClose={() => rememberDismissed(true)} />
      </div>
    );
  }
  const js = status.job_status ?? "";
  const hbAge = status.heartbeat_at && status.server_time
    ? (Date.parse(status.server_time) - Date.parse(status.heartbeat_at)) / 1000
    : 0;
  const expected = p?.expected || 0;
  const processed = p?.processed ?? p?.downloaded ?? 0;
  const pct = expected ? Math.min(100, Math.round((processed * 100) / expected)) : 0;

  return (
    <section className="hms-import-status-panel" data-testid="import-status-panel" aria-live="polite">
      <header className="hms-import-status-head dx-modal-sticky-head">
        <strong>{t.title}</strong>
        <div className="hms-import-status-actions">
          {active ? (
            <>
              <button type="button" className="hms-import-status-stop" onClick={() => void stopDownload()} disabled={stopping}>
                {stopping ? <LoaderCircle className="app-spin" size={16} aria-hidden /> : <Square size={14} aria-hidden />}
                <span>{stopping ? t.stopping : t.stop}</span>
              </button>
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

      <ImportInstallerSteps status={status} />

      {p ? (
        <>
          <div className="hms-progress-heading" style={{ marginTop: 8 }}>
            <span>{processed.toLocaleString()} {t.of} {expected ? expected.toLocaleString() : "…"}</span>
            <span>{pct}%</span>
          </div>
          <div className="hms-progress-track"><span style={{ width: `${pct}%` }} /></div>
          {active ? (
            <small>
              {fmt(t.rate, { n: Math.round(p.rate_per_min ?? 0) })}
              {" · "}{t.identifying}: {p.classified.toLocaleString()}
            </small>
          ) : null}
          <div style={{ marginTop: 10 }}>
            <strong>{t.cases}: {p.created_cases.toLocaleString()}</strong>
            {status.recent_cases && status.recent_cases.length ? (
              <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                {status.recent_cases.map((c) => <li key={c.id}>{c.title}</li>)}
              </ul>
            ) : null}
          </div>
          {p.errors > 0 ? <small>{fmt(t.errors, { n: p.errors })}</small> : null}
        </>
      ) : null}

      {offline ? <p role="alert"><AlertTriangle size={16} /> {t.offline}</p> : null}
      {js === "interrupted" ? <p role="alert"><AlertTriangle size={16} /> {t.restart}</p> : null}
      {active && !offline && hbAge > 90 ? <p role="alert"><AlertTriangle size={16} /> {fmt(t.stale, { t: duration(hbAge) })}</p> : null}
      {js === "failed" ? <p role="alert"><AlertTriangle size={16} /> {status.failure?.message || t.failed}</p> : null}
      {status.last_error && (js === "failed" || js === "interrupted") ? <small>{fmt(t.lastError, { e: safeUserMessage(status.last_error.slice(0, 200), t.failed) })}</small> : null}
      {js === "cancelled" ? <p>{t.stopped}</p> : null}
      {js === "completed" ? <p>{t.done}</p> : null}
      {status.cap_reached ? <p>{fmt(t.capNotice, { n: (status.max_emails_cap || 12000).toLocaleString() })}</p> : null}
    </section>
  );
}
