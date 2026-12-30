"use client";

import {
  AlertTriangle,
  BadgeCheck,
  CheckCircle2,
  Clock3,
  Inbox,
  LoaderCircle,
  Mail,
  Maximize2,
  Minimize2,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { hmsJson } from "@/lib/hmsApi";
import { shouldSurfacePollError } from "@/lib/networkRetry";
import {
  createStartLock,
  isUserActionError,
  startImportWithRecovery,
} from "@/lib/importStartRecovery";
import { useLanguage } from "@/lib/i18n/LanguageProvider";
import "./import-responsive.css";
import { createStatusOrder, IMPORT_ACTIVE_POLL_MS, IMPORT_IDLE_POLL_MS, notifyImportChanged, subscribeImportRefresh } from "@/lib/importCrossDevice";
import { importCategoryLabel, importText, type ImportKey } from "@/lib/i18n/importWizard";
import { downloadPlan } from "@/lib/importPlan";
import { failureCopy, isPausedDownload } from "@/lib/importFailureCopy";
import { safeUserMessage, wizardScreen } from "@/lib/importWizardView";
import { ImportInstallerSteps } from "@/components/ImportInstallerSteps";
import {
  INVENTORY_CLIENT_TIMEOUT_MS,
  deferredInventoryFromStatus,
  isInventoryDeferred,
  normalizeInventory,
  withTimeout,
} from "@/lib/importInventoryFallback";
import { useModalClose } from "@/hooks/useModalClose";
import { NoticeCloseButton } from "@/components/FloatingNotice";


type Breakdown = {
  key: string;
  count: number;
};

type Inventory = {
  email: string;
  provider_label: string;
  eligible_messages: number;
  period_start_local: string;
  history_days?: number;
  period_end_local: string;
  timezone: string;
  breakdown: Breakdown[];
  excluded: {
    drafts: number;
    spam: number;
    trash: number;
  };
  notice: string;
  /** DON-95: el conteo remoto tardó o falló; el total se calcula al iniciar la descarga. */
  inventory_deferred?: boolean;
  estimated_from_cache?: boolean;
};

type PlanStatus = {
  state: "trial" | "active" | "owner" | "none";
  plan_code: string | null;
  days_left: number | null;
  history_days: number;
};

type Preview = {
  sampled: number;
  categories: Record<string, number>;
  spheres: { hogar: number; ocupacion: number; personal: number };
  worlds?: { hogar: number; ocupacion: number; personal: number };
  areas?: Record<string, number>;
  review?: number;
  area_protected?: Record<string, Record<string, number>>;
  security?: number;
  protected?: Record<string, number>;
  social_platforms: Record<string, number>;
  scale: number;
  history_days: number;
  plan: PlanStatus;
  unavailable?: boolean;
  examples?: Record<string, string[]>;
  exact?: boolean;
  partial?: boolean;
  coverage?: number;
};

type World = "ocupacion" | "hogar" | "personal";
/** Taxonomía v2 (docs/TAXONOMIA_V2.md): 3 mundos · 7 áreas. Seguridad es alerta, no área; no hay "Otros". */
const AREAS: Array<{ id: string; label: string; sphere: World }> = [
  { id: "trabajo", label: "Trabajo y negocios", sphere: "ocupacion" },
  { id: "hogar", label: "Hogar y familia", sphere: "hogar" },
  { id: "dinero", label: "Dinero y facturas", sphere: "hogar" },
  { id: "compras", label: "Compras y suscripciones", sphere: "hogar" },
  { id: "salud", label: "Salud y seguros", sphere: "personal" },
  { id: "viajes", label: "Viajes y eventos", sphere: "personal" },
  { id: "promociones", label: "Promociones y social", sphere: "personal" },
];
const SPHERES: Array<{ id: World; label: string }> = [
  { id: "ocupacion", label: "Ocupación" },
  { id: "hogar", label: "Hogar" },
  { id: "personal", label: "Personal" },
];
/** Siempre se descargan (aunque su área esté desmarcada) mientras sigan encendidas. */
const PROTECTED: Array<{ id: string; label: string }> = [
  { id: "seguridad", label: "Seguridad" },
  { id: "bancos", label: "Bancos" },
  { id: "gobierno", label: "Gobierno" },
  { id: "facturas", label: "Facturas" },
  { id: "salud", label: "Salud" },
];
const PROTECT = "proteger:";
/** Redes que Donexto reconoce por el dominio del remitente. */
const SOCIAL_LIST = [
  "YouTube", "Instagram", "Facebook", "TikTok", "LinkedIn", "X/Twitter", "Snapchat", "Telegram",
  "WhatsApp", "Pinterest", "Reddit", "Discord", "Threads", "WeChat", "VK", "Twitch", "Tumblr",
  "Quora", "Bluesky", "LINE", "Weibo",
];

function planLabel(plan: PlanStatus | undefined, T: (key: ImportKey, vars?: Record<string, string | number>) => string): string {
  if (!plan) return "…";
  if (plan.state === "trial") {
    if (plan.days_left === null) return T("planTrial");
    return plan.days_left === 1 ? T("planTrialDay") : T("planTrialDays", { n: plan.days_left });
  }
  if (plan.state === "active") return plan.plan_code === "annual" ? T("planAnnual") : T("planMonthly");
  if (plan.state === "owner") return T("planOwner");
  return T("planNone");
}

function examplesFor(preview: Preview | null, id: string): string {
  return (preview?.examples?.[id] ?? []).join(", ");
}

function estimate(count: number, scale: number): number {
  return Math.round(count * (scale || 1));
}

type ImportProgress = {
  expected: number;
  found: number;
  downloaded: number;
  duplicates: number;
  classified: number;
  created_cases: number;
  linked_cases: number;
  without_case: number;
  errors: number;
  download_percent: number;
  classification_percent: number;
  categories: Record<string, number>;
};

type ImportStatus = {
  status: string;
  guided_import_enabled: boolean;
  provider: string;
  email: string;
  needs_initial_import: boolean;
  initial_import_complete: boolean;
  phase:
    | "initial_review"
    | "downloading"
    | "classifying"
    | "ready"
    | "failed";
  active: Record<string, unknown> | null;
  latest: Record<string, unknown> | null;
  failure?: {
    reason: "auth" | "error";
    reconnect_required: boolean;
    message: string;
  } | null;
  progress: ImportProgress;
  message: string;
  cap_reached?: boolean;
  max_emails_cap?: number | null;
};

const API = "/api/hms/gmail/import";
const STATUS_CLIENT_TIMEOUT_MS = 20000;


function readableError(reason: unknown, fallback: string): string {
  return safeUserMessage(reason instanceof Error ? reason.message : "", fallback);
}

function formatLocalDate(value: string, locale: string): string {
  return new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
  }).format(new Date(value));
}

const MINIMIZE_LABEL: Record<string, string> = {
  es: "Minimizar",
  en: "Minimize",
  fr: "Réduire",
  it: "Riduci",
  pt: "Minimizar",
};

function minimizeLabel(language: string): string {
  return MINIMIZE_LABEL[language] ?? MINIMIZE_LABEL.es;
}

export function GuidedImportWizard({
  onClose,
  onComplete,
  onReconnect,
  minimized = false,
  onMinimize,
  onRestore,
}: {
  onClose: () => void;
  onComplete: () => void;
  /** Opens the mailbox picker so an expired/revoked permission can be renewed. */
  onReconnect?: () => void;
  /** DON-93: minimizado a una píldora; la descarga sigue y la app queda libre. */
  minimized?: boolean;
  onMinimize?: () => void;
  onRestore?: () => void;
}) {
  const { language, locale } = useLanguage();
  const T = (key: ImportKey, vars?: Record<string, string | number>) => importText(language, key, vars);
  // Los efectos de carga/sondeo leen el idioma vigente sin reiniciarse al cambiarlo.
  const languageRef = useRef(language);
  useEffect(() => {
    languageRef.current = language;
  }, [language]);
  const [status, setStatus] = useState<ImportStatus | null>(null);
  const [inventory, setInventory] = useState<Inventory | null>(null);
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [choice, setChoice] = useState<"all" | "custom">("all");
  const [exclude, setExclude] = useState<string[]>([]);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [focusArea, setFocusArea] = useState<string | null>(null);
  const [retryingLoad, setRetryingLoad] = useState(false);
  const processingSeen = useRef(false);
  const startLock = useRef(createStartLock());
  const completionSent = useRef(false);
  const statusOrder = useRef(createStatusOrder());
  const latestStatus = useRef<ImportStatus | null>(null);

  async function loadStatus(): Promise<ImportStatus> {
    // Nunca un indicador girando sin fin: el estado tiene tiempo límite.
    const ticket = statusOrder.current.begin();
    const data = await withTimeout(
      hmsJson<ImportStatus>(`${API}/status`, { cache: "no-store" }),
      STATUS_CLIENT_TIMEOUT_MS,
    );
    if (!statusOrder.current.accept(ticket) && latestStatus.current) {
      return latestStatus.current;
    }
    latestStatus.current = data;
    setStatus(data);
    return data;
  }

  async function loadInventory(current: ImportStatus | null = null) {
    let data: Inventory;
    try {
      // DON-95: si el conteo tarda o falla, no se bloquea la descarga.
      const remote = await withTimeout(
        hmsJson<Inventory>(`${API}/inventory`, { cache: "no-store" }),
        INVENTORY_CLIENT_TIMEOUT_MS,
      );
      data = normalizeInventory(remote, current) as Inventory;
    } catch {
      data = deferredInventoryFromStatus(current) as Inventory;
    }
    setInventory(data);
    // Vista previa por esferas/áreas: no bloquea el botón de descarga.
    setPreviewLoading(true);
    void hmsJson<Preview>(`${API}/preview`, { cache: "no-store" })
      .then((value) => setPreview(value))
      .catch(() => setPreview(null))
      .finally(() => setPreviewLoading(false));
  }

  // Números = mensajes únicos que realmente se procesarán (misma regla que el backend: skip_message).
  const plan = preview && !preview.unavailable && preview.area_protected ? downloadPlan(preview, exclude) : null;
  const approx = preview && preview.exact && !preview.partial ? "" : "~";

  function countBadge(id: string) {
    if (!preview || preview.unavailable) return null;
    const raw = id === "revisar"
      ? preview.review ?? 0
      : id.startsWith(PROTECT)
        ? preview.protected?.[id.slice(PROTECT.length)] ?? 0
        : preview.areas?.[id] ?? 0;
    const value = estimate(raw, preview.scale);
    const sample = examplesFor(preview, id);
    return (
      <em
        title={sample ? T("examplesShort", { x: sample }) : undefined}
        onClick={(event) => {
          event.preventDefault();
          event.stopPropagation();
          setFocusArea((current) => (current === id ? null : id));
        }}
      >
        {preview.exact && !preview.partial ? "" : "~"}{value.toLocaleString()}
      </em>
    );
  }

  function num(value: number | undefined): string {
    if (!preview || preview.unavailable) return previewLoading ? "…" : "—";
    return `${preview.exact && !preview.partial ? "" : "~"}${estimate(value ?? 0, preview.scale).toLocaleString()}`;
  }

  function toggleWorld(world: World) {
    const ids = AREAS.filter((area) => area.sphere === world).map((area) => area.id);
    setExclude((current) => {
      const allOff = ids.every((id) => current.includes(id));
      return allOff ? current.filter((x) => !ids.includes(x)) : [...new Set([...current, ...ids])];
    });
  }

  function toggle(id: string) {
    setExclude((current) => current.includes(id) ? current.filter((x) => x !== id) : [...current, id]);
  }

  useEffect(() => {
    let cancelled = false;

    async function initialize() {
      setLoading(true);
      setError(null);

      try {
        const current = await loadStatus();
        if (
          !cancelled
          && current.needs_initial_import
          && !current.active
        ) {
          try {
            await loadInventory(current);
          } catch {
            if (!cancelled) {
              setInventory(deferredInventoryFromStatus(current) as Inventory);
            }
          }
        }
      } catch (reason) {
        if (!cancelled) {
          setError(
            readableError(
              reason,
              importText(languageRef.current, "errPrepare"),
            ),
          );
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    void initialize();
    return () => {
      cancelled = true;
    };
  }, []);

  const isActive = Boolean(status?.active);
  const hasStatus = Boolean(status && typeof status === "object");
  useEffect(() => {
    if (!hasStatus) return;
    if (isActive) processingSeen.current = true;
    let failures = 0;
    let inFlight = false;
    let pending = false;
    let disposed = false;

    // One dropped progress check (phone locked, app switched, Wi-Fi <-> data)
    // must not paint a scary error: the download keeps running on the server.
    // También se consulta en pausa, revisión o final: otro dispositivo de la
    // misma cuenta puede iniciar, reanudar o detener la descarga.
    const poll = () => {
      if (disposed || startLock.current.locked) return;
      if (inFlight) {
        pending = true;
        return;
      }
      inFlight = true;
      void loadStatus()
        .then((data) => {
          failures = 0;
          if (!disposed && (isActive || Boolean(data?.active))) setError(null);
        })
        .catch((reason) => {
          failures += 1;
          if (!disposed && isActive && shouldSurfacePollError(failures)) {
            setError(
              readableError(
                reason,
                importText(languageRef.current, "errProgress"),
              ),
            );
          }
        })
        .finally(() => {
          inFlight = false;
          if (pending && !disposed) {
            pending = false;
            poll();
          }
        });
    };

    const timer = window.setInterval(() => {
      if (isActive || document.visibilityState !== "hidden") poll();
    }, isActive ? IMPORT_ACTIVE_POLL_MS : IMPORT_IDLE_POLL_MS);
    const unsubscribe = subscribeImportRefresh(poll);

    return () => {
      disposed = true;
      window.clearInterval(timer);
      unsubscribe();
    };
  }, [hasStatus, isActive]);

  useEffect(() => {
    if (
      !status
      || status.phase !== "ready"
      || !processingSeen.current
      || completionSent.current
    ) {
      return;
    }

    completionSent.current = true;
    const timer = window.setTimeout(onComplete, 2200);
    return () => window.clearTimeout(timer);
  }, [status, onComplete]);

  async function start(mode: "initial" | "incremental") {
    // DON-102: un doble toque no manda dos inicios.
    if (!startLock.current.acquire()) return;
    setStarting(true);
    setError(null);
    completionSent.current = false;
    processingSeen.current = true;

    try {
      // Reintenta solo y consulta el estado antes de mostrar cualquier error.
      const outcome = await startImportWithRecovery<ImportStatus>({
        postStart: () => hmsJson(`${API}/start`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            mode,
            exclude: mode === "initial" && choice === "custom" ? exclude : [],
          }),
        }),
        fetchStatus: () => hmsJson<ImportStatus>(`${API}/status`, { cache: "no-store" }),
      });
      if (outcome.kind === "started") {
        // Directo al panel: el avance real se ve en ImportStatusPanel.
        window.dispatchEvent(new Event("hms:import-started"));
        notifyImportChanged();
        onClose();
        return;
      }
      setError(
        isUserActionError(outcome.reason)
          ? readableError(outcome.reason, T("errStart"))
          : safeUserMessage(outcome.message, T("errStart")),
      );
    } catch {
      setError(T("errStart"));
    } finally {
      setStarting(false);
      startLock.current.release();
    }
  }

  async function retryInitialize() {
    setRetryingLoad(true);
    setLoading(true);
    setError(null);
    try {
      const current = await loadStatus();
      if (current.needs_initial_import && !current.active) {
        await loadInventory(current);
      }
    } catch (reason) {
      setError(readableError(reason, T("errPrepare")));
    } finally {
      setLoading(false);
      setRetryingLoad(false);
    }
  }

  const progress = status?.progress;

  const canMinimize = Boolean(onMinimize) && Boolean(status?.active);
  const isMinimized = minimized && canMinimize;
  // DON-93: Escape y tocar fuera cierran el asistente (sin detener la descarga, igual que la X).
  // Minimizado, Escape no hace nada: la píldora no bloquea la app.
  const { backdropProps } = useModalClose(onClose, { enabled: !isMinimized });

  // DON-105: mientras el asistente está abierto (sin minimizar) es la única superficie
  // de avance; el panel «Descarga de tu correo» espera para no encimarse.
  useEffect(() => {
    const announce = (open: boolean) =>
      window.dispatchEvent(new CustomEvent("hms:import-wizard-open", { detail: { open } }));
    announce(!isMinimized);
    return () => {
      announce(false);
    };
  }, [isMinimized]);

  if (isMinimized) {
    const expected = progress?.expected || 0;
    const processed = progress?.downloaded ?? 0;
    const pct = expected ? Math.min(100, Math.round((processed * 100) / expected)) : 0;
    return (
      <div className="hms-import-pill-group is-wizard">
      <button
        type="button"
        className="hms-import-minimized-chip"
        data-testid="guided-import-minimized"
        onClick={onRestore}
        aria-label={`${T("downloadingMail")} ${pct}%`}
        title={T("keepsRunning")}
      >
        <LoaderCircle className="app-spin" size={16} aria-hidden />
        <span>{T("downloadingMail")}</span>
        <span>{pct}%</span>
        <Maximize2 size={16} aria-hidden />
      </button>
      <NoticeCloseButton label={T("close")} testId="guided-import-minimized-close" onClose={onClose} />
      </div>
    );
  }

  const screen = wizardScreen(status, loading, Boolean(inventory));

  return (
    <div
      className="hms-import-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="hms-import-title"
      {...backdropProps}
    >
      <section className={`hms-import-modal${status?.needs_initial_import && !status.active ? " is-review" : ""}`}>
        <button
          className="hms-import-close"
          type="button"
          onClick={onClose}
          data-dx-close=""
          aria-label={T("close")}
        >
          <X size={22} />
        </button>
        {canMinimize ? (
          <button
            className="hms-import-minimize dx-modal-close"
            data-testid="guided-import-minimize"
            type="button"
            onClick={onMinimize}
            aria-label={minimizeLabel(language)}
            title={minimizeLabel(language)}
          >
            <Minimize2 size={20} />
          </button>
        ) : null}

        {loading ? (
          <div className="hms-logistics-loading">
            <LoaderCircle className="app-spin" size={38} />

            <p>
{T("loadingBody")}
            </p>
          </div>
        ) : null}

        {error ? (
          <div className="hms-import-error" role="alert">
            <AlertTriangle size={20} />
            <span>{error}</span>
            {!loading ? (
              <button
                type="button"
                className="secondary"
                data-testid="guided-import-retry"
                disabled={retryingLoad || starting}
                onClick={() => void retryInitialize()}
              >
                <RefreshCw size={16} aria-hidden />
                {retryingLoad ? T("retrying") : T("retry")}
              </button>
            ) : null}
          </div>
        ) : null}

        {screen === "review" && inventory ? (
          <>
            <div className="hms-import-hero">

              <div>
                <span className="hms-import-kicker">Donexto · Do Next To…</span>
                <h2 id="hms-import-title">
{T("heroTitle")}
                </h2>
                <p>
{T("heroBody")}
                </p>
              </div>
            </div>

            <section className="hms-import-summary is-compact">
              <div>
                <Mail size={18} />
                <span>{T("account")}</span>
                <strong>{inventory.email}</strong>
              </div>
              <div>
                <Clock3 size={18} />
                <span>{T("period")}</span>
                <strong>
                  {(inventory.history_days ?? 0) < 0
                    ? T("allHistory")
                    : isInventoryDeferred(inventory) && inventory.history_days === undefined
                      ? T("inventoryDeferredShort")
                      : formatLocalDate(inventory.period_start_local, locale)}
                  {" – "}
                  {formatLocalDate(inventory.period_end_local, locale)}
                </strong>
              </div>
              <div className="is-primary">
                <Inbox size={18} />
                <span>{T("eligible")}</span>
                <strong>
                  {isInventoryDeferred(inventory) && !(inventory.eligible_messages > 0)
                    ? T("inventoryDeferredShort")
                    : `${isInventoryDeferred(inventory) ? "~" : ""}${inventory.eligible_messages.toLocaleString()}`}
                </strong>
              </div>
              <div>
                <BadgeCheck size={18} />
                <span>{T("plan")}</span>
                <strong>{planLabel(preview?.plan, T)}</strong>
              </div>
            </section>

            {isInventoryDeferred(inventory) ? (
              <p className="hms-import-line" role="status" data-testid="guided-import-inventory-deferred">
                {inventory.eligible_messages > 0
                  ? T("inventoryDeferredEstimate", { n: inventory.eligible_messages.toLocaleString() })
                  : T("inventoryDeferred")}
              </p>
            ) : null}

            <p className="hms-import-line">
              {inventory.breakdown.map((item) => `${importCategoryLabel(language, item.key)} ${item.count.toLocaleString()}`).join(" · ")}
              {" · "}{T("excluded", { d: inventory.excluded.drafts.toLocaleString(), s: inventory.excluded.spam.toLocaleString(), t: inventory.excluded.trash.toLocaleString() })}
            </p>

            <section className="hms-import-alerts" aria-label={T("alerts")}>
              <div className="is-security">
                <ShieldCheck size={16} />
                <span>{T("security")}</span>
                <strong>{num(preview?.security)}</strong>
                <small>{T("securityHint")}</small>
              </div>
              <div>
                <Inbox size={16} />
                <span>{T("review")}</span>
                <strong>{num(preview?.review)}</strong>
                <small>{T("reviewHint")}</small>
              </div>
            </section>

            <section className="hms-import-spheres" aria-label={T("worldsPreview")}>
              {SPHERES.map((sphere) => (
                <article key={sphere.id}>
                  <span>{T(`w_${sphere.id}` as ImportKey)}</span>
                  <strong>{num((preview?.worlds ?? preview?.spheres)?.[sphere.id])}</strong>
                  <ul>
                    {AREAS.filter((area) => area.sphere === sphere.id).map((area) => (
                      <li key={area.id}>
                        {T(`a_${area.id}` as ImportKey)} <b>{num(preview?.areas?.[area.id])}</b>
                      </li>
                    ))}
                  </ul>
                </article>
              ))}
            </section>

            {previewLoading ? (
              <p className="hms-import-scan" role="status">
                <span aria-hidden="true" /> {T("scanning")}
              </p>
            ) : preview?.unavailable ? (
              <p className="hms-import-scan is-warn" role="status">{T("previewUnavailable")}</p>
            ) : preview ? (
              <p className="hms-import-scan is-done">
                {preview.partial
                  ? T("previewPartial", { n: preview.sampled.toLocaleString() })
                  : preview.exact
                    ? T("previewExact", { n: preview.sampled.toLocaleString() })
                    : T("previewSample", { n: preview.sampled.toLocaleString(), p: Math.round((preview.coverage ?? 0) * 100) })}
              </p>
            ) : null}

            <div className="hms-import-choice" role="radiogroup" aria-label={T("whatToDownload")}>
              <button
                type="button"
                role="radio"
                aria-checked={choice === "all"}
                className={choice === "all" ? "is-on" : ""}
                onClick={() => setChoice("all")}
              >
                {T("all")}
              </button>
              <button
                type="button"
                role="radio"
                aria-checked={choice === "custom"}
                className={choice === "custom" ? "is-on" : ""}
                onClick={() => setChoice("custom")}
              >
                {T("custom")}
              </button>
              <small>
                <ShieldCheck size={14} /> {T("readOnly")}
              </small>
            </div>

            {choice === "custom" ? (
              <section className="hms-import-custom" aria-label={T("categoriesToImport")}>
                <p>{T("customHelp")}</p>
                {SPHERES.map((sphere) => {
                  const ids = AREAS.filter((area) => area.sphere === sphere.id).map((area) => area.id);
                  const worldOff = ids.every((id) => exclude.includes(id));
                  return (
                    <div key={sphere.id} className="hms-import-world">
                      <label className={`hms-import-world-head ${worldOff ? "is-off" : ""}`}>
                        <input type="checkbox" checked={!worldOff} onChange={() => toggleWorld(sphere.id)} />
                        <b>{T(`w_${sphere.id}` as ImportKey)}</b>
                      </label>
                      <div className="hms-import-chips">
                        {AREAS.filter((area) => area.sphere === sphere.id).map((area) => (
                          <label key={area.id} className={exclude.includes(area.id) ? "is-off" : ""}>
                            <input type="checkbox" checked={!exclude.includes(area.id)} onChange={() => toggle(area.id)} />
                            {T(`a_${area.id}` as ImportKey)}
                            {countBadge(area.id)}
                          </label>
                        ))}
                      </div>
                    </div>
                  );
                })}
                <div className="hms-import-chips">
                  <label className={exclude.includes("revisar") ? "is-off" : ""}>
                    <input type="checkbox" checked={!exclude.includes("revisar")} onChange={() => toggle("revisar")} />
                    {T("review")}
                    {countBadge("revisar")}
                  </label>
                </div>
                {focusArea && examplesFor(preview, focusArea) ? (
                  <p className="hms-import-examples" role="status">
                    {T("examples", { x: examplesFor(preview, focusArea) })}
                  </p>
                ) : null}
                <div className="hms-import-world is-protected">
                  <span className="hms-import-world-head">
                    <ShieldCheck size={14} /> <b>{T("protectedTitle")}</b> · {T("protectedSub")}
                  </span>
                  <p className="hms-import-protected-note">
{T("protectedNote")}
                  </p>
                  <div className="hms-import-chips">
                    {PROTECTED.map((item) => {
                      const key = PROTECT + item.id;
                      return (
                        <label key={key} className={exclude.includes(key) ? "is-off" : ""}>
                          <input type="checkbox" checked={!exclude.includes(key)} onChange={() => toggle(key)} />
                          {T(`p_${item.id}` as ImportKey)}
                          {countBadge(key)}
                        </label>
                      );
                    })}
                  </div>
                </div>
                <p className="hms-import-social-list">
                  {T("socialList")}{" "}
                  {(Object.keys(preview?.social_platforms ?? {}).length
                    ? Object.keys(preview?.social_platforms ?? {})
                    : SOCIAL_LIST
                  ).join(" · ")}
                </p>
              </section>
            ) : null}

            {choice === "custom" && plan && exclude.some((id) => !id.startsWith(PROTECT)) ? (
              <p className="hms-import-plan" data-testid="import-plan">
                {T("planSummary", {
                  n: `${approx}${estimate(plan.to_process, preview?.scale ?? 1).toLocaleString()}`,
                  s: `${approx}${estimate(plan.selected, preview?.scale ?? 1).toLocaleString()}`,
                  p: `${approx}${estimate(plan.protected, preview?.scale ?? 1).toLocaleString()}`,
                  x: `${approx}${estimate(plan.excluded, preview?.scale ?? 1).toLocaleString()}`,
                })}
              </p>
            ) : null}

            <div className="hms-import-actions">
              <button
                type="button"
                className="secondary"
                onClick={onClose}
              >
{T("cancel")}
              </button>
              <button
                type="button"
                disabled={starting}
                onClick={() => void start("initial")}
              >
                {starting ? (
                  <LoaderCircle className="app-spin" size={20} />
                ) : (
                  <Sparkles size={20} />
                )}
                {starting
                  ? T("starting")
                  : choice === "custom" && exclude.some((id) => !id.startsWith(PROTECT))
                    ? plan
                      ? T("startChosenN", { n: `${approx}${estimate(plan.to_process, preview?.scale ?? 1).toLocaleString()}` })
                      : T("startChosen")
                    : isInventoryDeferred(inventory) && !(inventory.eligible_messages > 0)
                      ? T("startAllUnknown")
                      : T("startAll", { n: inventory.eligible_messages.toLocaleString() })}
              </button>
            </div>
          </>
        ) : null}

        {screen === "progress" && status && progress ? (
          <section className="hms-processing">
            <header>
              <span className="hms-import-kicker">Donexto · Do Next To…</span>
              <h2 id="hms-import-title">
                {status.phase === "classifying"
                  ? T("organizing")
                  : T("downloadingMail")}
              </h2>
              <p>
{T("keepsRunning")}
              </p>
            </header>

            <ImportInstallerSteps status={status} />

            <div className="hms-progress-block">
              <div className="hms-progress-heading">
                <span>{T("download")}</span>
                <strong>
                  {progress.downloaded.toLocaleString()}
                  {` ${T("of")} `}
                  {progress.expected
                    ? progress.expected.toLocaleString()
                    : "…"}
                </strong>
              </div>
              <div className="hms-progress-track">
                <span
                  style={{
                    width: `${progress.download_percent}%`,
                  }}
                />
              </div>
              <small>{T("completed", { p: progress.download_percent })}</small>
            </div>

            <div className="hms-progress-block">
              <div className="hms-progress-heading">
                <span>{T("classification")}</span>
                <strong>
                  {progress.classified.toLocaleString()}
                  {` ${T("analyzed")}`}
                </strong>
              </div>
              <div className="hms-progress-track is-classification">
                <span
                  style={{
                    width: `${progress.classification_percent}%`,
                  }}
                />
              </div>
              <small>
                {progress.created_cases.toLocaleString()} {T("newCases")}
                {" · "}
                {progress.without_case.toLocaleString()} {T("withoutCase")}
              </small>
            </div>

            <div className="hms-live-categories">
              {Object.entries(progress.categories).map(
                ([key, value]) => (
                  <article key={key}>
                    <span>{importCategoryLabel(language, key)}</span>
                    <strong>{value.toLocaleString()}</strong>
                  </article>
                ),
              )}
            </div>

            {progress.errors > 0 ? (
              <div className="hms-import-error">
                <AlertTriangle size={20} />
                <span>
{T("incidents", { n: progress.errors })}
                </span>
              </div>
            ) : null}
          </section>
        ) : null}

        {screen === "ready" && status ? (
          <section className="hms-import-ready">
            <CheckCircle2 size={48} />
            <span className="hms-import-kicker">{T("readyKicker")}</span>
            <h2 id="hms-import-title">
{T("readyTitle")}
            </h2>
            <p>
{T("readyBody")}
            </p>
            {status.cap_reached ? (
              <p className="hms-import-line">
                {`Se importaron los últimos ${(status.max_emails_cap || 12000).toLocaleString("es-MX")} correos más recientes. Los correos nuevos seguirán llegando normalmente.`}
              </p>
            ) : null}

            <div className="hms-ready-stats">
              <article>
                <span>{T("downloaded")}</span>
                <strong>
                  {status.progress.downloaded.toLocaleString()}
                </strong>
              </article>
              <article>
                <span>{T("classified")}</span>
                <strong>
                  {status.progress.classified.toLocaleString()}
                </strong>
              </article>
              <article>
                <span>{T("newCasesTitle")}</span>
                <strong>
                  {status.progress.created_cases.toLocaleString()}
                </strong>
              </article>
              <article>
                <span>{T("withoutCaseTitle")}</span>
                <strong>
                  {status.progress.without_case.toLocaleString()}
                </strong>
              </article>
            </div>

            <div className="hms-import-actions">
              <button
                type="button"
                className="secondary"
                onClick={onClose}
              >
{T("backToDashboard")}
              </button>
              <button
                type="button"
                disabled={starting}
                onClick={() => void start("incremental")}
              >
                {starting ? (
                  <LoaderCircle className="app-spin" size={20} />
                ) : (
                  <RefreshCw size={20} />
                )}
                {starting
                  ? T("searchingNew")
                  : T("downloadNew")}
              </button>
            </div>
          </section>
        ) : null}

        {screen === "fallback" ? (
          <section className="hms-import-ready" data-testid="guided-import-fallback">
            <AlertTriangle size={48} />
            <h2 id="hms-import-title">{T("fallbackTitle")}</h2>
            <p>{T("fallbackBody")}</p>
            <div className="hms-import-actions">
              <button type="button" className="secondary" onClick={onClose}>
                {T("cancel")}
              </button>
              <button
                type="button"
                disabled={retryingLoad || starting}
                onClick={() => void retryInitialize()}
              >
                {retryingLoad ? <LoaderCircle className="app-spin" size={20} /> : <RefreshCw size={20} />}
                {retryingLoad ? T("checking") : T("checkAgain")}
              </button>
            </div>
          </section>
        ) : null}

        {screen === "failed" && status ? (
          <section className="hms-import-ready is-failed">
            <AlertTriangle size={48} />
            <span>{T("reviewNeeded")}</span>
            <h2 id="hms-import-title">
              {status.failure?.reconnect_required
                ? T("reconnectTitle")
                : isPausedDownload(status)
                  ? T("pausedTitle")
                  : T("failedTitle")}
            </h2>
            <p data-testid="import-failure-message">
              {failureCopy(status, T)}
            </p>
            <div className="hms-import-actions">
              {status.failure?.reconnect_required && onReconnect ? (
                <button
                  type="button"
                  className="secondary"
                  onClick={onReconnect}
                >
{T("reconnect")}
                </button>
              ) : null}
              <button
                type="button"
                disabled={starting}
                onClick={() => void start(
                  status.initial_import_complete ? "incremental" : "initial",
                )}
              >
                {starting ? (
                  <LoaderCircle className="app-spin" size={20} />
                ) : (
                  <RefreshCw size={20} />
                )}
                {starting
                  ? (isPausedDownload(status) ? T("resuming") : T("retrying"))
                  : (isPausedDownload(status) ? T("resume") : T("retry"))}
              </button>
            </div>
          </section>
        ) : null}
      </section>
    </div>
  );
}
