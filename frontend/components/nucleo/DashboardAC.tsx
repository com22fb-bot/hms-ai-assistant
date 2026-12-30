"use client";

/**
 * Tablero Paquete I: una sola lista por urgencia, Pendientes con filtros,
 * Categorías completas y Alertas unificadas. La agenda sigue a la derecha.
 */
import { useState } from "react";
import { DismissibleNotice } from "@/components/FloatingNotice";
import { Ban, CalendarDays, Check, ChevronLeft, ChevronRight, Clock, MoreHorizontal, RefreshCw, RotateCcw, Sparkles, Volume2, X } from "lucide-react";

import type { DashKey } from "@/lib/nucleo/dashboardCopy";
import {
  agendaDays,
  categoryGroups,
  currencyOf,
  formatMoney,
  inTransit,
  monthTotals,
  stageOf,
  type AgendaItem,
  type Currency,
  type ListFilter,
  type Suggestion,
} from "@/lib/nucleo/dashboardAC";
import {
  attentionOf,
  isFamily,
  isPayment,
  isHistorical,
  pendingItems,
  reasonText,
  TODAY_BUCKETS,
  tr,
  type AlertEntry,
  type AttentionEntry,
  type CategoryId,
  type DownloadIssue,
  type PendingFilter,
  type TodayBucket,
} from "@/lib/nucleo/dashboardV3";
import { isOpenStatus, LIFE_AREA_IDS, type LifeAreaId, type LifeItem } from "@/lib/nucleo/lifeAreas";
import { caseStatusLabel, normalizeCaseStatus } from "@/lib/nucleo/caseStatus";
import type { AlertRule } from "@/lib/nucleo/prefs";
import type { AppNotification } from "@/lib/nucleo/pushClient";

import "./dashboard-ac.css";

export type DashT = (key: DashKey, vars?: Record<string, string | number>) => string;

export type RowActions = {
  t: DashT;
  lang: string;
  locale: string;
  areaLabel: (area: LifeAreaId) => string;
  onOpen: (item: LifeItem) => void;
  onDone: (item: LifeItem) => void;
  onSnooze: (item: LifeItem, hours: number) => void;
  onDismiss?: (item: LifeItem) => void;
  onReopen?: (item: LifeItem) => void;
  onUnsnooze?: (item: LifeItem) => void;
};

const PAGE = 30;
const SNOOZES: Array<[number, DashKey]> = [[1, "snooze1h"], [15, "snoozeTomorrow"], [72, "snooze3d"]];

function when(iso: string | null | undefined, locale: string, withTime = false): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat(locale, withTime ? { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" } : { weekday: "short", day: "numeric", month: "short" }).format(date);
}

export function DashRow(props: RowActions & { item: LifeItem; extra?: string; reason?: string; snoozedUntil?: string | null }) {
  const { item, t, lang } = props;
  const [menu, setMenu] = useState(false);
  const [more, setMore] = useState(false);
  const open = !["resolved", "closed", "archived", "no_action"].includes(item.status);
  const amount = item.amount === null ? "" : formatMoney(item.amount, currencyOf(item), props.locale);
  const meta = [props.extra, props.areaLabel(item.area), item.sender, item.dueAt ? when(item.dueAt, props.locale) : when(item.when, props.locale), amount]
    .filter(Boolean)
    .join(" · ");
  return (
    <li className="dx-row" data-testid="dx-row">
      <button type="button" className="dx-row-main" data-help-key="openCase" onClick={() => props.onOpen(item)}>
        <span className="dx-row-text">
          <b>{item.line || item.title}</b>
          {props.reason ? <span className="dx-reason" data-testid="dx-reason">{props.reason}</span> : null}
          {props.snoozedUntil ? <span className="dx-reason">{tr(lang, "Pospuesto hasta {date}", "Snoozed until {date}", { date: when(props.snoozedUntil, props.locale, true) })}</span> : null}
          {item.source === "case" && ["scheduled", "needs_review", "no_action", "unknown"].includes(normalizeCaseStatus(item.status)) ? (
            <span><span className="pill" data-case-status={normalizeCaseStatus(item.status)}>{caseStatusLabel(lang, item.status)}</span></span>
          ) : null}
          <small>{meta}</small>
        </span>
        <ChevronRight className="i sm" aria-hidden />
      </button>
      {open ? (
        <span className="dx-row-acts">
          <button type="button" className="btn primary sm" data-help-key="done" onClick={() => props.onDone(item)}><Check className="i sm" aria-hidden />{t("done")}</button>
          <span className="dx-snooze dx-desktop-act">
            <button type="button" className="btn sm" data-help-key="snooze" aria-expanded={menu} onClick={() => setMenu((value) => !value)}><Clock className="i sm" aria-hidden />{t("snooze")}</button>
            {menu ? (
              <span className="dx-snooze-menu card" role="menu">
                {SNOOZES.map(([hours, key]) => (
                  <button key={key} type="button" role="menuitem" onClick={() => { setMenu(false); props.onSnooze(item, hours); }}>{t(key)}</button>
                ))}
              </span>
            ) : null}
          </span>
          {props.onDismiss ? (
            <button type="button" className="btn sm dx-desktop-act" data-help-key="dismiss" data-testid="dx-dismiss" onClick={() => props.onDismiss?.(item)}>
              <Ban className="i sm" aria-hidden />{t("dismissCase")}
            </button>
          ) : null}
          {props.snoozedUntil && props.onUnsnooze ? (
            <button type="button" className="btn sm dx-desktop-act" data-help-key="unsnooze" onClick={() => props.onUnsnooze?.(item)}>{tr(lang, "Mostrar ahora", "Show now")}</button>
          ) : null}
          <span className="dx-snooze dx-mobile-act">
            <button type="button" className="btn sm" data-help-key="moreActions" aria-label={tr(lang, "Más acciones", "More actions")} aria-expanded={more} onClick={() => setMore((value) => !value)}>
              <MoreHorizontal className="i sm" aria-hidden />
            </button>
            {more ? (
              <span className="dx-snooze-menu card" role="menu">
                <small className="dx-menu-label">{t("snooze")}</small>
                {SNOOZES.map(([hours, key]) => (
                  <button key={key} type="button" role="menuitem" onClick={() => { setMore(false); props.onSnooze(item, hours); }}><Clock className="i sm" aria-hidden /> {t(key)}</button>
                ))}
                {props.snoozedUntil && props.onUnsnooze ? (
                  <button type="button" role="menuitem" onClick={() => { setMore(false); props.onUnsnooze?.(item); }}>{tr(lang, "Mostrar ahora", "Show now")}</button>
                ) : null}
                {props.onDismiss ? (
                  <button type="button" role="menuitem" onClick={() => { setMore(false); props.onDismiss?.(item); }}><Ban className="i sm" aria-hidden /> {t("dismissCase")}</button>
                ) : null}
              </span>
            ) : null}
          </span>
        </span>
      ) : props.onReopen && !item.deactivated ? (
        <span className="dx-row-acts">
          <button type="button" className="btn sm" data-help-key="reopen" onClick={() => props.onReopen?.(item)}><RotateCcw className="i sm" aria-hidden />{tr(lang, "Reabrir", "Reopen")}</button>
        </span>
      ) : null}
    </li>
  );
}

function Empty(props: { text: string; action?: { label: string; run: () => void } }) {
  return (
    <div className="dx-empty" role="note">
      <p>{props.text}</p>
      {props.action ? <button type="button" className="btn primary sm" onClick={props.action.run}>{props.action.label}</button> : null}
    </div>
  );
}

function PagedList(props: RowActions & {
  rows: LifeItem[];
  now: number;
  rules?: AlertRule[];
  snoozeMap?: Record<string, string>;
  showStage?: boolean;
}) {
  const [limit, setLimit] = useState(PAGE);
  const now = new Date(props.now);
  return (
    <>
      <ul className="dx-list card">
        {props.rows.slice(0, limit).map((item) => {
          const entry = attentionOf(item, now, props.rules ?? []);
          const until = props.snoozeMap?.[item.id];
          const snoozedUntil = until && Date.parse(until) > props.now ? until : null;
          return (
            <DashRow
              key={item.id}
              {...props}
              item={item}
              extra={props.showStage || item.area === "orders" ? props.t(("stage_" + stageOf(item)) as DashKey) : undefined}
              reason={entry ? reasonText(entry, props.lang, props.locale) : undefined}
              snoozedUntil={snoozedUntil}
            />
          );
        })}
      </ul>
      {props.rows.length > limit ? (
        <button type="button" className="btn sm dx-more" onClick={() => setLimit((n) => n + PAGE)}>
          {tr(props.lang, "Mostrar más ({shown} de {total})", "Show more ({shown} of {total})", { shown: limit, total: props.rows.length })}
        </button>
      ) : null}
    </>
  );
}

export type LoadState = {
  casesLoaded: number;
  casesTotal: number;
  threadsLoaded: number;
  threadsTotal: number;
  threadsError: boolean;
  busy: boolean;
  error: string | null;
};

export function LoadNotice(props: {
  lang: string;
  state: LoadState;
  onMoreCases: () => void;
  onAllCases: () => void;
  onMoreThreads: () => void;
  onRetryThreads: () => void;
  onStop?: () => void;
}) {
  const { lang, state } = props;
  const moreCases = state.casesLoaded < state.casesTotal;
  const moreThreads = state.threadsLoaded < state.threadsTotal;
  if (!moreCases && !moreThreads && !state.threadsError && !state.error) return null;
  return (
    <DismissibleNotice resetKey={String(Boolean(state.error || state.threadsError))}>
    <section className="card dx-notice" data-testid="dx-load-notice" data-help-key="loadMore" aria-live="polite">
      {moreCases ? (
        <>
          <p>{tr(lang, "Mostrando {n} de {total} casos. Hay más casos que todavía no se cargaron.", "Showing {n} of {total} cases. More cases have not been loaded yet.", { n: state.casesLoaded, total: state.casesTotal })}</p>
          <div className="dx-notice-acts">
            <button type="button" className="btn sm" disabled={state.busy} onClick={props.onMoreCases}>{tr(lang, "Cargar más casos", "Load more cases")}</button>
            <button type="button" className="btn sm" disabled={state.busy} onClick={props.onAllCases}>{tr(lang, "Cargar todos los casos", "Load all cases")}</button>
            {state.busy && props.onStop ? <button type="button" className="btn sm" onClick={props.onStop}>{tr(lang, "Detener", "Stop")}</button> : null}
          </div>
        </>
      ) : null}
      {state.threadsError ? (
        <div className="dx-notice-acts">
          <p role="alert">{tr(lang, "No se pudieron cargar algunos correos.", "Some emails could not be loaded.")}</p>
          <button type="button" className="btn sm" disabled={state.busy} onClick={props.onRetryThreads}>{tr(lang, "Reintentar", "Retry")}</button>
        </div>
      ) : moreThreads ? (
        <div className="dx-notice-acts">
          <p>{tr(lang, "Incluye {n} de {total} conversaciones de correo. Usa Correos para buscar en todas.", "Includes {n} of {total} email conversations. Use Mail to search all of them.", { n: state.threadsLoaded, total: state.threadsTotal })}</p>
          <button type="button" className="btn sm" disabled={state.busy} onClick={props.onMoreThreads}>{tr(lang, "Cargar más correos", "Load more emails")}</button>
        </div>
      ) : null}
      {state.busy ? <p className="dx-muted">{tr(lang, "Cargando…", "Loading…")}</p> : null}
      {state.error ? <p role="alert">{state.error}</p> : null}
    </section>
    </DismissibleNotice>
  );
}

function bucketTitle(bucket: TodayBucket, lang: string): string {
  if (bucket === "urgent") return tr(lang, "Urgente y vencido", "Urgent and overdue");
  if (bucket === "today") return tr(lang, "Para hoy", "For today");
  if (bucket === "week") return tr(lang, "Esta semana", "This week");
  return tr(lang, "Otros asuntos recientes", "Other recent matters");
}

export function TodayAC(props: RowActions & {
  items: LifeItem[];
  entries: AttentionEntry[];
  suggestions: Suggestion[];
  now: number;
  connected: boolean;
  loading: boolean;
  loadError: boolean;
  partial: boolean;
  download: DownloadIssue;
  readAloud: boolean;
  greeting: string;
  onSpeak: (text: string) => void;
  onPending: (filter: PendingFilter) => void;
  onSuggestion: (suggestion: Suggestion) => void;
  onDismissSuggestion: (id: string) => void;
  onConnect: () => void;
  onRefreshMail?: () => void;
  onOpenImport: () => void;
  onRetry: () => void;
  refreshBusy?: boolean;
  rules: AlertRule[];
}) {
  const { t, lang, entries } = props;
  const [limit, setLimit] = useState(15);
  if (!props.connected && !props.loading) {
    return <Empty text={t("emptyConnect")} action={{ label: t("connect"), run: props.onConnect }} />;
  }
  const incomplete = Boolean(props.download || props.loadError || props.partial);
  const count = entries.length;
  const main = props.loading && count === 0
    ? tr(lang, "Cargando tus pendientes…", "Loading your to-dos…")
    : count === 1 ? t("briefOne")
    : count > 1 ? t("briefMany", { count })
    : incomplete
      ? tr(lang, "No hay pendientes entre los datos cargados, pero la información está incompleta.", "No to-dos among the loaded data, but the information is incomplete.")
      : tr(lang, "Hoy no hay nada pendiente.", "Nothing pending today.");
  const history = props.items.filter((item) => isOpenStatus(item.status) && isHistorical(item, new Date(props.now)) && item.source === "case").length;
  const d = props.download;
  const downloadText = !d ? "" : d.kind === "running"
    ? tr(lang, "Todavía estamos descargando y analizando tu correo. Esta lista puede cambiar.", "Your email is still being downloaded and analyzed. This list may change.")
    : d.kind === "failed"
      ? tr(lang, "La última descarga falló. Lo que ves puede estar incompleto.", "The last download failed. What you see may be incomplete.")
      : d.kind === "partial"
        ? (d.errors
          ? tr(lang, "La descarga quedó incompleta: hubo {n} incidencias. Pueden faltar correos y pendientes.", "The download is incomplete: there were {n} issues. Some emails and to-dos may be missing.", { n: d.errors })
          : tr(lang, "La descarga quedó incompleta. Pueden faltar correos y pendientes.", "The download is incomplete. Some emails and to-dos may be missing."))
        : tr(lang, "Aún no terminas la primera descarga de tu correo.", "You have not finished the first download of your email.");
  const visible = entries.slice(0, limit);
  return (
    <div className="dx-today" data-testid="dx-today">
      <section className="card cc-action dx-brief" aria-labelledby="dx-brief-h" data-help-key="briefing" data-testid="dx-briefing">
        <header>
          <h2 id="dx-brief-h"><Sparkles className="i" aria-hidden />{props.greeting}</h2>
          <div className="dx-brief-acts">
            {props.onRefreshMail ? (
              <button type="button" className="btn sm" data-testid="dx-refresh-mail" data-help-key="refresh-mail" disabled={Boolean(props.refreshBusy)} onClick={props.onRefreshMail}>
                <RefreshCw className={props.refreshBusy ? "i sm app-spin" : "i sm"} aria-hidden />
                {props.refreshBusy ? t("refreshingMail") : t("refreshMail")}
              </button>
            ) : null}
            {props.readAloud ? (
              <button type="button" className="btn sm" data-help-key="listen" onClick={() => props.onSpeak([main, ...entries.slice(0, 3).map((e) => e.item.line || e.item.title)].join(". "))}>
                <Volume2 className="i sm" aria-hidden />{t("briefListen")}
              </button>
            ) : null}
          </div>
        </header>
        <p className="dx-brief-main">{main}</p>
      </section>

      {d ? (
        <DismissibleNotice resetKey={String(d?.kind ?? "")}>
        <section className="card dx-notice" role="status" data-testid="dx-download-warning" data-help-key="importIssues">
          <p>{downloadText}</p>
          {d.kind !== "running" ? (
            <div className="dx-notice-acts"><button type="button" className="btn sm" onClick={props.onOpenImport}>{tr(lang, "Ver descarga", "View download")}</button></div>
          ) : null}
        </section>
        </DismissibleNotice>
      ) : null}
      {props.loadError ? (
        <DismissibleNotice resetKey={""}>
        <section className="card dx-notice" role="alert">
          <p>{tr(lang, "No se pudo actualizar la lista. Algunos pendientes pueden no aparecer.", "The list could not be updated. Some to-dos may be missing.")}</p>
          <div className="dx-notice-acts"><button type="button" className="btn sm" onClick={props.onRetry}>{tr(lang, "Reintentar", "Retry")}</button></div>
        </section>
        </DismissibleNotice>
      ) : null}
      {props.partial ? (
        <DismissibleNotice resetKey={""}>
        <section className="card dx-notice" role="status">
          <p>{tr(lang, "Hay más casos o correos sin cargar; podrían incluir otros pendientes.", "More cases or emails are not loaded yet; they may include other to-dos.")}</p>
          <div className="dx-notice-acts"><button type="button" className="btn sm" onClick={() => props.onPending("open")}>{tr(lang, "Ir a Pendientes para cargarlos", "Go to To-dos to load them")}</button></div>
        </section>
        </DismissibleNotice>
      ) : null}

      <header className="dx-h"><h2>{t("inboxTitle")}</h2><span className="cc-note">{t("inboxHint")}</span></header>
      {TODAY_BUCKETS.map((bucket) => {
        const all = entries.filter((e) => e.bucket === bucket);
        const rows = visible.filter((e) => e.bucket === bucket);
        if (!rows.length) return null;
        return (
          <section key={bucket} className="card dx-group" data-testid={"dx-today-" + bucket} aria-label={bucketTitle(bucket, lang)}>
            <header><h3>{bucketTitle(bucket, lang)} <span className="dx-n">{all.length}</span></h3></header>
            <ul className="dx-list">
              {rows.map((e) => <DashRow key={e.item.id} {...props} item={e.item} reason={reasonText(e, lang, props.locale)} />)}
            </ul>
          </section>
        );
      })}
      {entries.length > limit ? (
        <button type="button" className="btn sm dx-more" onClick={() => setLimit((n) => n + 15)}>
          {tr(lang, "Mostrar más ({shown} de {total})", "Show more ({shown} of {total})", { shown: limit, total: entries.length })}
        </button>
      ) : null}
      <div className="dx-notice-acts">
        <button type="button" className="btn sm" data-help-key="nav-pending" onClick={() => props.onPending("open")}>{tr(lang, "Ver todos los pendientes", "See all to-dos")}</button>
        {history > 0 ? (
          <button type="button" className="btn sm" data-help-key="history" onClick={() => props.onPending("history")}>
            {tr(lang, "Historial: {n} asuntos antiguos", "History: {n} older matters", { n: history })}
          </button>
        ) : null}
      </div>

      {props.suggestions.length ? (
        <details className="card dx-suggest" data-help-key="suggestions">
          <summary>{t("suggestTitle")} ({props.suggestions.length})</summary>
          <ul>
            {props.suggestions.map((suggestion) => (
              <li key={suggestion.id}>
                <span>{suggestionText(t, suggestion)}</span>
                <span className="dx-row-acts">
                  <button type="button" className="btn primary sm" onClick={() => props.onSuggestion(suggestion)}>{suggestionCta(t, suggestion)}</button>
                  <button type="button" className="btn sm" onClick={() => props.onDismissSuggestion(suggestion.id)}>{t("dismiss")}</button>
                </span>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </div>
  );
}

function suggestionText(t: DashT, suggestion: Suggestion): string {
  if (suggestion.kind === "rule") return t("sugRule", { sender: suggestion.sender, count: suggestion.count });
  if (suggestion.kind === "doneDelivered") return t("sugDelivered", { count: suggestion.ids.length });
  if (suggestion.kind === "priceIncrease") return t("sugPrice", { title: suggestion.item.line || suggestion.item.title });
  if (suggestion.kind === "trialEnds") return t("sugTrial", { title: suggestion.agenda.title });
  return t("sugOld", { count: suggestion.ids.length });
}

function suggestionCta(t: DashT, suggestion: Suggestion): string {
  if (suggestion.kind === "rule") return t("sugRuleCta");
  if (suggestion.kind === "doneDelivered") return t("sugDeliveredCta");
  if (suggestion.kind === "priceIncrease") return t("sugPriceCta");
  if (suggestion.kind === "trialEnds") return t("sugTrialCta");
  return t("sugOldCta");
}

/* ---------------- Pendientes ---------------- */

export function PendingAC(props: RowActions & {
  items: LifeItem[];
  filter: PendingFilter;
  onFilter: (filter: PendingFilter) => void;
  category: CategoryId | "all";
  onCategory: (category: CategoryId | "all") => void;
  now: number;
  snoozed: (item: LifeItem) => boolean;
  snoozeMap: Record<string, string>;
  rules: AlertRule[];
  connected: boolean;
  loading: boolean;
  onConnect: () => void;
}) {
  const { lang, t } = props;
  const [search, setSearch] = useState("");
  if (!props.connected) return <Empty text={t("emptyConnect")} action={{ label: t("connect"), run: props.onConnect }} />;
  const now = new Date(props.now);
  const filters: Array<[PendingFilter, string]> = [
    ["open", tr(lang, "Pendientes", "To do")],
    ...(props.filter === "scheduled" || props.items.some((item) => item.source === "case" && item.status === "scheduled")
      ? [["scheduled", caseStatusLabel(lang, "scheduled")] as [PendingFilter, string]]
      : []),
    ["snoozed", tr(lang, "Pospuestos", "Snoozed")],
    ["done", tr(lang, "Hechos y descartados", "Done and dismissed")],
    ["history", tr(lang, "Historial", "History")],
  ];
  const fold = (s: string) => s.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
  const q = fold(search.trim());
  const rows = pendingItems(props.items, props.filter, props.category, now, props.snoozed, props.rules)
    .filter((item) => !q || fold([item.title, item.line, item.sender, item.subject ?? ""].join(" ")).includes(q));
  const empty: Record<PendingFilter, string> = {
    open: tr(lang, "No hay pendientes con estos filtros.", "No to-dos match these filters."),
    scheduled: tr(lang, "No hay pendientes con estos filtros.", "No to-dos match these filters."),
    snoozed: tr(lang, "No tienes asuntos pospuestos con estos filtros.", "You have no snoozed matters with these filters."),
    done: tr(lang, "No hay asuntos hechos o descartados con estos filtros.", "No done or dismissed matters with these filters."),
    history: tr(lang, "No hay asuntos antiguos con estos filtros.", "No older matters with these filters."),
  };
  return (
    <section className="dx-section" data-testid="dx-pending" data-help-key="pending">
      <div className="sec-h"><h2>{tr(lang, "Pendientes", "To-dos")}</h2></div>
      <div className="filters dx-filters" role="toolbar" aria-label={tr(lang, "Filtrar pendientes", "Filter to-dos")}>
        {filters.map(([id, label]) => {
          const n = pendingItems(props.items, id, props.category, now, props.snoozed, props.rules).length;
          return (
            <button key={id} type="button" className={props.filter === id ? "btn primary sm" : "btn sm"} aria-pressed={props.filter === id} data-testid={"dx-pending-" + id} onClick={() => props.onFilter(id)}>
              {label} ({n})
            </button>
          );
        })}
      </div>
      {props.filter === "history" ? (
        <p className="dx-muted">{tr(lang, "Asuntos sin actividad en más de 180 días. No se borraron ni se cerraron: siguen disponibles aquí.", "Matters with no activity for more than 180 days. They were not deleted or closed: they are still available here.")}</p>
      ) : null}
      <div className="dx-filter-row">
        <select className="dx-select" data-help-key="pendingFilter" aria-label={tr(lang, "Filtrar por categoría", "Filter by category")} value={props.category} onChange={(e) => props.onCategory(e.target.value as CategoryId | "all")}>
          <option value="all">{tr(lang, "Todas las categorías", "All categories")}</option>
          <option value="family">{t("themeFamily")}</option>
          {LIFE_AREA_IDS.map((area) => <option key={area} value={area}>{props.areaLabel(area)}</option>)}
        </select>
        <input className="dx-select" type="search" data-help-key="pendingFilter" aria-label={tr(lang, "Buscar en esta lista", "Search this list")} placeholder={tr(lang, "Buscar en esta lista", "Search this list")} value={search} onChange={(e) => setSearch(e.target.value)} />
      </div>
      {props.loading && !props.items.length ? <p className="dx-muted" role="status">{tr(lang, "Cargando…", "Loading…")}</p>
        : rows.length ? <PagedList key={props.filter + "|" + props.category + "|" + q} {...props} rows={rows} />
        : <Empty text={empty[props.filter]} />}
    </section>
  );
}

/* ---------------- Categorías ---------------- */

export function CategoriesAC(props: RowActions & {
  items: LifeItem[];
  area: CategoryId | null;
  onArea: (area: CategoryId | null) => void;
  snoozed: (item: LifeItem) => boolean;
  connected: boolean;
  onConnect: () => void;
  now: number;
}) {
  const { t, lang } = props;
  const [filter, setFilter] = useState<ListFilter>("open");
  const groups = categoryGroups(props.items, props.snoozed);
  if (!props.connected) return <Empty text={t("emptyConnect")} action={{ label: t("connect"), run: props.onConnect }} />;
  const family = props.items.filter(isFamily).sort((a, b) => b.when.localeCompare(a.when));
  const familyGroup = { area: "family" as CategoryId, items: family, open: family.filter((item) => isOpenStatus(item.status) && !props.snoozed(item)).length };
  const payments = props.items.filter(isPayment).sort((a, b) => b.when.localeCompare(a.when));
  const paymentGroup = { area: "payments" as CategoryId, items: payments, open: payments.filter((item) => isOpenStatus(item.status) && !props.snoozed(item)).length };
  const all: Array<{ area: CategoryId; items: LifeItem[]; open: number }> = [
    paymentGroup,
    familyGroup,
    ...groups,
  ];
  const label = (area: CategoryId) => area === "family" ? t("themeFamily") : area === "payments" ? t("themePayments") : props.areaLabel(area);
  if (props.area) {
    const group = all.find((entry) => entry.area === props.area);
    const rows = (group?.items ?? []).filter((item) => filter === "all" ? true : filter === "done" ? !isOpen(item) : isOpen(item) && !props.snoozed(item));
    if (props.area === "orders") rows.sort((a, b) => Number(inTransit(b)) - Number(inTransit(a)) || b.when.localeCompare(a.when));
    const showMoney = props.area === "payments" || props.area === "money" || props.area === "bills" || props.area === "subscriptions";
    const totals = monthTotals(props.items, new Date(props.now));
    const money = (Object.entries(totals) as Array<[Currency, { out: number; refunds: number; count: number }]>).filter(([, bucket]) => bucket.count > 0);
    return (
      <section className="dx-section" data-testid="dx-category-detail">
        <div className="sec-h">
          <button type="button" className="btn sm" onClick={() => props.onArea(null)}><ChevronLeft className="i sm" aria-hidden />{t("back")}</button>
          <h2>{label(props.area)}</h2>
        </div>
        {props.area === "family" ? <p className="dx-muted">{tr(lang, "Incluye hogar, salud, educación y otros correos sobre tu familia.", "Includes home, health, education, and other family emails.")}</p> : null}
        {showMoney ? (
          <div className="card dx-money" aria-label={t("monthTitle")} data-help-key="money">
            <b>{t("monthTitle")}</b>
            {money.length ? (
              <div className="dx-money-row">
                {money.map(([currency, bucket]) => (
                  <span key={currency}>
                    <small>{t("monthOut")} {currency}</small>
                    <strong>{formatMoney(bucket.out, currency, props.locale)}</strong>
                    {bucket.refunds ? <small>{t("monthRefunds")}: {formatMoney(bucket.refunds, currency, props.locale)}</small> : null}
                  </span>
                ))}
              </div>
            ) : <p className="dx-muted">{t("monthEmpty")}</p>}
            <small className="dx-muted">{t("monthNote")}</small>
          </div>
        ) : null}
        <div className="filters dx-filters" role="toolbar">
          {(["open", "done", "all"] as ListFilter[]).map((f) => (
            <button key={f} type="button" className={filter === f ? "btn primary sm" : "btn sm"} aria-pressed={filter === f} onClick={() => setFilter(f)}>
              {t(f === "open" ? "filterOpen" : f === "done" ? "filterDone" : "filterAll")}
            </button>
          ))}
        </div>
        {rows.length ? <PagedList key={props.area + filter} {...props} rows={rows} /> : <Empty text={filter === "done" ? t("emptyDone") : t("emptyCategory")} />}
      </section>
    );
  }
  const filled = all.filter((g) => g.items.length > 0);
  const empty = all.filter((g) => g.items.length === 0);
  const card = (group: { area: CategoryId; items: LifeItem[]; open: number }) => (
    <button key={group.area} type="button" className={group.items.length ? "card dx-cat" : "card dx-cat is-empty"} data-help-key="areaTile" data-testid={"dx-cat-" + group.area} onClick={() => { setFilter("open"); props.onArea(group.area); }}>
      <b>{label(group.area)}</b>
      <small>{group.items.length ? t("categoryOpen", { count: group.open }) : t("categoryNone")}</small>
      {group.items[0] ? <span className="dx-cat-line">{group.items[0].line || group.items[0].title}</span> : null}
    </button>
  );
  return (
    <section className="dx-section" data-testid="dx-categories" data-help-key="areas">
      <div className="sec-h"><h2>{t("categoriesTitle")}</h2><span className="cc-note">{t("categoriesHint")}</span></div>
      {filled.length ? <div className="dx-cats">{filled.map(card)}</div> : <Empty text={tr(lang, "Todavía no hay correos en tus categorías.", "There are no emails in your categories yet.")} />}
      {empty.length ? (
        <details className="dx-empty-cats" data-testid="dx-empty-categories">
          <summary>{tr(lang, "Categorías sin correos ({n})", "Categories without emails ({n})", { n: empty.length })}</summary>
          <div className="dx-cats">{empty.map(card)}</div>
        </details>
      ) : null}
    </section>
  );
}

function isOpen(item: LifeItem): boolean {
  return !["resolved", "closed", "archived", "no_action"].includes(item.status);
}

/* ---------------- Alertas ---------------- */

export function AlertsAC(props: RowActions & {
  alerts: AlertEntry<AppNotification>[];
  now: number;
  onReadNote: (id: string) => void;
  onRules: () => void;
}) {
  const { lang } = props;
  const [limit, setLimit] = useState(PAGE);
  return (
    <section className="dx-section" data-testid="dx-alerts" data-help-key="alerts">
      <div className="sec-h">
        <h2>{tr(lang, "Alertas", "Alerts")} ({props.alerts.length})</h2>
        <button type="button" className="btn sm" data-help-key="rules" onClick={props.onRules}>{tr(lang, "Administrar reglas", "Manage rules")}</button>
      </div>
      <p className="dx-muted">{tr(lang, "Seguridad, prioridad alta, cambios de precio, tus reglas y avisos sin leer.", "Security, high priority, price changes, your rules, and unread notices.")}</p>
      {props.alerts.length ? (
        <ul className="dx-list card">
          {props.alerts.slice(0, limit).map((alert) => alert.type === "item" ? (
            <DashRow key={alert.key} {...props} item={alert.item} reason={reasonText({ item: alert.item, bucket: "recent", reason: alert.reason, rule: alert.rule }, lang, props.locale)} />
          ) : (
            <li key={alert.key} className="dx-row" data-testid="dx-alert-note">
              <div className="dx-row-text"><b>{alert.note.title}</b><small>{alert.note.body}</small></div>
              <button type="button" className="btn sm" data-help-key="readNote" onClick={() => props.onReadNote(alert.note.id)}>{tr(lang, "Marcar como leído", "Mark as read")}</button>
            </li>
          ))}
        </ul>
      ) : <Empty text={tr(lang, "No tienes alertas pendientes.", "You have no pending alerts.")} />}
      {props.alerts.length > limit ? (
        <button type="button" className="btn sm dx-more" onClick={() => setLimit((n) => n + PAGE)}>
          {tr(lang, "Mostrar más ({shown} de {total})", "Show more ({shown} of {total})", { shown: limit, total: props.alerts.length })}
        </button>
      ) : null}
    </section>
  );
}

/* ---------------- Agenda ---------------- */

export function AgendaPanel(props: {
  t: DashT;
  lang: string;
  locale: string;
  items: AgendaItem[];
  now: number;
  extraction: boolean;
  loading: boolean;
  error?: boolean;
  onRetry?: () => void;
  onOpenSource: (item: AgendaItem) => void;
  onClose?: () => void;
  full?: boolean;
}) {
  const { t, lang } = props;
  const days = agendaDays(props.items, new Date(props.now));
  return (
    <aside className={props.full ? "dx-agenda dx-agenda-full card" : "dx-agenda"} aria-labelledby={props.full ? "dx-agenda-full-h" : "dx-agenda-h"} data-testid="dx-agenda" data-help-key="agenda">
      <header className={props.onClose ? "dx-modal-sticky-head" : undefined}>
        <h2 id={props.full ? "dx-agenda-full-h" : "dx-agenda-h"}><CalendarDays className="i" aria-hidden />{t("agendaTitle")}</h2>
        {props.onClose ? <button type="button" className="x dx-modal-close" data-dx-close="" aria-label={t("back")} onClick={props.onClose}><X className="i sm" /></button> : null}
      </header>
      <small className="dx-muted">{t("agendaHint")}</small>
      {props.error ? (
        <DismissibleNotice resetKey={""}>
        <div className="dx-notice" role="alert" data-testid="dx-agenda-error">
          <p>{tr(lang, "No se pudo cargar la agenda. Esto no significa que no tengas fechas.", "The agenda could not be loaded. This does not mean you have no dates.")}</p>
          {props.onRetry ? <button type="button" className="btn sm" onClick={props.onRetry}>{tr(lang, "Reintentar", "Retry")}</button> : null}
        </div>
        </DismissibleNotice>
      ) : null}
      {days.length ? days.map((day) => (
        <section key={day.bucket} className="dx-agenda-day">
          <h3>{t(("bucket_" + day.bucket) as DashKey)}</h3>
          <ul>
            {day.items.map((item) => (
              <li key={item.source_type + item.source_id + item.kind}>
                <button type="button" className={item.status === "cancelled" ? "dx-ag is-cancelled" : "dx-ag"} onClick={() => props.onOpenSource(item)}>
                  <small>{when(item.starts_at, props.locale, item.time_known)} · {t(("kind_" + item.kind) as DashKey)}{item.status === "changed" || item.status === "cancelled" ? " · " + t(("status_" + item.status) as DashKey) : item.status !== "active" ? " · " + caseStatusLabel(props.lang, "unknown") : ""}</small>
                  <span>{item.title}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )) : props.error ? null : props.loading ? <p className="dx-muted" role="status">{tr(lang, "Cargando agenda…", "Loading agenda…")}</p> : <p className="dx-muted">{t("agendaEmpty")}</p>}
      {!props.extraction && !props.error ? <p className="dx-muted dx-agenda-note">{t("agendaOff")}</p> : null}
    </aside>
  );
}
