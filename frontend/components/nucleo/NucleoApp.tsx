"use client";

import { Inter } from "next/font/google";
import {
  AlertTriangle,
  ArrowUp,
  Ban,
  Bell,
  BellOff,
  CalendarDays,
  Check,
  ChevronRight,
  CircleHelp,
  LayoutGrid,
  ListChecks,
  Lock,
  LogOut,
  Mail,
  Menu,
  Mic,
  Package,
  Repeat,
  RotateCcw,
  Settings,
  Sun,
  Volume2,
  Wallet,
  X,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
  type SyntheticEvent,
} from "react";

import { useLanguage } from "@/lib/i18n/LanguageProvider";
import { localeForLanguage } from "@/lib/i18n/languages";
import { hmsJson, HmsApiError } from "@/lib/hmsApi";
import { ALERT_PHRASE, nx, type NxKey } from "@/lib/nucleo/copy";
import { askLocal, needsActionToday, summaryParts, type AskResult } from "@/lib/nucleo/commandCenter";
import {
  areaChip,
  buildLifeItems,
  isOpenStatus,
  BRAIN_V1_STATUSES,
  urgencyOf,
  type InboxCase,
  type InboxThread,
  type LifeAreaId,
  type LifeItem,
} from "@/lib/nucleo/lifeAreas";
import {
  DEFAULT_PREFS,
  mergePrefs,
  readLocalPrefs,
  themeAttribute,
  writeLocalPrefs,
  type AlertRuleKind,
  type NucleoPrefs,
  type NucleoTheme,
} from "@/lib/nucleo/prefs";
import { prefsAfterEdit, prefsAfterLoad } from "@/lib/nucleo/prefsSync";
import { browserName, detectDevice } from "@/lib/nucleo/platform";
import {
  deactivatePush,
  enableWebPush,
  loadPushStatus,
  markPushRead,
  sendTestPush,
  type AppNotification,
  type PushDevice,
} from "@/lib/nucleo/pushClient";
import { itemMatchesRules } from "@/lib/nucleo/rules";
import { playAlertTone, previewNotificationTone, speakText, stopSpeaking, vibrateDevice } from "@/lib/nucleo/speech";
import { supabase } from "@/lib/supabase";
import { shouldShowImportBanner } from "@/lib/nucleo/importUiState";
import { ImportMiniProgress } from "@/components/ImportMiniProgress";
import { NOTICE_TEXT, progressLang } from "@/lib/importProgressView";
import { useOptionalLanguage } from "@/lib/i18n/LanguageProvider";

import { AttachmentList } from "@/components/nucleo/AttachmentList";
import { CommandCenter, areaLabel } from "@/components/nucleo/CommandCenter";
import { AgendaPanel, AlertsAC, CategoriesAC, LoadNotice, PendingAC, TodayAC, type LoadState } from "@/components/nucleo/DashboardAC";
import { MailInbox } from "@/components/MailInbox";
import "@/components/mail-inbox.css";
import {
  pendingItems,
  todayEntries,
  tr,
  unifiedAlerts,
  type CategoryId,
  type DownloadIssue,
  type PendingFilter,
} from "@/lib/nucleo/dashboardV3";
import {
  applyDone,
  markDoneIds,
  nextoSwitch,
  pruneSnooze,
  suggestions as buildSuggestions,
  unmarkDoneIds,
  type AgendaItem,
  type Suggestion,
} from "@/lib/nucleo/dashboardAC";
import { dx, type DashKey } from "@/lib/nucleo/dashboardCopy";
import { Nexto } from "@/components/nucleo/Nexto";
import { InstallBanner } from "@/components/pwa/InstallBanner";
import { installTextsFrom } from "@/components/pwa/installTexts";
import { NextoDock } from "@/components/nucleo/NextoDock";
import { NEXTO_BLOCKING_SELECTOR, nextoVisible, readNextoHidden, writeNextoHidden } from "@/lib/nucleo/nextoVisibility";
import { DismissibleNotice, NoticeCloseButton } from "@/components/FloatingNotice";
import { TopTen } from "@/components/nucleo/TopTen";
import { localizeItems } from "@/lib/nucleo/explain";
import { groupLifeItems } from "@/lib/nucleo/grouping";
import { insightExcerpts, insightLine, type MailInsight } from "@/lib/nucleo/insights";
import { isClosedStatus, runCaseAction, snoozeUntil, type CaseAction } from "@/lib/nucleo/caseActions";
import {
  OPEN_GATE,
  canAutoHelp,
  gateAfterClose,
  gateAfterRobot,
  gateAfterTyping,
  isTypingTarget,
  type BubbleGate,
} from "@/lib/nucleo/nextoDock";
import { rankTopTen, shouldShowTopTen, type TopItem } from "@/lib/nucleo/topTen";
import { helpEntry, helpForKey, type HelpTarget } from "@/lib/nucleo/helpKb";
import { detectInstallPlatform, installIdFor, routeQuestion, type HelpContext, type HelpRoute, type InstallPlatformId } from "@/lib/nucleo/helpRouter";
import { HelpAnswer, HelpPanel } from "@/components/nucleo/HelpPanel";
import { cleanDisplayText, stripCssNoise } from "@/lib/nucleo/cleanText";
import { Onboarding } from "@/components/nucleo/Onboarding";
import type { PushOnboardingState } from "@/lib/nucleo/onboardingGate";
import { SettingsView, type SettingsTab } from "@/components/nucleo/SettingsView";

import "./nucleo.css";
import "./shell.css";
import { useModalClose } from "@/hooks/useModalClose";
import { ModalCloseButton } from "@/components/ModalCloseButton";

const inter = Inter({ subsets: ["latin"], display: "swap" });

function mergeBy<T>(current: T[], next: T[], key: (row: T) => string): T[] {
  const map = new Map(current.map((row) => [key(row), row]));
  for (const row of next) map.set(key(row), row);
  return Array.from(map.values());
}

/** "Traer correo nuevo" progress/result, owned by the page. */
/** Result of hecho / posponer / reabrir, shown as a fixed toast. */
type CaseNote = { tone: "ok" | "error"; text: string; action?: { label: string; run: () => void } };

export type MailSyncState =
  | { phase: "idle" }
  | { phase: "running"; downloaded?: number }
  | { phase: "done"; inserted: number; createdCases?: number }
  | { phase: "error"; reason: "auth" | "failed" | "timeout"; message?: string };

type ViewId = "today" | "areas" | "money" | "orders" | "subs" | "alerts" | "settings" | "categories" | "payments" | "security" | "pending" | "agenda" | "mail";
type StatusFilter = "open" | "done" | "all" | "high" | "review" | "scheduled" | "no_action";

export type NucleoAppProps = {
  userId: string;
  email: string;
  name: string;
  connected: boolean;
  mailboxEmail: string | null;
  provider: string | null;
  syncing: boolean;
  yahooPending: boolean;
  gmailPending: boolean;
  showPlan: boolean;
  planBusy: boolean;
  planNotice: string | null;
  importPending: boolean;
  onSignOut: () => void;
  onConnect: () => void;
  onRefreshMail: () => void;
  downloadIssue?: DownloadIssue;
  onOpenInbox: (messageId?: string | null) => void;
  onOpenImport: () => void;
  onPlan: () => void;
  mailSync?: MailSyncState;
  onMailSyncDismiss?: () => void;
  /** Correo automático: avisa el intervalo elegido (minutos). */
  onAutoRefreshMinutes?: (minutes: number) => void;
  /** Another modal (import wizard, mailbox picker, inbox) is open. */
  overlayOpen?: boolean;
  /** Avisa si el paso de notificaciones está por decidirse, abierto o terminado. */
  onPushOnboardingState?: (state: PushOnboardingState) => void;
  preview?: boolean;
  previewScreen?: "today" | "settings" | "onboarding";
  previewTheme?: NucleoTheme;
  fixtureItems?: LifeItem[];
  /** Vista previa: fechas de agenda sintéticas. */
  fixtureAgenda?: AgendaItem[];
  /** Vista previa: forzar el tablero anterior (captura "antes"). */
  legacyDashboard?: boolean;
};

const NAV: Array<{ id: ViewId; icon: typeof Sun; label: NxKey }> = [
  { id: "today", icon: Sun, label: "navToday" },
  { id: "areas", icon: LayoutGrid, label: "navAreas" },
  { id: "money", icon: Wallet, label: "navMoney" },
  { id: "orders", icon: Package, label: "navOrders" },
  { id: "subs", icon: Repeat, label: "navSubs" },
  { id: "alerts", icon: Bell, label: "navAlerts" },
  { id: "settings", icon: Settings, label: "navSettings" },
];

/** Tablero A+C: máximo 6 opciones (NEW_DASHBOARD_ENABLED). */
const NAV_AC: Array<{ id: ViewId; icon: typeof Sun; label: DashKey }> = [
  { id: "today", icon: Sun, label: "navToday" },
  { id: "pending", icon: ListChecks, label: "navPending" },
  { id: "agenda", icon: CalendarDays, label: "navAgenda" },
  { id: "mail", icon: Mail, label: "navMail" },
  { id: "categories", icon: LayoutGrid, label: "navCategories" },
  { id: "settings", icon: Settings, label: "navSettings" },
];
const LEGACY_TO_AC: Partial<Record<ViewId, ViewId>> = { areas: "categories", money: "payments", subs: "payments" };
const AC_TO_LEGACY: Partial<Record<ViewId, ViewId>> = { categories: "areas", payments: "money", security: "alerts", pending: "areas", agenda: "today", mail: "today" };

export function NucleoApp(props: NucleoAppProps) {
  const { language, setLanguage } = useLanguage();
  const t = useCallback(
    (key: NxKey, vars?: Record<string, string | number>) => nx(language, key, vars),
    [language],
  );
  const d = useCallback(
    (key: DashKey, vars?: Record<string, string | number>) => dx(language, key, vars),
    [language],
  );
  const [prefs, setPrefs] = useState<NucleoPrefs>(() => {
    const local = readLocalPrefs(props.userId) ?? DEFAULT_PREFS;
    return props.previewTheme ? { ...local, theme: props.previewTheme } : local;
  });
  const [view, setView] = useState<ViewId>(props.previewScreen === "settings" ? "settings" : "today");
  const [settingsTab, setSettingsTab] = useState<SettingsTab>("appearance");
  // Robot guía oculto solo en este dispositivo (localStorage por usuario; no va al servidor).
  const [nextoHiddenLocally, setNextoHiddenLocally] = useState(false);
  // Las preferencias locales solo existen en el navegador: Nexto aparece después de hidratar.
  const [nextoReady, setNextoReady] = useState(false);
  useEffect(() => {
    const frame = window.requestAnimationFrame(() => {
      let storage: Storage | null = null;
      try {
        storage = window.localStorage;
      } catch {
        storage = null;
      }
      setNextoHiddenLocally(readNextoHidden(storage, props.userId));
      setNextoReady(true);
    });
    return () => window.cancelAnimationFrame(frame);
  }, [props.userId]);
  const setNextoHidden = (hidden: boolean) => {
    setNextoHiddenLocally(hidden);
    let storage: Storage | null = null;
    try {
      storage = window.localStorage;
    } catch {
      storage = null;
    }
    writeNextoHidden(storage, props.userId, hidden);
  };
  const [rawItems, setItems] = useState<LifeItem[]>(props.fixtureItems ?? []);
  // Plain-language headlines in the UI language (rule-based, see explain.ts).
  // Hecho persistente también para correos sin caso (prefs.doneItems, guardado en el servidor).
  const items = useMemo(
    () => applyDone(groupLifeItems(localizeItems(rawItems, language)), prefs.doneItems),
    [rawItems, language, prefs.doneItems],
  );
  const [loading, setLoading] = useState(!props.preview);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [askHits, setAskHits] = useState<AskResult | null>(null);
  const [askRoute, setAskRoute] = useState<HelpRoute | null>(null);
  const [helpOpen, setHelpOpen] = useState(false);
  const [panelRoute, setPanelRoute] = useState<HelpRoute | null>(null);
  const [panelHits, setPanelHits] = useState<AskResult | null>(null);
  const helpContext = useRef<HelpContext>(null);
  const [pendingFocus, setPendingFocus] = useState<string | null>(null);
  const [caseId, setCaseId] = useState<string | null>(null);
  const [areaFilter, setAreaFilter] = useState<LifeAreaId | "all">("all");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("open");
  const [drawer, setDrawer] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [shortcuts, setShortcuts] = useState(false);
  const [snoozeFor, setSnoozeFor] = useState<string | null>(null);
  const [bubble, setBubble] = useState<{ title: string; body: string } | null>(null);
  const [caption, setCaption] = useState<string | null>(null);
  const [flash, setFlash] = useState<string | null>(null);
  const [onboard, setOnboard] = useState(props.previewScreen === "onboarding");
  const [pushBusy, setPushBusy] = useState(false);
  const [pushMessage, setPushMessage] = useState<string | null>(null);
  const [devices, setDevices] = useState<PushDevice[]>([]);
  const [notes, setNotes] = useState<AppNotification[]>([]);
  const [localEndpoint, setLocalEndpoint] = useState<string | null>(null);
  const [ruleKind, setRuleKind] = useState<AlertRuleKind>("sender");
  const [ruleValue, setRuleValue] = useState("");
  const [toast, setToast] = useState<string | null>(null);
  const [caseNote, setCaseNote] = useState<CaseNote | null>(null);
  // Tablero A+C (interruptor NEW_DASHBOARD_ENABLED en el backend; encendido por omisión).
  const [newDash, setNewDash] = useState(!props.legacyDashboard);
  const [agenda, setAgenda] = useState<AgendaItem[]>(props.fixtureAgenda ?? []);
  const [agendaExtraction, setAgendaExtraction] = useState(Boolean(props.fixtureAgenda?.length));
  const [agendaLoading, setAgendaLoading] = useState(false);
  const [agendaSheet, setAgendaSheet] = useState(false);
  // DON-93: Escape cierra la hoja de agenda y el cuadro de atajos (el de hasta arriba primero).
  useModalClose(() => setAgendaSheet(false), { enabled: agendaSheet });
  const shortcutsClose = useModalClose(() => setShortcuts(false), { enabled: shortcuts });
  const [catArea, setCatArea] = useState<CategoryId | null>(null);
  const [agendaError, setAgendaError] = useState(false);
  const [pendingFilter, setPendingFilter] = useState<PendingFilter>("open");
  const [pendingCategory, setPendingCategory] = useState<CategoryId | "all">("all");
  const [mailRequest, setMailRequest] = useState<{ seq: number; messageId: string | null; search: string }>({ seq: 0, messageId: null, search: "" });
  const [dismissedSug, setDismissedSug] = useState<string[]>([]);
  const [clock, setClock] = useState(() => Date.now());
  const [prefsReady, setPrefsReady] = useState(Boolean(props.preview));
  const [topOpen, setTopOpen] = useState(false);
  const [typing, setTyping] = useState(false);
  const [muted, setMuted] = useState(false);
  const gateRef = useRef<BubbleGate>(OPEN_GATE);

  useEffect(() => {
    const timer = window.setInterval(() => setClock(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, []);
  const askRef = useRef<HTMLInputElement>(null);
  const hoverTimer = useRef<number | null>(null);
  const lastHelpNode = useRef<HTMLElement | null>(null);
  // Taps emulate mouseover/focus; hover-help is for mouse users only.
  const lastTouchAt = useRef(0);
  const explainedNode = useRef<HTMLElement | null>(null);
  const highlightTimer = useRef<number | null>(null);
  const seenRef = useRef<Set<string> | null>(null);
  const device = useMemo(() => detectDevice(), []);
  const locale = localeForLanguage(language);

  const hydratedRef = useRef(Boolean(props.preview));
  const dirtyRef = useRef(false);
  const saveTimer = useRef<number | null>(null);

  const uploadPrefs = useCallback((next: NucleoPrefs) => {
    if (props.preview) return;
    if (saveTimer.current !== null) window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => {
      saveTimer.current = null;
      void hmsJson("/api/hms/preferences", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ preferences: next }),
      }).catch(() => undefined);
    }, 500);
  }, [props.preview]);

  useEffect(() => () => {
    if (saveTimer.current !== null) window.clearTimeout(saveTimer.current);
  }, []);

  const onAutoRefreshMinutes = props.onAutoRefreshMinutes;
  useEffect(() => {
    onAutoRefreshMinutes?.(prefs.autoRefreshMinutes);
  }, [onAutoRefreshMinutes, prefs.autoRefreshMinutes]);

  const updatePrefs = useCallback((changed: NucleoPrefs) => {
    // Solo una elección guardada por el usuario activa Nexto (DON-100).
    const guide = changed.guide === true;
    const next = { ...changed, guide, guideOptIn: guide };
    setPrefs(next);
    writeLocalPrefs(props.userId, next);
    if (prefsAfterEdit({ hydrated: hydratedRef.current }) === "upload") {
      uploadPrefs(next);
      return;
    }
    dirtyRef.current = true;
  }, [props.userId, uploadPrefs]);

  useEffect(() => {
    if (props.preview) return;
    let cancelled = false;
    void hmsJson<{ preferences: unknown }>("/api/hms/preferences", { cache: "no-store" })
      .then((payload) => {
        if (cancelled) return;
        const action = prefsAfterLoad({
          dirty: dirtyRef.current,
          hasServer: Boolean(payload?.preferences),
        });
        hydratedRef.current = true;
        setPrefsReady(true);
        if (action === "apply-server" && payload?.preferences) {
          const local = readLocalPrefs(props.userId);
          const server = payload.preferences as Partial<NucleoPrefs>;
          const merged = mergePrefs({ ...local, ...server, top10SeenAt: server.top10SeenAt || local?.top10SeenAt || null });
          setPrefs(merged);
          writeLocalPrefs(props.userId, merged);
          return;
        }
        if (action === "upload") {
          dirtyRef.current = false;
          const local = readLocalPrefs(props.userId);
          if (local) uploadPrefs(local);
        }
      })
      .catch(() => {
        if (cancelled) return;
        hydratedRef.current = true;
        setPrefsReady(true);
        if (!dirtyRef.current) return;
        dirtyRef.current = false;
        const local = readLocalPrefs(props.userId);
        if (local) uploadPrefs(local);
      });
    return () => {
      cancelled = true;
    };
  }, [props.preview, props.userId, uploadPrefs]);

  const [loadState, setLoadState] = useState<LoadState>({
    casesLoaded: 0, casesTotal: 0, threadsLoaded: 0, threadsTotal: 0, threadsError: false, busy: false, error: null,
  });
  const pageData = useRef<{ cases: InboxCase[]; threads: InboxThread[]; caseOffset: number; threadOffset: number }>({
    cases: [], threads: [], caseOffset: 0, threadOffset: 0,
  });
  const loadGeneration = useRef(0);
  const moreBusy = useRef(false);
  const stopLoading = useRef(false);
  const wantedPages = useRef({ cases: 200, threads: 80 });

  const loadItems = useCallback(async () => {
    const generation = ++loadGeneration.current;
    moreBusy.current = false;
    if (props.preview) {
      setItems(props.fixtureItems ?? []);
      setLoading(false);
      return;
    }
    if (!props.connected) {
      setItems([]);
      pageData.current = { cases: [], threads: [], caseOffset: 0, threadOffset: 0 };
      setLoadState({ casesLoaded: 0, casesTotal: 0, threadsLoaded: 0, threadsTotal: 0, threadsError: false, busy: false, error: null });
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const [casePayload, threadResult] = await Promise.all([
        hmsJson<{ cases: InboxCase[]; total?: number }>("/api/hms/cases?limit=200", { cache: "no-store" }),
        hmsJson<{ conversations: InboxThread[]; total?: number }>("/api/hms/messages/threads?limit=80", { cache: "no-store" })
          .then((data) => ({ ok: true as const, data }))
          .catch(() => ({ ok: false as const, data: { conversations: [] as InboxThread[], total: 0 } })),
      ]);
      if (generation !== loadGeneration.current) return;
      let cases = [...(casePayload.cases ?? [])];
      let caseOffset = cases.length;
      let casesTotal = casePayload.total ?? cases.length;
      let threads = [...(threadResult.data.conversations ?? [])];
      let threadOffset = threads.length;
      let threadsTotal = threadResult.data.total ?? threads.length;
      let partialError: string | null = null;
      try {
        while (caseOffset < Math.min(wantedPages.current.cases, casesTotal)) {
          const next = await hmsJson<{ cases: InboxCase[]; total?: number }>(
            "/api/hms/cases?limit=200&offset=" + caseOffset, { cache: "no-store" },
          );
          if (generation !== loadGeneration.current) return;
          const rows = next.cases ?? [];
          if (!rows.length) { casesTotal = cases.length; break; }
          caseOffset += rows.length;
          cases = mergeBy(cases, rows, (row) => row.id);
          casesTotal = next.total ?? casesTotal;
        }
        if (threadResult.ok) {
          while (threadOffset < Math.min(wantedPages.current.threads, threadsTotal)) {
            const next = await hmsJson<{ conversations: InboxThread[]; total?: number }>(
              "/api/hms/messages/threads?limit=100&offset=" + threadOffset, { cache: "no-store" },
            );
            if (generation !== loadGeneration.current) return;
            const rows = next.conversations ?? [];
            if (!rows.length) { threadsTotal = threads.length; break; }
            threadOffset += rows.length;
            threads = mergeBy(threads, rows, (row) => row.latest_message_id);
            threadsTotal = next.total ?? threadsTotal;
          }
        }
      } catch {
        if (generation !== loadGeneration.current) return;
        partialError = tr(language, "No se pudieron cargar todas las páginas. Inténtalo de nuevo.", "Some pages could not be loaded. Try again.");
      }
      if (generation !== loadGeneration.current) return;
      if (!threadResult.ok) {
        threads = pageData.current.threads;
        threadOffset = pageData.current.threadOffset;
        threadsTotal = threads.length;
      }
      pageData.current = { cases, threads, caseOffset, threadOffset };
      setItems(buildLifeItems(cases, threads));
      setLoadState({
        casesLoaded: cases.length,
        casesTotal: Math.max(casesTotal, cases.length),
        threadsLoaded: threads.length,
        threadsTotal: Math.max(threadsTotal, threads.length),
        threadsError: !threadResult.ok,
        busy: false,
        error: partialError,
      });
      setError(null);
    } catch (reason) {
      if (generation !== loadGeneration.current) return;
      setLoadState((current) => ({ ...current, busy: false }));
      setError(reason instanceof Error ? reason.message : t("loadError"));
    } finally {
      if (generation === loadGeneration.current) setLoading(false);
    }
  }, [language, props.connected, props.fixtureItems, props.preview, t]);

  async function loadMore(kind: "cases" | "all" | "threads") {
    if (moreBusy.current || loading || props.preview || !props.connected) return;
    const generation = loadGeneration.current;
    moreBusy.current = true;
    stopLoading.current = false;
    setLoadState((current) => ({ ...current, busy: true, error: null }));
    let casesTotal = loadState.casesTotal;
    let threadsTotal = loadState.threadsTotal;
    let failure: string | null = null;
    try {
      do {
        const data = pageData.current;
        if (kind === "threads") {
          const next = await hmsJson<{ conversations: InboxThread[]; total?: number }>(
            "/api/hms/messages/threads?limit=100&offset=" + data.threadOffset, { cache: "no-store" },
          );
          if (generation !== loadGeneration.current) return;
          const rows = next.conversations ?? [];
          const threads = mergeBy(data.threads, rows, (row) => row.latest_message_id);
          pageData.current = { ...data, threads, threadOffset: data.threadOffset + rows.length };
          threadsTotal = rows.length ? next.total ?? threads.length : threads.length;
          wantedPages.current.threads = pageData.current.threadOffset;
        } else {
          const next = await hmsJson<{ cases: InboxCase[]; total?: number }>(
            "/api/hms/cases?limit=200&offset=" + data.caseOffset, { cache: "no-store" },
          );
          if (generation !== loadGeneration.current) return;
          const rows = next.cases ?? [];
          const cases = mergeBy(data.cases, rows, (row) => row.id);
          pageData.current = { ...data, cases, caseOffset: data.caseOffset + rows.length };
          casesTotal = rows.length ? next.total ?? cases.length : cases.length;
          wantedPages.current.cases = pageData.current.caseOffset;
        }
        const rebuilt = buildLifeItems(pageData.current.cases, pageData.current.threads);
        // Conserva los cambios locales (Hecho, Descartar) de los elementos ya cargados.
        setItems((current) => {
          const existing = new Map(current.map((item) => [item.id, item]));
          return rebuilt.map((item) => existing.get(item.id) ?? item);
        });
        const done = kind === "threads"
          ? pageData.current.threads.length >= threadsTotal
          : pageData.current.cases.length >= casesTotal;
        const c = pageData.current;
        setLoadState((current) => ({
          ...current,
          casesLoaded: c.cases.length,
          casesTotal: Math.max(casesTotal, c.cases.length),
          threadsLoaded: c.threads.length,
          threadsTotal: Math.max(threadsTotal, c.threads.length),
        }));
        if (done || kind !== "all" || stopLoading.current) break;
      } while (generation === loadGeneration.current);
    } catch {
      failure = tr(language, "No se pudo cargar más. Lo que ya ves se conserva; inténtalo de nuevo.", "Could not load more. What you already see is kept; try again.");
    } finally {
      if (generation === loadGeneration.current) {
        moreBusy.current = false;
        setLoadState((current) => ({ ...current, busy: false, error: failure }));
      }
    }
  }

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadItems();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [loadItems]);

  useEffect(() => {
    if (props.preview) return;
    let cancelled = false;
    void hmsJson<{ new_dashboard?: boolean; agenda_extraction?: boolean }>("/api/hms/agenda/flags", { cache: "no-store" })
      .then((payload) => {
        if (cancelled) return;
        const on = payload.new_dashboard !== false;
        setNewDash(on);
        setAgendaExtraction(Boolean(payload.agenda_extraction));
        if (!on) setView((current) => AC_TO_LEGACY[current] ?? current);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [props.preview]);

  const loadAgenda = useCallback(async () => {
    if (props.preview || !props.connected) return;
    setAgendaLoading(true);
    try {
      const payload = await hmsJson<{ items?: AgendaItem[]; extraction?: boolean }>("/api/hms/agenda", { cache: "no-store" });
      setAgenda(payload.items ?? []);
      setAgendaExtraction(Boolean(payload.extraction));
      setAgendaError(false);
    } catch {
      setAgendaError(true);
    } finally {
      setAgendaLoading(false);
    }
  }, [props.connected, props.preview]);

  useEffect(() => {
    if (!newDash) return;
    const timer = window.setTimeout(() => {
      void loadAgenda();
    }, 0);
    window.addEventListener("hms:data-changed", loadAgenda);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("hms:data-changed", loadAgenda);
    };
  }, [loadAgenda, newDash]);

  useEffect(() => {
    if (props.preview) return;
    const refresh = () => {
      void loadItems();
    };
    window.addEventListener("hms:data-changed", refresh);
    window.addEventListener("hms:classification-complete", refresh);
    return () => {
      window.removeEventListener("hms:data-changed", refresh);
      window.removeEventListener("hms:classification-complete", refresh);
    };
  }, [loadItems, props.preview]);

  const refreshPush = useCallback(async () => {
    if (props.preview) return;
    try {
      const payload = await loadPushStatus();
      setDevices(payload.status.subscriptions ?? []);
      setNotes(payload.notifications);
      setLocalEndpoint(payload.endpoint);
    } catch {
      /* push is optional until the mailbox session is ready */
    }
  }, [props.preview]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void refreshPush();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [refreshPush]);

  const [onboardDecided, setOnboardDecided] = useState(
    Boolean(props.preview || prefs.pushOnboardingCompletedAt),
  );
  const onPushOnboardingState = props.onPushOnboardingState;
  useEffect(() => {
    onPushOnboardingState?.(onboard ? "open" : onboardDecided ? "done" : "pending");
  }, [onboard, onboardDecided, onPushOnboardingState]);

  useEffect(() => {
    if (props.preview || prefs.pushOnboardingCompletedAt) return;
    let cancelled = false;
    void supabase.auth.getUser().then(({ data }) => {
      if (cancelled) return;
      const created = data.user?.created_at;
      const done = data.user?.user_metadata?.nucleo_push_onboarding;
      if (!done && created) {
        const age = Date.now() - new Date(created).getTime();
        if (age >= 0 && age < 1000 * 60 * 60 * 72) setOnboard(true);
      }
      setOnboardDecided(true);
    }).catch(() => {
      if (!cancelled) setOnboardDecided(true);
    });
    return () => {
      cancelled = true;
    };
  }, [prefs.pushOnboardingCompletedAt, props.preview]);

  useEffect(() => {
    if (!prefs.soundEnabled) return;
    const fresh = items.filter((item) => itemMatchesRules(item, prefs.alertRules));
    if (seenRef.current === null) {
      seenRef.current = new Set(items.map((item) => item.id));
      return;
    }
    const newcomers = fresh.filter((item) => !seenRef.current?.has(item.id));
    items.forEach((item) => seenRef.current?.add(item.id));
    if (newcomers.length === 0) return;
    void playAlertTone(language, prefs.volume);
    if (prefs.vibrate) vibrateDevice([80, 40, 80, 40, 160]);
    if (prefs.flash) setFlash(newcomers[0]?.line || t("flashLive"));
    if (prefs.captions) setCaption(newcomers[0]?.line || ALERT_PHRASE[language]);
  }, [items, language, prefs.alertRules, prefs.captions, prefs.flash, prefs.soundEnabled, prefs.vibrate, prefs.volume, t]);

  useEffect(() => {
    if (!flash) return;
    const timer = window.setTimeout(() => setFlash(null), 4000);
    return () => window.clearTimeout(timer);
  }, [flash]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      const typing = target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT");
      if (event.key === "Escape") {
        stopSpeaking();
        closeBubble();
        setShortcuts(false);
        setSnoozeFor(null);
        setAskHits(null);
        setAskRoute(null);
        setDrawer(false);
      }
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        askRef.current?.focus();
      }
      if (!typing && event.key === "?") setShortcuts(true);
    }
    function onMessage(event: MessageEvent) {
      if (event.data?.type !== "donexto-alert") return;
      if (prefs.soundEnabled) void playAlertTone(language, prefs.volume);
      if (prefs.captions) setCaption(String(event.data.body || event.data.title || ""));
      if (prefs.flash) setFlash(String(event.data.title || t("flashLive")));
    }
    window.addEventListener("keydown", onKey);
    navigator.serviceWorker?.addEventListener("message", onMessage);
    return () => {
      window.removeEventListener("keydown", onKey);
      navigator.serviceWorker?.removeEventListener("message", onMessage);
    };
  }, [language, prefs.captions, prefs.flash, prefs.soundEnabled, prefs.volume, t]);

  /** Title/body for an element with `data-help-key` (5-language KB) or inline `data-help`. */
  const describe = useCallback((node: HTMLElement | null): { title: string; body: string } | null => {
    if (!node) return null;
    const copy = helpForKey(node.dataset.helpKey, language);
    const title = node.dataset.helpTitle || copy?.title || "";
    const base = node.dataset.help || copy?.body || "";
    const body = [node.dataset.helpDetail, base].filter(Boolean).join(" ");
    return title || body ? { title: title || t("guideTitle"), body } : null;
  }, [language, t]);

  useEffect(() => () => {
    if (hoverTimer.current !== null) window.clearTimeout(hoverTimer.current);
  }, []);

  function onHelp(event: SyntheticEvent) {
    if (!prefs.guide || drawer || props.overlayOpen) return;
    const target = event.target as HTMLElement;
    if (isNextoBlockedByDom()) return;
    // The robot and its bubble never replace what it is saying (it explains on drop/click).
    if (target.closest(".bot-dock")) return;
    if (Date.now() - lastTouchAt.current < 1200) return;
    // Never while typing, right after the user closed the bubble, or while muted (X).
    if (isTypingTarget(target) || isTypingTarget(document.activeElement as HTMLElement | null)) return;
    if (!canAutoHelp(gateRef.current, Date.now())) return;
    const node = target.closest<HTMLElement>("[data-help-key],[data-help]");
    if (!node || node === lastHelpNode.current) return;
    if (hoverTimer.current !== null) window.clearTimeout(hoverTimer.current);
    const immediate = event.type === "focus";
    const run = () => {
      hoverTimer.current = null;
      if (isNextoBlockedByDom()) return;
      if (!canAutoHelp(gateRef.current, Date.now()) || isTypingTarget(document.activeElement as HTMLElement | null)) return;
      const help = describe(node);
      if (!help) return;
      lastHelpNode.current = node;
      setBubble(help);
    };
    if (immediate) run();
    else hoverTimer.current = window.setTimeout(run, 260);
  }

  /** X / Esc: close now and stay closed until the robot itself is hovered or dragged. */
  function closeBubble() {
    if (hoverTimer.current !== null) {
      window.clearTimeout(hoverTimer.current);
      hoverTimer.current = null;
    }
    setBubble(null);
    lastHelpNode.current = null;
    gateRef.current = gateAfterClose(gateRef.current, Date.now());
    setMuted(true);
  }

  /** The pointer reached the robot (hover / approach / drag): the guide may talk again. */
  function approachRobot() {
    const { gate, reopen } = gateAfterRobot(gateRef.current, Date.now());
    gateRef.current = gate;
    if (gate.muted) return;
    setMuted(false);
    if (reopen) setBubble(describe(document.querySelector<HTMLElement>(".bot-dock .bot")) ?? { title: t("guideTitle"), body: t("guideDragHint") });
  }

  // Typing anywhere (ask bar, rule value, any input) hides the bubble and keeps it hidden.
  useEffect(() => {
    function onFocusIn(event: FocusEvent) {
      if (!isTypingTarget(event.target as HTMLElement | null)) return;
      if (hoverTimer.current !== null) {
        window.clearTimeout(hoverTimer.current);
        hoverTimer.current = null;
      }
      gateRef.current = gateAfterTyping(gateRef.current, true, Date.now());
      setTyping(true);
      setBubble(null);
      lastHelpNode.current = null;
    }
    function onFocusOut() {
      window.setTimeout(() => {
        if (isTypingTarget(document.activeElement as HTMLElement | null)) return;
        gateRef.current = gateAfterTyping(gateRef.current, false, Date.now());
        setTyping(false);
      }, 0);
    }
    document.addEventListener("focusin", onFocusIn);
    document.addEventListener("focusout", onFocusOut);
    return () => {
      document.removeEventListener("focusin", onFocusIn);
      document.removeEventListener("focusout", onFocusOut);
    };
  }, []);

  /** Nexto was dropped (or moved with the keyboard) over an element. */
  function explainDropped(node: HTMLElement | null) {
    // Dragging the robot is an explicit request: un-mute the guide.
    gateRef.current = { ...gateRef.current, muted: false, quietUntil: 0 };
    setMuted(false);
    const help = describe(node);
    lastHelpNode.current = node;
    setBubble(help ?? { title: t("guideTitle"), body: t("guideNothing") });
    // Outline only the element Nexto is explaining right now.
    explainedNode.current?.classList.remove("nx-explained");
    explainedNode.current = node && help ? node : null;
    if (node && help) {
      node.classList.add("nx-explained");
      window.setTimeout(() => node.classList.remove("nx-explained"), 1800);
    }
  }

  /** Help answer CTA: open the view/tab and highlight the exact option. */
  function goToHelp(target: HelpTarget) {
    setAskHits(null);
    setAskRoute(null);
    setHelpOpen(false);
    setDrawer(false);
    if (target.action === "shortcuts") {
      setShortcuts(true);
      return;
    }
    if (target.action === "ask") {
      askRef.current?.focus();
      return;
    }
    if (target.action === "connect") {
      show("settings");
      setSettingsTab("mail");
      props.onConnect();
      return;
    }
    if (target.action === "import") {
      props.onOpenImport();
      return;
    }
    if (target.view) {
      if (!newDash && target.view === "mail") {
        props.onOpenInbox(null);
        return;
      }
      show(target.view);
    }
    if (newDash && target.category) {
      show("categories");
      setCatArea(target.category);
    }
    if (newDash && target.pending) {
      setPendingFilter(target.pending);
      setPendingCategory("all");
    }
    if (target.tab) setSettingsTab(target.tab);
    if (target.focus) setPendingFocus(target.focus);
  }

  useEffect(() => () => {
    if (highlightTimer.current !== null) window.clearTimeout(highlightTimer.current);
  }, []);

  useEffect(() => {
    if (!pendingFocus) return;
    let tries = 0;
    const timer = window.setInterval(() => {
      tries += 1;
      const nodes = Array.from(document.querySelectorAll<HTMLElement>(`[data-help-key="${CSS.escape(pendingFocus)}"]`));
      const visible = nodes.filter((node) => {
        const rect = node.getBoundingClientRect();
        return rect.width > 0 && rect.height > 0 && rect.right > 0 && rect.left < window.innerWidth;
      });
      // Prefer the copy inside the main area (e.g. Settings › Account › Sign out).
      const node = visible.find((item) => item.closest("main")) ?? visible[0];
      if (!node && tries < 20) return;
      window.clearInterval(timer);
      setPendingFocus(null);
      if (!node) return;
      let parent = node.parentElement;
      while (parent) {
        if (parent instanceof HTMLDetailsElement) parent.open = true;
        parent = parent.parentElement;
      }
      node.scrollIntoView({ block: "center", behavior: prefs.reducedMotion ? "auto" : "smooth" });
      const focusable = node.matches("button, a, input, select, textarea, [tabindex]") ? node : node.querySelector<HTMLElement>("button, a, input, select, textarea, [tabindex]");
      focusable?.focus({ preventScroll: true });
      node.classList.add("nx-highlight");
      // Kept in a ref: clearing pendingFocus re-runs this effect and must not cancel the removal.
      if (highlightTimer.current !== null) window.clearTimeout(highlightTimer.current);
      highlightTimer.current = window.setTimeout(() => {
        highlightTimer.current = null;
        node.classList.remove("nx-highlight");
      }, 2800);
    }, 60);
    return () => window.clearInterval(timer);
  }, [pendingFocus, prefs.reducedMotion]);

  /**
   * "Pregunta a Donexto" is a local, rule-based search over the cases and
   * threads already loaded from the user's own mailbox. No LLM, no new call.
   */
  function currentPlatform(): InstallPlatformId {
    if (typeof navigator === "undefined") return "android";
    return detectInstallPlatform(navigator.userAgent, navigator.maxTouchPoints || 0);
  }

  function routeHelp(clean: string): HelpRoute {
    const route = routeQuestion(clean, helpContext.current, currentPlatform(), view);
    helpContext.current = route.context;
    return route;
  }

  function selectedRoute(id: string): HelpRoute | null {
    const platform = currentPlatform();
    const entry = helpEntry(id === "install" ? installIdFor(platform) : id);
    if (!entry) return null;
    const title = entry.copy[language]?.title ?? entry.copy.es.title;
    const context = { topic: entry.id, question: title };
    helpContext.current = context;
    return { kind: "help", entries: [entry], suggestions: [], query: title, mailQuery: title, context, followUp: false };
  }

  function submitAsk(text: string) {
    const clean = text.trim();
    setQuery(clean);
    if (!clean) {
      setAskHits(null);
      setAskRoute(null);
      return;
    }
    const route = routeHelp(clean);
    setAskRoute(route);
    setAskHits(route.kind === "mail" || route.kind === "unknown" ? askLocal(items, route.mailQuery || clean, new Date()) : null);
  }

  function askPanel(text: string) {
    const clean = text.trim();
    if (!clean) return;
    const route = routeHelp(clean);
    setPanelRoute(route);
    setPanelHits(route.kind === "mail" || route.kind === "unknown" ? askLocal(items, route.mailQuery || clean, new Date()) : null);
  }

  function openHelp(id?: string) {
    setBubble(null);
    setDrawer(false);
    setAskHits(null);
    setAskRoute(null);
    if (id) {
      setPanelRoute(selectedRoute(id));
      setPanelHits(null);
    }
    setHelpOpen(true);
  }

  function searchAllMail(text: string) {
    setAskHits(null);
    setAskRoute(null);
    setHelpOpen(false);
    if (newDash && props.connected && !props.preview) openMail(text, null);
    else props.onOpenInbox(null);
  }

  function dictate() {
    const host = window as Window & {
      SpeechRecognition?: new () => Dictation;
      webkitSpeechRecognition?: new () => Dictation;
    };
    const Ctor = host.SpeechRecognition || host.webkitSpeechRecognition;
    if (!Ctor) {
      setToast(t("askNoSpeech"));
      return;
    }
    const recognition = new Ctor();
    recognition.lang = locale;
    recognition.onresult = (event) => {
      const transcript = event.results?.[0]?.[0]?.transcript ?? "";
      if (transcript) submitAsk(transcript);
    };
    recognition.start();
  }

  function setItemStatus(id: string, status: string, deactivated?: boolean) {
    // A grouped row stands for every repeated notice: update all of them.
    const ids = new Set(items.find((row) => row.id === id)?.groupIds ?? [id]);
    ids.add(id);
    setItems((current) =>
      current.map((row) =>
        ids.has(row.id)
          ? { ...row, status, ...(deactivated !== undefined ? { deactivated } : {}) }
          : row,
      ),
    );
  }

  function setSnoozePref(id: string, until: string | null) {
    const next = { ...pruneSnooze(prefs.snooze) };
    if (until) next[id] = until;
    else delete next[id];
    updatePrefs({ ...prefs, snooze: next });
  }

  /** Server write for hecho / posponer / reabrir (per-user endpoint, not the locked PATCH). */
  async function sendCaseAction(item: LifeItem, action: CaseAction, until?: Date) {
    const caseIds = item.groupCaseIds?.length ? item.groupCaseIds : item.caseId ? [item.caseId] : [];
    if (!caseIds.length || props.preview) return { ok: true as const, status: null };
    const results = await Promise.all(
      caseIds.map((id) => runCaseAction((url, init) => hmsJson(url, init), id, action, until)),
    );
    return results.find((result) => !result.ok) ?? results[0];
  }

  async function markDone(item: LifeItem) {
    const previous = item.status;
    setItemStatus(item.id, "resolved");
    // Correo sin caso: el Hecho se guarda en las preferencias (servidor) y no regresa al recargar.
    if (!(item.groupCaseIds?.length || item.caseId)) {
      updatePrefs({ ...prefs, doneItems: markDoneIds(prefs.doneItems, [item.id, ...(item.groupIds ?? [])]) });
    }
    const result = await sendCaseAction(item, "done");
    if (result.ok) {
      setCaseNote({ tone: "ok", text: t("doneSaved"), action: { label: t("caseUndo"), run: () => void reopenCase({ ...item, status: "resolved" }) } });
      return;
    }
    setItemStatus(item.id, previous);
    setCaseNote({ tone: "error", text: `${t("caseErrDone")} ${t(result.key)}`, action: { label: t("caseRetry"), run: () => void markDone(item) } });
  }

  async function reopenCase(item: LifeItem) {
    const previous = item.status;
    setItemStatus(item.id, "in_progress");
    if (!(item.groupCaseIds?.length || item.caseId)) {
      updatePrefs({ ...prefs, doneItems: unmarkDoneIds(prefs.doneItems, [item.id, ...(item.groupIds ?? [])]) });
    }
    const result = await sendCaseAction(item, "reopen");
    if (result.ok) {
      if (result.status) setItemStatus(item.id, result.status);
      setCaseNote({ tone: "ok", text: t("caseReopened") });
      return;
    }
    setItemStatus(item.id, previous);
    setCaseNote({ tone: "error", text: `${t("caseErrReopen")} ${t(result.key)}`, action: { label: t("caseRetry"), run: () => void reopenCase(item) } });
  }

  async function dismissCase(item: LifeItem) {
    const previous = item.status;
    setItemStatus(item.id, "resolved");
    if (!(item.groupCaseIds?.length || item.caseId)) {
      updatePrefs({ ...prefs, doneItems: markDoneIds(prefs.doneItems, [item.id, ...(item.groupIds ?? [])]) });
    }
    const result = await sendCaseAction(item, "dismiss");
    if (result.ok) {
      setCaseNote({
        tone: "ok",
        text: t("caseDismissed"),
        action: { label: t("caseUndo"), run: () => void reopenCase({ ...item, status: "resolved" }) },
      });
      return;
    }
    setItemStatus(item.id, previous);
    setCaseNote({
      tone: "error",
      text: `${t("caseErrDismiss")} ${t(result.key)}`,
      action: { label: t("caseRetry"), run: () => void dismissCase(item) },
    });
  }

  async function deactivateCase(item: LifeItem) {
    const previous = item.status;
    const prevDeactivated = Boolean(item.deactivated);
    setItemStatus(item.id, "archived", true);
    const result = await sendCaseAction(item, "deactivate");
    if (result.ok) {
      setCaseNote({
        tone: "ok",
        text: t("caseDeactivated"),
        action: { label: t("caseUndo"), run: () => void reactivateCase({ ...item, status: "archived", deactivated: true }) },
      });
      return;
    }
    setItemStatus(item.id, previous, prevDeactivated);
    setCaseNote({
      tone: "error",
      text: `${t("caseErrDeactivate")} ${t(result.key)}`,
      action: { label: t("caseRetry"), run: () => void deactivateCase(item) },
    });
  }

  async function reactivateCase(item: LifeItem) {
    const previous = item.status;
    const prevDeactivated = Boolean(item.deactivated);
    setItemStatus(item.id, "in_progress", false);
    const result = await sendCaseAction(item, "reactivate");
    if (result.ok) {
      if (result.status) setItemStatus(item.id, result.status, false);
      setCaseNote({ tone: "ok", text: t("caseReactivated") });
      return;
    }
    setItemStatus(item.id, previous, prevDeactivated);
    setCaseNote({
      tone: "error",
      text: `${t("caseErrReactivate")} ${t(result.key)}`,
      action: { label: t("caseRetry"), run: () => void reactivateCase(item) },
    });
  }

  async function snooze(item: LifeItem, hours: number) {
    const until = snoozeUntil(hours);
    const previous = prefs.snooze[item.id] ?? null;
    setSnoozePref(item.id, until.toISOString());
    setSnoozeFor(null);
    const result = await sendCaseAction(item, "snooze", until);
    if (result.ok) {
      setCaseNote({ tone: "ok", text: t("snoozedUntil", { when: formatWhen(until.toISOString(), locale) }) });
      return;
    }
    setSnoozePref(item.id, previous);
    setCaseNote({ tone: "error", text: `${t("caseErrSnooze")} ${t(result.key)}`, action: { label: t("caseRetry"), run: () => void snooze(item, hours) } });
  }

  async function unsnooze(item: LifeItem) {
    const previous = prefs.snooze[item.id] ?? null;
    setSnoozePref(item.id, null);
    const result = await sendCaseAction(item, "unsnooze");
    if (!result.ok) {
      setSnoozePref(item.id, previous);
      setCaseNote({ tone: "error", text: t(result.key), action: { label: t("caseRetry"), run: () => void unsnooze(item) } });
    }
  }

  async function finishOnboarding(enabled: boolean) {
    const stamp = new Date().toISOString();
    updatePrefs({ ...prefs, pushOnboardingCompletedAt: stamp });
    if (!props.preview) {
      await supabase.auth.updateUser({ data: { nucleo_push_onboarding: stamp } }).catch(() => undefined);
    }
    if (!enabled) setOnboard(false);
  }

  async function enableNotifications() {
    setPushBusy(true);
    setPushMessage(null);
    try {
      if (device.ios && !device.standalone) {
        setPushMessage(t("iosInstallSteps"));
        return;
      }
      if (!device.pushSupported && device.notificationPermission === "unsupported") {
        setPushMessage(t("unsupported"));
        return;
      }
      const result = await enableWebPush({
        deviceLabel: `${device.label} · ${browserName(navigator.userAgent)}`,
        platform: device.platform,
        locale,
      });
      if (!result.configured) {
        setPushMessage(t("vapidMissing"));
        if (prefs.soundEnabled) await playAlertTone(language, prefs.volume);
        return;
      }
      try {
        await sendTestPush({
          endpoint: result.endpoint,
          title: ALERT_PHRASE[language],
          body: t("testSent"),
          lang: language,
        });
        setPushMessage(t("testSent"));
      } catch (reason) {
        setPushMessage(reason instanceof HmsApiError ? reason.message : t("vapidMissing"));
        if (prefs.soundEnabled) await playAlertTone(language, prefs.volume);
      }
      await finishOnboarding(true);
      setOnboard(false);
      await refreshPush();
    } catch (reason) {
      const code = reason instanceof Error ? reason.message : "";
      setPushMessage(code === "denied" ? t("permissionDenied") : code === "unsupported" ? t("unsupported") : t("errorGeneric"));
    } finally {
      setPushBusy(false);
    }
  }

  async function testNotification() {
    setPushBusy(true);
    setPushMessage(null);
    try {
      if (prefs.soundEnabled) await playAlertTone(language, prefs.volume);
      if (prefs.vibrate) vibrateDevice([80, 40, 80, 40, 160]);
      if (prefs.flash) setFlash(ALERT_PHRASE[language]);
      if (prefs.captions) setCaption(ALERT_PHRASE[language]);
      if (!props.preview && localEndpoint) {
        await sendTestPush({
          endpoint: localEndpoint,
          title: ALERT_PHRASE[language],
          body: t("testSent"),
          lang: language,
        });
      }
      setPushMessage(t("testSent"));
    } catch (reason) {
      setPushMessage(reason instanceof HmsApiError ? reason.message : t("vapidMissing"));
    } finally {
      setPushBusy(false);
    }
  }

  function addRule() {
    const value = ruleValue.trim();
    if (!value) return;
    const next = {
      ...prefs,
      alertRules: [
        { id: crypto.randomUUID(), kind: ruleKind, value, enabled: true },
        ...prefs.alertRules,
      ],
    };
    updatePrefs(next);
    setRuleValue("");
    setToast(t("saved"));
  }

  const snoozed = (item: LifeItem) => {
    const until = prefs.snooze[item.id];
    return Boolean(until && new Date(until).getTime() > clock);
  };
  const openItems = items.filter((item) => isOpenStatus(item.status) && !snoozed(item));
  const actionToday = needsActionToday(items, new Date(clock), snoozed);
  const ordersOpen = openItems.filter((item) => item.area === "orders").length;
  const todayRows = todayEntries(items, new Date(clock), snoozed, prefs.alertRules);
  const pendingRows = pendingItems(items, "open", "all", new Date(clock), snoozed, prefs.alertRules);
  const alerts = unifiedAlerts(items, notes, prefs.alertRules, new Date(clock), snoozed);
  const downloadIssue: DownloadIssue = props.mailSync?.phase === "error"
    ? { kind: "failed" }
    : props.downloadIssue ?? (props.importPending ? { kind: "pending" } : props.mailSync?.phase === "running" ? { kind: "running" } : null);
  const legacyAlertCount = openItems.filter((item) => item.area === "security" || item.priority === "high" || item.priority === "critical" || itemMatchesRules(item, prefs.alertRules)).length + notes.filter((note) => !note.read_at).length;
  const alertCount = newDash ? alerts.length : legacyAlertCount;
  const brainActive = items.some((item) => item.source === "case" && BRAIN_V1_STATUSES.has(item.status));
  const nowDate = new Date(clock);
  const nextoSuggestions = buildSuggestions(items, agenda, prefs.alertRules, nowDate, dismissedSug);
  const visible = filterItems(items, view, areaFilter, brainActive || statusFilter !== "review" ? statusFilter : "open", prefs);
  const spoken = summaryParts(actionToday.map((item) => item.line), actionToday.length, 3);
  const summary = actionToday.length === 0
    ? t("summaryEmpty")
    : [
        actionToday.length === 1 ? t("summaryOne") : t("summaryMany", { count: actionToday.length }),
        ...spoken.named,
        spoken.more > 0 ? t("summaryMore", { count: spoken.more }) : "",
      ].filter(Boolean).join(" ");
  const hour = new Date().getHours();
  const greet = hour < 12 ? t("greetingMorning") : hour < 19 ? t("greetingAfternoon") : t("greetingEvening");
  const provider = providerName(props.provider, props.mailboxEmail);
  const pose = loading ? "thinking" : bubble ? "explaining" : "idle";
  const platformLabel = t(platformKey(device.platform));
  const topRows: TopItem[] = useMemo(
    () => rankTopTen(newDash ? todayRows.map((entry) => entry.item) : items, new Date(clock), (item) => {
      const until = prefs.snooze[item.id];
      return Boolean(until && new Date(until).getTime() > clock);
    }),
    [items, clock, prefs.snooze, newDash, todayRows],
  );
  const topBlocked = Boolean(props.overlayOpen) || onboard || shortcuts || Boolean(caseId);
  const topReady = prefsReady && props.connected && !props.importPending;

  useEffect(() => {
    if (topOpen) return;
    if (!shouldShowTopTen({ seenAt: prefs.top10SeenAt, ready: topReady, loading, blocked: topBlocked, count: topRows.length })) return;
    const timer = window.setTimeout(() => setTopOpen(true), 600);
    return () => window.clearTimeout(timer);
  }, [loading, prefs.top10SeenAt, topBlocked, topOpen, topReady, topRows.length]);

  const dismissTop = useCallback(() => {
    setTopOpen(false);
    if (!prefs.top10SeenAt) updatePrefs({ ...prefs, top10SeenAt: new Date().toISOString() });
  }, [prefs, updatePrefs]);

  // Case action confirmations clear themselves; errors stay until dismissed.
  useEffect(() => {
    if (!caseNote || caseNote.tone !== "ok") return;
    const timer = window.setTimeout(() => setCaseNote(null), 7000);
    return () => window.clearTimeout(timer);
  }, [caseNote]);

  // "Traer correo nuevo" result toast: success clears itself after a while.
  const syncPhase = props.mailSync?.phase ?? "idle";
  const onSyncDismiss = props.onMailSyncDismiss;
  useEffect(() => {
    if (syncPhase !== "done" || !onSyncDismiss) return;
    const timer = window.setTimeout(onSyncDismiss, 9000);
    return () => window.clearTimeout(timer);
  }, [syncPhase, onSyncDismiss]);

  const navItems = newDash
    ? NAV_AC.map((item) => ({ id: item.id, icon: item.icon, text: d(item.label) }))
    : NAV.map((item) => ({ id: item.id, icon: item.icon, text: t(item.label) }));
  const showAgenda = newDash && !caseId && view === "today";
  const acConnected = props.connected || Boolean(props.preview);
  const acRow = {
    t: d,
    lang: language,
    locale,
    areaLabel: (area: LifeAreaId) => areaLabel(t, area),
    onOpen: openItem,
    onDone: (item: LifeItem) => void markDone(item),
    onSnooze: (item: LifeItem, hours: number) => void snooze(item, hours),
    onDismiss: (item: LifeItem) => void dismissCase(item),
    onReopen: (item: LifeItem) => void reopenCase(item),
    onUnsnooze: (item: LifeItem) => void unsnooze(item),
  };
  const dashContent =
    view === "categories" ? (
      <CategoriesAC {...acRow} items={items} area={catArea} onArea={setCatArea} snoozed={snoozed} connected={acConnected} onConnect={props.onConnect} now={clock} />
    ) : view === "pending" ? (
      <PendingAC
        {...acRow}
        items={items}
        filter={pendingFilter}
        onFilter={setPendingFilter}
        category={pendingCategory}
        onCategory={setPendingCategory}
        now={clock}
        snoozed={snoozed}
        snoozeMap={prefs.snooze}
        rules={prefs.alertRules}
        connected={acConnected}
        loading={loading}
        onConnect={props.onConnect}
      />
    ) : view === "alerts" ? (
      <AlertsAC
        {...acRow}
        alerts={alerts}
        now={clock}
        onReadNote={(id) => {
          void markPushRead(id).then(refreshPush).catch(() => undefined);
        }}
        onRules={() => { show("settings"); setSettingsTab("alerts"); }}
      />
    ) : view === "agenda" ? (
      <AgendaPanel t={d} lang={language} locale={locale} items={agenda} now={clock} extraction={agendaExtraction} loading={agendaLoading} error={agendaError} onRetry={() => void loadAgenda()} onOpenSource={openAgendaSource} full />
    ) : view === "mail" ? (
      props.connected && !props.preview ? (
        <>
          {props.importPending ? (
            <DismissibleNotice label={t("close")}><div className="card dx-notice" role="status">
              <p>{tr(language, "La primera descarga aún no termina. Aquí ves los correos que ya se guardaron.", "The first download is not finished. Here you can see the emails already saved.")}</p>
              <div className="dx-notice-acts"><button type="button" className="btn sm" onClick={props.onOpenImport}>{tr(language, "Ver descarga", "View download")}</button></div>
            </div></DismissibleNotice>
          ) : null}
          <MailInbox
            key={mailRequest.seq}
            embedded
            initialCategory={null}
            initialMessageId={mailRequest.messageId}
            initialSearch={mailRequest.search}
            appearance={{
              theme: prefs.theme === "nucleo-claro" || prefs.theme === "day" ? "light" : "dark",
              highContrast: prefs.highContrast,
              reducedMotion: prefs.reducedMotion,
              fontScale: prefs.fontScale,
              readAloud: prefs.readAloud,
              speechRate: prefs.speechRate,
            }}
            onClose={() => show("today")}
          />
        </>
      ) : (
        <div className="dx-empty" role="note">
          <p>{d("emptyConnect")}</p>
          <button type="button" className="btn primary sm" onClick={props.onConnect}>{d("connect")}</button>
        </div>
      )
    ) : (
      <TodayAC
        {...acRow}
        items={items}
        entries={todayRows}
        suggestions={nextoSuggestions}
        now={clock}
        connected={acConnected}
        loading={loading}
        loadError={Boolean(error) || loadState.threadsError}
        partial={loadState.casesLoaded < loadState.casesTotal}
        download={downloadIssue}
        readAloud={prefs.readAloud}
        greeting={greet + ", " + firstName(props.name, props.email)}
        onSpeak={(text) => {
          speakText(text, language, prefs.speechRate);
          setCaption(text);
        }}
        onPending={(filter) => {
          show("pending");
          setPendingFilter(filter);
          setPendingCategory("all");
        }}
        onSuggestion={(suggestion) => void runSuggestion(suggestion)}
        onDismissSuggestion={(id) => setDismissedSug((current) => [...current, id])}
        onConnect={props.onConnect}
        onRefreshMail={props.onRefreshMail}
        onOpenImport={props.onOpenImport}
        onRetry={() => void loadItems()}
        refreshBusy={props.mailSync?.phase === "running"}
        rules={prefs.alertRules}
      />
    );

  return (
    <div
      className={`nx ${inter.className}`}
      data-theme={themeAttribute(prefs.theme)}
      data-contrast={prefs.highContrast ? "high" : undefined}
      data-motion={prefs.reducedMotion ? "reduce" : undefined}
      data-bot={nextoReady && prefs.guide ? "on" : "off"}
      data-drawer={drawer ? "open" : undefined}
      data-nexto-blocked={
        props.overlayOpen || helpOpen || agendaSheet || onboard || topOpen || shortcuts || profileOpen || snoozeFor
          ? "on"
          : undefined
      }
      data-typing={typing ? "on" : undefined}
      data-sync-toast={syncPhase !== "idle" ? "on" : undefined}
      data-case-toast={caseNote ? "on" : undefined}
      style={{ ["--fs" as string]: String(prefs.fontScale) }}
      onMouseOver={onHelp}
      onFocus={onHelp}
      onPointerDownCapture={(event) => {
        if (event.pointerType === "touch") lastTouchAt.current = Date.now();
      }}
    >
      <svg width="0" height="0" aria-hidden style={{ position: "absolute" }}>
        <defs>
          <linearGradient id="g-ai" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#A78BFA" />
            <stop offset=".55" stopColor="#7C9CFF" />
            <stop offset="1" stopColor="#22D3EE" />
          </linearGradient>
          <linearGradient id="g-ai-light" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#6366F1" />
            <stop offset="1" stopColor="#4F46E5" />
          </linearGradient>
          <linearGradient id="g-ai-claro" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#8B5CF6" />
            <stop offset=".5" stopColor="#5B5BF0" />
            <stop offset="1" stopColor="#0EA5C6" />
          </linearGradient>
        </defs>
      </svg>
      <div className="ambient" aria-hidden><i className="g1" /><i className="g2" /><i className="g3" /><div className="grid" /></div>
      <div className="sr-only" aria-live="polite">{prefs.screenReader ? toast || caption || "" : ""}</div>
      {props.preview ? <DismissibleNotice label={t("close")}><div className="preview-pill"><span>{t("previewBadge")}</span></div></DismissibleNotice> : null}
      {flash && prefs.visualAlerts ? <div className="flash dx-dismissible" role="status"><span>{flash}</span><NoticeCloseButton label={t("close")} onClose={() => setFlash(null)} testId="flash-close" /></div> : null}
      {caption && prefs.captions ? <div className="caption-bar dx-dismissible" role="status"><span>{caption}</span><NoticeCloseButton label={t("close")} onClose={() => { stopSpeaking(); setCaption(null); }} testId="caption-close" /></div> : null}
      <div className={showAgenda ? "app has-agenda" : "app"}>
        {drawer ? <button type="button" className="overlay" aria-label={t("close")} onClick={() => setDrawer(false)} /> : null}
        <aside className={drawer ? "sidebar is-open" : "sidebar"} aria-label={t("menu")}>
          <div className="brand">
            <div className="logo-mark" aria-hidden>
              <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="#fff" strokeWidth="2.6">
                <path d="M5 6.5 10.5 12 5 17.5" opacity=".55" />
                <path d="M12.5 6.5 18 12l-5.5 5.5" />
              </svg>
            </div>
            <b>Donexto</b>
          </div>
          <nav className="nav">
            {navItems.map((item) => {
              const Icon = item.icon;
              const count = newDash
                ? item.id === "today" ? todayRows.length : item.id === "pending" ? pendingRows.length : 0
                : item.id === "today" ? actionToday.length : item.id === "orders" ? ordersOpen : item.id === "alerts" ? alertCount : 0;
              return (
                <button
                  key={item.id}
                  type="button"
                  className={view === item.id ? "active" : undefined}
                  aria-current={view === item.id ? "page" : undefined}
                  data-help-key={`nav-${item.id}`}
                  onClick={() => show(item.id)}
                >
                  <Icon aria-hidden />
                  <span>{item.text}</span>
                  {count > 0 && prefs.badges ? (
                    <span className={item.id === "alerts" ? "count hot" : "count"}>{count}</span>
                  ) : null}
                </button>
              );
            })}
          </nav>
          <div className="side-spacer" />
          {newDash ? (
            <nav className="nav dx-side-help" aria-label={tr(language, "Ayuda e instalación", "Help and installation")}>
              <button type="button" data-testid="nav-help" data-help-key="ask" data-dx-modal-toggle="" onClick={() => openHelp()}>
                <CircleHelp aria-hidden />
                <span>{tr(language, "Ayuda e instalación", "Help and installation")}</span>
              </button>
            </nav>
          ) : null}
          <div className="mailbox" data-help-key="mailbox">
            <div className="mb-row">
              <div className="ms-tile" aria-hidden>{provider.slice(0, 1)}</div>
              <div>
                <div className="t">{props.connected ? t("mailboxConnected", { provider }) : t("mailboxMissing")}</div>
                <div className="s"><span className="live" />{props.syncing ? t("loading") : props.connected ? t("connectedNow") : t("readOnly")}</div>
              </div>
            </div>
            <div className="ro"><Lock className="i sm" />{t("readOnly")}</div>
          </div>
          <div className="me">
            <button type="button" className="me-hit" data-help-key="profile" aria-expanded={profileOpen} aria-haspopup="menu" onClick={() => setProfileOpen((open) => !open)}>
              <div className="avatar" aria-hidden>{initials(props.name || props.email)}</div>
              <div>
                <div className="n">{props.name || props.email}</div>
                <div className="p">{t("personal")}</div>
              </div>
            </button>
            {profileOpen ? (
              <div className="card menu-pop" role="menu">
                <button type="button" className="btn" onClick={() => { show("settings"); setSettingsTab("account"); setProfileOpen(false); }}>{t("account")}</button>
                <button type="button" className="btn" onClick={props.onSignOut}><LogOut className="i" />{t("signOut")}</button>
              </div>
            ) : null}
          </div>
          <button type="button" className="me-out" data-help-key="logout" onClick={props.onSignOut}>
            <LogOut className="i" aria-hidden />
            <span>{t("signOut")}</span>
          </button>
        </aside>
        <main className={caseId ? "main is-reading" : view === "today" ? "main is-today" : "main"}>
          <div className="askbar">
            <form
              className="ask"
              role="search"
              data-help-key="ask"
              onSubmit={(event) => {
                event.preventDefault();
                submitAsk(query);
              }}
            >
              <Spark />
              <span className="lbl">{t("askLabel")}</span>
              <input
                ref={askRef}
                value={query}
                aria-label={t("askLabel")}
                placeholder={t("askPlaceholder")}
                onChange={(event) => {
                  setQuery(event.target.value);
                  if (!event.target.value.trim()) {
                    setAskHits(null);
                    setAskRoute(null);
                  }
                }}
              />
              <kbd>⌘K</kbd>
              <button type="button" className="mic" data-help-key="dictate" aria-label={t("askMic")} onClick={dictate}><Mic className="i" /></button>
              <button type="submit" className="btn primary go" aria-label={t("askSubmit")}><span className="go-t">{t("askSubmit")}</span><ArrowUp className="i" /></button>
            </form>
            <button type="button" className="icon-btn dx-bell" data-help-key="alerts" data-testid="dx-bell" aria-label={newDash ? t("navAlerts") + " (" + alertCount + ")" : t("navAlerts")} onClick={() => show("alerts")}>
              <Bell className="i lg" />
              {alertCount > 0 && prefs.badges ? (newDash ? <span className="dx-bell-count" data-testid="dx-bell-count">{alertCount}</span> : <span className="dot" />) : null}
            </button>
            {askRoute ? (
              <div className="results" role="region" aria-live="polite" aria-label={t("askResults")}>
                <div className="results-top">
                  <span className="results-q" title={query}>“{query}”</span>
                  <button type="button" className="btn sm results-clear" onClick={clearAsk}><X className="i sm" />{t("searchClear")}</button>
                </div>
                <div className="results-body">
                  <HelpAnswer
                    lang={language}
                    route={askRoute}
                    hits={askHits}
                    onGo={goToHelp}
                    onSelect={(id) => { setAskRoute(selectedRoute(id)); setAskHits(null); }}
                    onSearchMail={searchAllMail}
                    onOpenItem={(item) => openItem(item)}
                    areaLabel={(item) => areaLabel(t, item.area)}
                  />
                </div>
                <div className="results-f2">
                  <small>{t("askLocalNote")}</small>
                </div>
              </div>
            ) : null}
          </div>

          {props.yahooPending ? <Banner title={t("bannerYahooTitle")} body={t("bannerYahooBody")} /> : null}
          {props.gmailPending ? <Banner title={t("bannerGmailTitle")} body={t("bannerGmailBody")} /> : null}
          {shouldShowImportBanner(props.importPending, downloadIssue) && !(view === "today" && downloadIssue) ? (
            <Banner title={t("bannerImportTitle")} body={NOTICE_TEXT[progressLang(language)][downloadIssue?.kind === "failed" || downloadIssue?.kind === "partial" ? "paused" : "pending"]} action={<button type="button" className="btn primary sm" onClick={props.onOpenImport}>{t("bannerImportCta")}</button>} />
          ) : null}
          {toast ? <p className="error-line dx-dismissible" role="status"><span>{toast}</span><NoticeCloseButton label={t("close")} onClose={() => setToast(null)} /></p> : null}
          {error ? <p className="error-line dx-dismissible" role="alert"><span>{error}</span><NoticeCloseButton label={t("close")} onClose={() => setError(null)} /></p> : null}

          {caseId ? (
            <CaseDetail
              t={t}
              item={items.find((item) => item.caseId === caseId) ?? null}
              caseId={caseId}
              preview={Boolean(props.preview)}
              locale={locale}
              readAloud={prefs.readAloud}
              language={language}
              rate={prefs.speechRate}
              onBack={() => setCaseId(null)}
              onDone={(item) => void markDone(item)}
              onReopen={(item) => void reopenCase(item)}
              onDismiss={(item) => void dismissCase(item)}
              onDeactivate={(item) => void deactivateCase(item)}
              onReactivate={(item) => void reactivateCase(item)}
              onOpenMail={props.onOpenInbox}
              onCaption={setCaption}
            />
          ) : view === "settings" ? (
            <SettingsView
              t={t}
              tab={settingsTab}
              onTab={setSettingsTab}
              prefs={prefs}
              onChange={updatePrefs}
              email={props.email}
              name={props.name}
              language={language}
              onLanguage={(next) => void setLanguage(next)}
              mailboxEmail={props.mailboxEmail}
              connected={props.connected}
              devices={devices}
              localEndpoint={localEndpoint}
              pushMessage={pushMessage}
              onEnablePush={() => void enableNotifications()}
              onTestPush={() => void testNotification()}
              onRemoveDevice={(endpoint) => {
                void deactivatePush(endpoint).then(refreshPush).catch((reason: unknown) => {
                  setPushMessage(reason instanceof Error ? reason.message : t("errorGeneric"));
                });
              }}
              onReopenGuide={() => setOnboard(true)}
              onSignOut={props.onSignOut}
              onConnect={props.onConnect}
              onRefresh={props.onRefreshMail}
              refreshBusy={props.mailSync?.phase === "running"}
              refreshNote={syncNote(t, props.mailSync)}
              nextoHiddenLocally={nextoHiddenLocally}
              onNextoHiddenLocally={setNextoHidden}
              onInbox={() => newDash && props.connected && !props.preview ? openMail() : props.onOpenInbox(null)}
              onImport={props.onOpenImport}
              showPlan={props.showPlan}
              planBusy={props.planBusy}
              planNotice={props.planNotice}
              onPlan={props.onPlan}
              ruleKind={ruleKind}
              ruleValue={ruleValue}
              onRuleKind={setRuleKind}
              onRuleValue={setRuleValue}
              onAddRule={addRule}
              onDeleteRule={(id) => updatePrefs({ ...prefs, alertRules: prefs.alertRules.filter((rule) => rule.id !== id) })}
              onPreviewVoice={() => {
                speakText(t("voiceSample"), language, prefs.speechRate);
                if (prefs.captions) setCaption(t("voiceSample"));
              }}
              onPreviewSound={(toneId) => {
                void previewNotificationTone(toneId ?? null, prefs.volume);
                if (prefs.captions) setCaption(ALERT_PHRASE[language]);
              }}
            />
          ) : newDash ? (
            <>
              {dashContent}
              {acConnected && (view === "pending" || view === "categories" || view === "alerts") ? (
                <LoadNotice
                  lang={language}
                  state={loadState}
                  onMoreCases={() => void loadMore("cases")}
                  onAllCases={() => void loadMore("all")}
                  onMoreThreads={() => void loadMore("threads")}
                  onRetryThreads={() => void loadItems()}
                  onStop={() => { stopLoading.current = true; }}
                />
              ) : null}
            </>
          ) : (
            <>
              {view === "today" ? (
                <CommandCenter
                  t={t}
                  locale={locale}
                  language={language}
                  items={items}
                  notes={notes}
                  loading={loading}
                  connected={props.connected}
                  readAloud={prefs.readAloud}
                  speechRate={prefs.speechRate}
                  badges={prefs.badges}
                  now={clock}
                  eyebrow={`${new Intl.DateTimeFormat(locale, { weekday: "long", day: "numeric", month: "long" }).format(new Date(clock))} · ${greet}, ${firstName(props.name, props.email)}`}
                  summary={summary}
                  snoozed={snoozed}
                  matchesRule={(item) => itemMatchesRules(item, prefs.alertRules)}
                  snoozeFor={snoozeFor}
                  onSnoozeOpen={setSnoozeFor}
                  onSnooze={(item, hours) => void snooze(item, hours)}
                  onDone={(item) => void markDone(item)}
                  onOpen={openItem}
                  onReadNote={(id) => {
                    void markPushRead(id).then(refreshPush).catch(() => undefined);
                  }}
                  onPickArea={(area) => {
                    setAreaFilter(area);
                    setStatusFilter("open");
                    show("areas");
                  }}
                  onViewAlerts={() => show("alerts")}
                  onViewOpen={() => {
                    setAreaFilter("all");
                    setStatusFilter("open");
                    show("areas");
                  }}
                  onConnect={props.onConnect}
                  onCaption={setCaption}
                  onTopTen={props.connected ? () => setTopOpen(true) : undefined}
                />
              ) : (
                <ListView
                  t={t}
                  title={view === "areas" && areaFilter !== "all" ? areaLabel(t, areaFilter) : t(NAV.find((item) => item.id === view)?.label || "navAreas")}
                  onClearArea={view === "areas" && areaFilter !== "all" ? () => setAreaFilter("all") : undefined}
                  items={visible}
                  loading={loading}
                  connected={props.connected}
                  statusFilter={statusFilter}
                  onStatus={setStatusFilter}
                  showReview={brainActive}
                  showScheduled={statusFilter === "scheduled" || items.some((item) => item.status === "scheduled")}
                  showNoAction={statusFilter === "no_action" || items.some((item) => item.status === "no_action")}
                  locale={locale}
                  notes={view === "alerts" ? notes : []}
                  onOpen={openItem}
                  onReadNote={(id) => {
                    void markPushRead(id).then(refreshPush).catch(() => undefined);
                  }}
                  onConnect={props.onConnect}
                  empty={emptyCopy(t, view)}
                />
              )}
            </>
          )}
        </main>
        {showAgenda ? (
          <AgendaPanel t={d} lang={language} locale={locale} items={agenda} now={clock} extraction={agendaExtraction} loading={agendaLoading} error={agendaError} onRetry={() => void loadAgenda()} onOpenSource={openAgendaSource} />
        ) : null}
      </div>
      <nav className="tabbar" aria-label={t("menu")}>
        {newDash ? (
          <>
            <Tab icon={<Sun />} helpKey="nav-today" label={d("navToday")} on={view === "today" && !agendaSheet} onClick={() => show("today")} />
            <Tab icon={<ListChecks />} helpKey="nav-pending" label={d("navPending")} on={view === "pending" && !agendaSheet} onClick={() => show("pending")} />
            <Tab icon={<CalendarDays />} helpKey="agenda" label={d("navAgenda")} on={view === "agenda" || agendaSheet} onClick={() => show("agenda")} />
            <Tab icon={<Mail />} helpKey="nav-mail" label={d("navMail")} on={view === "mail" && !agendaSheet} onClick={() => show("mail")} />
            <Tab icon={<Menu />} helpKey="nav-menu" label={t("menu")} on={drawer} onClick={() => setDrawer(true)} />
          </>
        ) : (
          <>
            <Tab icon={<Sun />} helpKey="nav-today" label={t("navToday")} on={view === "today"} onClick={() => show("today")} />
            <Tab icon={<Wallet />} helpKey="nav-money" label={t("navMoney")} on={view === "money"} onClick={() => show("money")} />
            <Tab icon={<Package />} helpKey="nav-orders" label={t("navOrders")} on={view === "orders"} onClick={() => show("orders")} />
            <Tab icon={<Bell />} helpKey="nav-alerts" label={t("navAlerts")} on={view === "alerts"} onClick={() => show("alerts")} />
            <Tab icon={<Menu />} helpKey="nav-settings" label={t("menu")} on={drawer} onClick={() => setDrawer(true)} />
          </>
        )}
      </nav>
      {newDash && agendaSheet ? (
        <div className="dx-sheet overlay" role="dialog" aria-modal="true" aria-label={d("agendaTitle")} data-dx-backdrop="" onClick={(event) => { if (event.target === event.currentTarget) setAgendaSheet(false); }}>
          <AgendaPanel t={d} lang={language} locale={locale} items={agenda} now={clock} extraction={agendaExtraction} loading={agendaLoading} error={agendaError} onRetry={() => void loadAgenda()} onOpenSource={openAgendaSource} onClose={() => setAgendaSheet(false)} />
        </div>
      ) : null}
      {nextoReady && nextoVisible(prefs.guide, nextoHiddenLocally) ? (
        <NextoDock
          onHide={() => setNextoHidden(true)}
          hideLabel={t("guideHide")}
          label={t("guideTitle")}
          hint={t("guideDragHint")}
          onActivate={() => {
            gateRef.current = { ...gateRef.current, muted: false, quietUntil: 0 };
            setMuted(false);
            openHelp();
          }}
          onExplain={explainDropped}
          onApproach={approachRobot}
          watchApproach={muted}
          robot={<Nexto pose={pose} label="Nexto" />}
          bubble={bubble ? (
            <div className="bubble card" role="status">
              <div className="bh"><Spark /><span className="t">{bubble.title}</span><button type="button" className="x" aria-label={t("close")} onPointerDown={(event) => event.stopPropagation()} onClick={closeBubble}><X className="i sm" /></button></div>
              <p>{bubble.body}</p>
              <div className="bf">
                <span>{t("guideName")}</span>
                {prefs.readAloud ? <button type="button" className="listen" onClick={() => { speakText(`${bubble.title}. ${bubble.body}`, language, prefs.speechRate); setCaption(bubble.body); }}><Volume2 className="i" />{t("listen")}</button> : null}
              </div>
              <label className="nx-switch" title={d("nextoOffHint")}>
                <button
                  type="button"
                  className="switch on"
                  role="switch"
                  aria-checked="true"
                  aria-label={d("nextoOn")}
                  data-testid="nexto-switch"
                  onPointerDown={(event) => event.stopPropagation()}
                  onClick={() => {
                    const next = nextoSwitch({ guide: prefs.guide, hiddenLocally: nextoHiddenLocally }, false);
                    setBubble(null);
                    setNextoHidden(next.hiddenLocally);
                  }}
                />
                {d("nextoOn")}
              </label>
            </div>
          ) : null}
        />
      ) : null}
      {prefs.guide && nextoHiddenLocally ? (
        <button
          type="button"
          className="nexto-restore"
          data-testid="nexto-restore"
          aria-label={t("guideShow")}
          title={t("guideShow")}
          onClick={() => setNextoHidden(false)}
        >
          <span aria-hidden="true" style={{ display: "contents" }}><Nexto pose="idle" label="Nexto" /></span>
        </button>
      ) : null}
      {helpOpen ? (
        <HelpPanel
          lang={language}
          view={view}
          settingsTab={settingsTab}
          route={panelRoute}
          answer={(route) => (
            <HelpAnswer
              lang={language}
              route={route}
              hits={panelHits}
              onGo={goToHelp}
              onSelect={(id) => { setPanelRoute(selectedRoute(id)); setPanelHits(null); }}
              onSearchMail={searchAllMail}
              onOpenItem={(item) => { setHelpOpen(false); openItem(item); }}
              areaLabel={(item) => areaLabel(t, item.area)}
            />
          )}
          onAsk={askPanel}
          onSelect={(id) => { setPanelRoute(selectedRoute(id)); setPanelHits(null); }}
          onClose={() => setHelpOpen(false)}
          nextoVisible={nextoVisible(prefs.guide, nextoHiddenLocally)}
          onToggleNexto={() => {
            const visible = nextoVisible(prefs.guide, nextoHiddenLocally);
            if (visible) setNextoHidden(true);
            else {
              setNextoHidden(false);
              if (!prefs.guide) updatePrefs({ ...prefs, guide: true });
            }
          }}
        />
      ) : null}
      <InstallBanner texts={installTextsFrom(t)} dismissLabel={t("installLater")} />
      {props.mailSync && props.mailSync.phase !== "idle" ? (
        <MailSyncToast t={t} state={props.mailSync} onClose={props.onMailSyncDismiss} onReconnect={props.onConnect} />
      ) : null}
      {caseNote ? (
        <div className={`sync-toast case-toast ${caseNote.tone === "error" ? "is-error" : "is-ok"}`} role={caseNote.tone === "error" ? "alert" : "status"} aria-live="polite" data-testid="case-action-toast">
          {caseNote.tone === "error" ? <AlertTriangle className="i" aria-hidden /> : <Check className="i" aria-hidden />}
          <span>{caseNote.text}</span>
          {caseNote.action ? (
            <button type="button" className={caseNote.tone === "error" ? "btn primary sm" : "btn sm"} onClick={() => { const run = caseNote.action?.run; setCaseNote(null); run?.(); }}>{caseNote.action.label}</button>
          ) : null}
          <button type="button" className="x" aria-label={t("close")} onClick={() => setCaseNote(null)}><X className="i sm" /></button>
        </div>
      ) : null}
      {topOpen ? (
        <TopTen
          t={t}
          locale={locale}
          rows={topRows}
          onClose={dismissTop}
          onOpen={(row) => {
            dismissTop();
            openItem(row.item);
          }}
        />
      ) : null}
      {onboard ? (
        <Onboarding
          t={t}
          device={device}
          platformLabel={platformLabel}
          busy={pushBusy}
          message={pushMessage}
          onEnable={() => void enableNotifications()}
          onSkip={() => void finishOnboarding(false)}
          onClose={() => void finishOnboarding(false)}
        />
      ) : null}
      {shortcuts ? (
        <div className="onboard" role="dialog" aria-modal="true" aria-labelledby="shortcuts-title" {...shortcutsClose.backdropProps}>
          <section className="card onboard-card" style={{ position: "relative" }}>
            <ModalCloseButton onClose={() => setShortcuts(false)} label={t("close")} />
            <h2 id="shortcuts-title" style={{ paddingRight: 48 }}>{t("shortcutsTitle")}</h2>
            <p>⌘K / Ctrl+K — {t("shortcutSearch")}</p>
            <p>Esc — {t("shortcutClose")}</p>
            <p>? — {t("keyboardHelp")}</p>
            <button type="button" className="btn primary" onClick={() => setShortcuts(false)}>{t("close")}</button>
          </section>
        </div>
      ) : null}
    </div>
  );

  function show(next: ViewId) {
    let target = newDash ? LEGACY_TO_AC[next] ?? next : AC_TO_LEGACY[next] ?? next;
    if (target !== "categories") setCatArea(null);
    if (newDash && (target === "payments" || target === "orders" || target === "security")) {
      setCatArea(target === "payments" ? "payments" : target);
      target = "categories";
    }
    if (newDash && target === "agenda") void loadAgenda();
    setAgendaSheet(false);
    setView(target);
    setCaseId(null);
    setDrawer(false);
  }

  function clearAsk() {
    setAskHits(null);
    setAskRoute(null);
    setQuery("");
    askRef.current?.focus();
  }

  function openAgendaSource(entry: AgendaItem) {
    setAgendaSheet(false);
    if (entry.source_type === "case") {
      setCaseId(entry.source_id);
      return;
    }
    if (newDash && props.connected && !props.preview) openMail("", entry.source_id);
    else props.onOpenInbox(entry.source_id);
  }

  /** Varias líneas a la vez (sugerencias de Nexto): un solo guardado de preferencias. */
  async function markManyDone(ids: string[]) {
    const targets = items.filter((item) => ids.includes(item.id));
    const noCase = targets.filter((item) => !(item.groupCaseIds?.length || item.caseId));
    for (const item of targets) setItemStatus(item.id, "resolved");
    if (noCase.length) {
      updatePrefs({ ...prefs, doneItems: markDoneIds(prefs.doneItems, noCase.flatMap((item) => [item.id, ...(item.groupIds ?? [])])) });
    }
    const results = await Promise.all(targets.filter((item) => item.groupCaseIds?.length || item.caseId).map((item) => sendCaseAction(item, "done")));
    const failed = results.find((result) => !result.ok);
    setCaseNote(failed ? { tone: "error", text: t("caseErrDone") } : { tone: "ok", text: d("doneSaved") });
  }

  async function runSuggestion(suggestion: Suggestion) {
    setDismissedSug((current) => [...current, suggestion.id]);
    if (suggestion.kind === "rule") {
      updatePrefs({
        ...prefs,
        alertRules: [...prefs.alertRules, { id: crypto.randomUUID(), kind: "sender", value: suggestion.sender, enabled: true, area: "money" }],
      });
      setToast(d("ruleSaved", { sender: suggestion.sender }));
      return;
    }
    if (suggestion.kind === "priceIncrease") {
      openItem(suggestion.item);
      return;
    }
    if (suggestion.kind === "trialEnds") {
      openAgendaSource(suggestion.agenda);
      return;
    }
    await markManyDone(suggestion.ids);
  }

  function openMail(search = "", messageId: string | null = null) {
    show("mail");
    setMailRequest((current) => ({ seq: current.seq + 1, messageId, search }));
  }

  function openItem(item: LifeItem) {
    setAskHits(null);
    setAskRoute(null);
    if (item.caseId) {
      setCaseId(item.caseId);
      return;
    }
    if (item.messageId) {
      if (newDash && props.connected && !props.preview) openMail("", item.messageId);
      else props.onOpenInbox(item.messageId);
    }
  }
}

function isNextoBlockedByDom(): boolean {
  if (typeof document === "undefined") return false;
  const mobile = window.matchMedia?.("(max-width: 960px)").matches ?? false;
  if (mobile && document.querySelector(".nx .sidebar.is-open")) return true;
  return Boolean(document.querySelector('.nx[data-nexto-blocked="on"], ' + NEXTO_BLOCKING_SELECTOR));
}

function Spark() {
  return (
    <svg className="i spark" viewBox="0 0 24 24" aria-hidden>
      <path d="M10 2.5c.55 4.9 2.6 6.95 7.5 7.5-4.9.55-6.95 2.6-7.5 7.5-.55-4.9-2.6-6.95-7.5-7.5 4.9-.55 6.95-2.6 7.5-7.5Z" />
    </svg>
  );
}

function Banner({ title, body, action }: { title: string; body: string; action?: ReactNode }) {
  return (
    <DismissibleNotice resetKey={title}>
      <section className="banner" role="status">
        <div>
          <strong>{title}</strong>
          <p>{body}</p>
        </div>
        {action}
      </section>
    </DismissibleNotice>
  );
}

function Empty({ t, connected, onConnect }: { t: (key: NxKey, vars?: Record<string, string | number>) => string; connected: boolean; onConnect: () => void }) {
  return (
    <div className="card empty">
      <strong>{t("emptyTitle")}</strong>
      <span>{t("emptyBody")}</span>
      {!connected ? <button type="button" className="btn primary sm" onClick={onConnect}>{t("emptyConnect")}</button> : null}
    </div>
  );
}

export function ListView(props: {
  t: (key: NxKey, vars?: Record<string, string | number>) => string;
  title: string;
  onClearArea?: () => void;
  items: LifeItem[];
  loading: boolean;
  connected: boolean;
  statusFilter: StatusFilter;
  onStatus: (filter: StatusFilter) => void;
  /** Cerebro v1: el filtro "Por revisar" solo aparece si hay estados del cerebro (bandera encendida). */
  showReview?: boolean;
  showScheduled?: boolean;
  showNoAction?: boolean;
  locale: string;
  notes: AppNotification[];
  onOpen: (item: LifeItem) => void;
  onReadNote: (id: string) => void;
  onConnect: () => void;
  empty: string;
}) {
  return (
    <section>
      <div className="sec-h">
        <h2>{props.title}</h2>
        {props.onClearArea ? <button type="button" className="btn sm" onClick={props.onClearArea}><X className="i" />{props.t("clearFilter")}</button> : null}
      </div>
      <div className="filters" role="group" aria-label={props.t("statusFilterLabel")}>
        {([
          "open", "high",
          ...(props.showScheduled ? ["scheduled"] : []),
          ...(props.showReview ? ["review"] : []),
          ...(props.showNoAction ? ["no_action"] : []),
          "done", "all",
        ] as StatusFilter[]).map((filter) => (
          <button key={filter} type="button" aria-pressed={props.statusFilter === filter} data-status-filter={filter} className={props.statusFilter === filter ? "btn primary sm" : "btn sm"} onClick={() => props.onStatus(filter)}>
            {props.t(filter === "open" ? "filtersOpen" : filter === "done" ? "filtersDone" : filter === "high" ? "filtersHigh" : filter === "review" ? "filtersReview" : filter === "scheduled" ? "statusScheduled" : filter === "no_action" ? "statusNoAction" : "filtersAll")}
          </button>
        ))}
      </div>
      {props.loading ? <p className="empty">{props.t("loading")}</p> : props.items.length === 0 && props.notes.length === 0 ? (
        <Empty t={props.t} connected={props.connected} onConnect={props.onConnect} />
      ) : (
        <div className="card">
          {props.notes.map((note) => (
            <button key={note.id} type="button" className="ev" style={{ width: "100%", background: "transparent", border: 0, color: "inherit" }} onClick={() => props.onReadNote(note.id)}>
              <span className="tm">{formatClock(note.created_at, props.locale)}</span>
              <span className="dot a-security"><i /></span>
              <div className="tile">!</div>
              <div style={{ minWidth: 0 }}>
                <div className="st">{note.title}</div>
                <div className="mt">{note.body}</div>
              </div>
              <span />
              <span />
            </button>
          ))}
          {props.items.map((item) => (
            <button key={item.id} type="button" className="ev" data-help-key="openCase" style={{ width: "100%", background: "transparent", border: 0, color: "inherit", textAlign: "left" }} onClick={() => props.onOpen(item)}>
              <span className="tm">{formatClock(item.when, props.locale)}</span>
              <span className={`dot ${areaChip(item.area)}`}><i /></span>
              <div className="tile">{(item.sender || "D").slice(0, 1)}</div>
              <div style={{ minWidth: 0 }}>
                <div className="st">{item.line || item.title}</div>
                <div className="mt">{areaLabel(props.t, item.area)}{item.sender ? ` · ${item.sender}` : ""}</div>
                {item.subject && item.subject !== item.line ? <div className="sj2" title={item.subject}>{props.t("subjectLabel")}: {item.subject}</div> : null}
              </div>
              <span className="pill" data-case-status={item.status}>{statusLabel(props.t, item.status)}</span>
              <ChevronRight className="i" />
            </button>
          ))}
          {props.items.length === 0 ? <p className="empty">{props.empty}</p> : null}
        </div>
      )}
    </section>
  );
}

export function CaseDetail(props: {
  t: (key: NxKey, vars?: Record<string, string | number>) => string;
  item: LifeItem | null;
  caseId: string;
  preview: boolean;
  locale: string;
  readAloud: boolean;
  language: Parameters<typeof speakText>[1];
  rate: number;
  onBack: () => void;
  onDone: (item: LifeItem) => void;
  onReopen: (item: LifeItem) => void;
  onDismiss: (item: LifeItem) => void;
  onDeactivate: (item: LifeItem) => void;
  onReactivate: (item: LifeItem) => void;
  onOpenMail: (messageId?: string | null) => void;
  onCaption: (text: string) => void;
}) {
  const [detail, setDetail] = useState<{
    summary?: string | null;
    requested_action?: string | null;
    metadata?: Record<string, unknown> | null;
    events?: Array<{ id: string; title: string; description: string | null; created_at: string }>;
    messages?: Array<{ id: string; subject?: string; sender?: string; snippet?: string; received_at?: string; is_primary?: boolean | null }>;
    insight?: MailInsight | null;
  } | null>(null);
  useEffect(() => {
    if (props.preview) return;
    let cancelled = false;
    void hmsJson<typeof detail>(`/api/hms/cases/${props.caseId}`, { cache: "no-store" })
      .then((payload) => {
        if (!cancelled) setDetail(payload);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [props.caseId, props.preview]);
  const insight = detail?.insight ?? props.item?.insight ?? null;
  const quotes = insightExcerpts(insight);
  const quoteMessageId = detail?.messages?.find((message) => message.is_primary)?.id ?? detail?.messages?.[0]?.id ?? props.item?.messageId ?? null;
  const line = props.item?.line || insightLine(insight, props.language) || stripCssNoise(detail?.summary) || "";
  const isDeactivated = Boolean(props.item?.deactivated || detail?.metadata?.deactivated === true);
  return (
    <div className="case-view">
      <header className="topbar case-top">
        <div className="crumbs">
          <button type="button" className="back" aria-label={props.t("caseBack")} onClick={props.onBack}><X className="i" /></button>
          <b>{props.item?.line || props.item?.title || props.t("openCase")}</b>
        </div>
        <div className="bar-actions">
          <span className="ro-pill"><Lock className="i sm" />{props.t("caseReadOnly")}</span>
          {props.item && isDeactivated ? (
            <button type="button" className="btn primary" data-testid="case-reactivate" onClick={() => props.onReactivate(props.item as LifeItem)}>
              <RotateCcw className="i" />{props.t("caseReactivate")}
            </button>
          ) : props.item && isClosedStatus(props.item.status) ? (
            <>
              <button type="button" className="btn" data-testid="case-reopen" onClick={() => props.onReopen(props.item as LifeItem)}><RotateCcw className="i" />{props.t("caseReopen")}</button>
              <button type="button" className="btn" data-testid="case-deactivate" onClick={() => props.onDeactivate(props.item as LifeItem)}><BellOff className="i" />{props.t("caseDeactivate")}</button>
            </>
          ) : props.item ? (
            <>
              <button type="button" className="btn" data-testid="case-done" onClick={() => props.onDone(props.item as LifeItem)}><Check className="i" />{props.t("done")}</button>
              <button type="button" className="btn" data-testid="case-dismiss" onClick={() => props.onDismiss(props.item as LifeItem)}><Ban className="i" />{props.t("caseDismiss")}</button>
              <button type="button" className="btn" data-testid="case-deactivate" onClick={() => props.onDeactivate(props.item as LifeItem)}><BellOff className="i" />{props.t("caseDeactivate")}</button>
            </>
          ) : null}
        </div>
      </header>
      <section className="card hero case-hero">
        <div>
          <div className="chips">
            {props.item ? <span className={`chip ${areaChip(props.item.area)}`}>{areaLabel(props.t, props.item.area)}</span> : null}
            {props.item && props.item.source === "case" ? <span className="pill" data-case-status={props.item.status}>{statusLabel(props.t, props.item.status)}</span> : null}
            {props.item?.reconciled ? <span className="pill ok">{props.t("reconciled")}</span> : null}
            {isDeactivated ? <span className="pill" data-testid="case-deactivated-badge">{props.t("caseDeactivatedBadge")}</span> : null}
          </div>
          <div className="ai-label"><Spark />{props.t("caseOneLine")}</div>
          <div className="case-line">
            <h1 className="statement">{line}</h1>
            {props.readAloud ? (
              <button type="button" className="listen" onClick={() => { speakText(line, props.language, props.rate); props.onCaption(line); }}>
                <Volume2 className="i" />{props.t("listen")}
              </button>
            ) : null}
          </div>
          {props.item?.subject && props.item.subject !== line ? (
            <p className="case-subject"><b>{props.t("subjectLabel")}:</b> {props.item.subject}</p>
          ) : null}
          <p className="case-note">{props.t("caseNotBalance")}</p>
        </div>
      </section>
      <div className="case-grid case-body">
        <div className="case-main">
        {quotes.length > 0 ? (
          <section className="card quotes-box" data-testid="case-quotes">
            <div className="card-h">
              <h3><Mail className="i" />{props.t("caseQuotesTitle")}</h3>
              {quoteMessageId ? (
                <button type="button" className="btn sm" onClick={() => props.onOpenMail(quoteMessageId)}>{props.t("caseQuotesOpen")}</button>
              ) : null}
            </div>
            <div className="quotes-body">
              <p className="quotes-note">{props.t("caseQuotesNote")}</p>
              {quotes.map((quote) => (
                <blockquote key={quote} className="quote">{quote}</blockquote>
              ))}
            </div>
          </section>
        ) : null}
        {quoteMessageId ? <AttachmentList messageId={quoteMessageId} preview={props.preview} /> : null}
        <section className="card">
          <div className="card-h"><h3>{props.t("caseEvents")}</h3></div>
          <div className="tl">
            {(detail?.events ?? []).length === 0 ? <p className="empty">{props.t("timelineEmpty")}</p> : detail?.events?.map((event) => (
              <div className="step" key={event.id}>
                <div className="node" />
                <div>
                  <div className="hd"><div className="ttl">{event.title}</div><span className="when">{formatWhen(event.created_at, props.locale)}</span></div>
                  {event.description && stripCssNoise(event.description) ? <div className="ds">{stripCssNoise(event.description)}</div> : null}
                </div>
              </div>
            ))}
          </div>
        </section>
        </div>
        <aside className="case-side">
          <section className="card next-box">
            <div className="ai-label">{props.t("caseNext")}</div>
            <div className="big">{detail?.requested_action || props.item?.requestedAction || props.t("actionFallback")}</div>
          </section>
          <section className="card">
            <div className="card-h"><h3><Mail className="i" />{props.t("caseSources")}</h3></div>
            {(detail?.messages ?? []).length === 0 ? <p className="empty">{props.t("timelineEmpty")}</p> : detail?.messages?.map((message) => (
              <button key={message.id} type="button" className="src" onClick={() => props.onOpenMail(message.id)}>
                <Mail className="i" />
                <div className="src-text">
                  <div className="sj">{cleanDisplayText(message.subject) || cleanDisplayText(message.snippet)}</div>
                  <div className="fr">{message.sender}</div>
                </div>
                <span className="dt">{props.t("caseOpenMail")}</span>
              </button>
            ))}
          </section>
        </aside>
      </div>
    </div>
  );
}

function Tab({ icon, helpKey, label, on, onClick }: { icon: ReactNode; helpKey?: string; label: string; on: boolean; onClick: () => void }) {
  return (
    <button type="button" className={on ? "on" : undefined} data-help-key={helpKey} onClick={onClick}>
      {icon}
      <span>{label}</span>
    </button>
  );
}

type Dictation = {
  lang: string;
  start: () => void;
  onresult: ((event: { results?: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
};

export function filterItems(items: LifeItem[], view: ViewId, area: LifeAreaId | "all", status: StatusFilter, prefs: NucleoPrefs): LifeItem[] {
  return items.filter((item) => {
    if (view === "money" && item.area !== "money" && item.area !== "bills") return false;
    if (view === "orders" && item.area !== "orders") return false;
    if (view === "subs" && item.area !== "subscriptions") return false;
    if (view === "alerts" && !(item.area === "security" || item.priority === "high" || item.priority === "critical" || itemMatchesRules(item, prefs.alertRules))) return false;
    if (view === "areas" && area !== "all" && item.area !== area) return false;
    if (status === "open" && !isOpenStatus(item.status)) return false;
    if (status === "done" && isOpenStatus(item.status)) return false;
    if (status === "review" && !item.needsReview) return false;
    if ((status === "scheduled" || status === "no_action") && item.status !== status) return false;
    if (status === "high" && item.priority !== "high" && item.priority !== "critical" && urgencyOf(item) !== "high") return false;
    return true;
  });
}

function formatWhen(iso: string, locale: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat(locale, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }).format(date);
}

function formatClock(iso: string, locale: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat(locale, { hour: "numeric", minute: "2-digit" }).format(date);
}

function initials(value: string): string {
  return value.split(/\s+|@/).filter(Boolean).slice(0, 2).map((part) => part[0]?.toUpperCase() ?? "").join("") || "DX";
}

function firstName(name: string, email: string): string {
  return (name || email).split(/[\s@]/)[0] || "Donexto";
}

function providerName(provider: string | null, email: string | null): string {
  const value = `${provider || ""} ${email || ""}`.toLowerCase();
  if (value.includes("outlook") || value.includes("hotmail") || value.includes("microsoft") || value.includes("live.")) return "Outlook";
  if (value.includes("yahoo")) return "Yahoo";
  if (value.includes("gmail") || value.includes("google")) return "Gmail";
  return "Mail";
}

function platformKey(platform: string): NxKey {
  if (platform === "ios") return "platformIos";
  if (platform === "android") return "platformAndroid";
  if (platform === "macos") return "platformMac";
  if (platform === "windows") return "platformWindows";
  if (platform === "linux") return "platformLinux";
  return "platformDesktop";
}

function emptyCopy(t: (key: NxKey) => string, view: ViewId): string {
  if (view === "orders") return t("ordersEmpty");
  if (view === "subs") return t("subsEmpty");
  if (view === "money") return t("moneyEmpty");
  if (view === "alerts") return t("alertsEmpty");
  return t("emptyTitle");
}

function statusLabel(t: (key: NxKey) => string, status: string): string {
  if (status === "new") return t("statusNew");
  if (status === "analyzing") return t("statusAnalyzing");
  if (status === "in_progress") return t("statusInProgress");
  if (status === "waiting_internal" || status === "waiting_external") return t("statusWaiting");
  if (status === "delegated") return t("statusDelegated");
  if (status === "resolved" || status === "done") return t("statusResolved");
  if (status === "closed" || status === "archived") return t("statusClosed");
  if (status === "scheduled") return t("statusScheduled");
  if (status === "no_action") return t("statusNoAction");
  if (status === "needs_review") return t("statusNeedsReview");
  return t("statusUnknown");
}

function syncNote(t: (key: NxKey, vars?: Record<string, string | number>) => string, state: MailSyncState | undefined): { text: string; error: boolean } | null {
  if (!state || state.phase === "idle") return null;
  if (state.phase === "running") {
    return { text: state.downloaded ? t("mailSyncRunning") + " " + t("mailSyncProgress", { count: state.downloaded }) : t("mailSyncRunning"), error: false };
  }
  if (state.phase === "done") {
    const head = state.inserted === 0 ? t("mailSyncNone") : state.inserted === 1 ? t("mailSyncOne") : t("mailSyncMany", { count: state.inserted });
    return { text: head, error: false };
  }
  if (state.reason === "auth") return { text: t("mailSyncAuth"), error: true };
  if (state.reason === "timeout") return { text: t("mailSyncBackground"), error: false };
  return { text: t("mailSyncFailed"), error: true };
}

function MailSyncToast(props: {
  t: (key: NxKey, vars?: Record<string, string | number>) => string;
  state: MailSyncState;
  onClose?: () => void;
  onReconnect: () => void;
}) {
  const language = useOptionalLanguage()?.language ?? "es";
  const note = syncNote(props.t, props.state);
  // Cerrar el aviso durante la sincronización no la detiene; el resultado vuelve a mostrarse.
  const [hiddenRunning, setHiddenRunning] = useState(false);
  const [lastPhase, setLastPhase] = useState(props.state.phase);
  if (lastPhase !== props.state.phase) {
    setLastPhase(props.state.phase);
    setHiddenRunning(false);
  }
  if (!note) return null;
  if (hiddenRunning && props.state.phase === "running") return null;
  const running = props.state.phase === "running";
  const auth = props.state.phase === "error" && props.state.reason === "auth";
  const calmFailure = note.error && !auth;
  return (
    <div className={"sync-toast dx-apple-sync" + (note.error && auth ? " is-error" : "")} role={auth ? "alert" : "status"} aria-live="polite" data-testid="mail-sync-toast" data-running={running ? "true" : undefined}>
      {running ? null : props.state.phase === "done" ? <Check className="i" aria-hidden /> : <Mail className="i" aria-hidden />}
      <div className="dx-apple-sync-body">
        <span>{calmFailure ? NOTICE_TEXT[progressLang(language)].syncFailed : note.text}</span>
        {running ? <ImportMiniProgress language={language} /> : null}
      </div>
      {auth ? <button type="button" className="btn primary sm" onClick={props.onReconnect}>{props.t("mailSyncReconnect")}</button> : null}
      {running ? <NoticeCloseButton label={props.t("close")} onClose={() => setHiddenRunning(true)} testId="mail-sync-running-close" /> : null}
      {!running && props.onClose ? <button type="button" className="x" aria-label={props.t("close")} onClick={props.onClose}><X className="i sm" /></button> : null}
    </div>
  );
}
