"use client";

/**
 * Tablero A+C: Bandeja de acción (A) + Asistente proactivo (C), con la agenda
 * a la derecha y "Categorías". Mismo patrón en todas las secciones:
 * lista → detalle (Abrir) → Hecho / Posponer.
 */
import { useState } from "react";
import { Ban, CalendarDays, Check, ChevronLeft, ChevronRight, Clock, RefreshCw, Sparkles, Volume2, X } from "lucide-react";

import type { DashKey } from "@/lib/nucleo/dashboardCopy";
import {
  actionInbox,
  agendaDays,
  categoryGroups,
  currencyOf,
  formatMoney,
  inTransit,
  monthTotals,
  realNotes,
  sectionItems,
  stageOf,
  themeOf,
  type AgendaItem,
  type Briefing,
  type Currency,
  type DashView,
  type ListFilter,
  type Suggestion,
  type ThemeId,
} from "@/lib/nucleo/dashboardAC";
import type { LifeAreaId, LifeItem } from "@/lib/nucleo/lifeAreas";
import type { AppNotification } from "@/lib/nucleo/pushClient";

import "./dashboard-ac.css";

export type DashT = (key: DashKey, vars?: Record<string, string | number>) => string;

type RowActions = {
  t: DashT;
  locale: string;
  areaLabel: (area: LifeAreaId) => string;
  onOpen: (item: LifeItem) => void;
  onDone: (item: LifeItem) => void;
  onSnooze: (item: LifeItem, hours: number) => void;
  onDismiss?: (item: LifeItem) => void;
};

const THEME_KEY: Record<ThemeId, DashKey> = {
  payments: "themePayments",
  orders: "themeOrders",
  security: "themeSecurity",
  family: "themeFamily",
};
const THEME_VIEW: Record<ThemeId, DashView> = { payments: "payments", orders: "orders", security: "security", family: "categories" };

function when(iso: string | null | undefined, locale: string, withTime = false): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat(locale, withTime ? { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" } : { weekday: "short", day: "numeric", month: "short" }).format(date);
}

function amountText(item: LifeItem, locale: string): string {
  if (item.amount === null) return "";
  return formatMoney(item.amount, currencyOf(item), locale);
}

/** Una fila: toda la fila abre el detalle; Hecho es la acción principal; Posponer abre 3 opciones. */
export function DashRow(props: RowActions & { item: LifeItem; extra?: string }) {
  const { item, t } = props;
  const [menu, setMenu] = useState(false);
  const open = !["resolved", "closed", "archived", "no_action"].includes(item.status);
  const meta = [props.extra, props.areaLabel(item.area), item.sender, item.dueAt ? when(item.dueAt, props.locale) : when(item.when, props.locale), amountText(item, props.locale)]
    .filter(Boolean)
    .join(" · ");
  return (
    <li className="dx-row" data-testid="dx-row">
      <button type="button" className="dx-row-main" data-help-key="openCase" onClick={() => props.onOpen(item)}>
        <span className="dx-row-text">
          <b>{item.line || item.title}</b>
          <small>{meta}</small>
        </span>
        <ChevronRight className="i sm" aria-hidden />
      </button>
      {open ? (
        <span className="dx-row-acts">
          <button type="button" className="btn primary sm" data-help-key="done" onClick={() => props.onDone(item)}><Check className="i sm" aria-hidden />{t("done")}</button>
          <span className="dx-snooze">
            <button type="button" className="btn sm" aria-expanded={menu} onClick={() => setMenu((value) => !value)}><Clock className="i sm" aria-hidden />{t("snooze")}</button>
            {menu ? (
              <span className="dx-snooze-menu card" role="menu">
                {([[1, "snooze1h"], [15, "snoozeTomorrow"], [72, "snooze3d"]] as Array<[number, DashKey]>).map(([hours, key]) => (
                  <button key={key} type="button" role="menuitem" onClick={() => { setMenu(false); props.onSnooze(item, hours); }}>{t(key)}</button>
                ))}
              </span>
            ) : null}
          </span>
          {props.onDismiss ? (
            <button type="button" className="btn sm" data-testid="dx-dismiss" onClick={() => props.onDismiss?.(item)}>
              <Ban className="i sm" aria-hidden />{t("dismissCase")}
            </button>
          ) : null}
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

function Filters(props: { t: DashT; value: ListFilter; onChange: (value: ListFilter) => void }) {
  return (
    <div className="filters dx-filters" role="toolbar">
      {(["open", "done", "all"] as ListFilter[]).map((filter) => (
        <button key={filter} type="button" className={props.value === filter ? "btn primary sm" : "btn sm"} aria-pressed={props.value === filter} onClick={() => props.onChange(filter)}>
          {props.t(filter === "open" ? "filterOpen" : filter === "done" ? "filterDone" : "filterAll")}
        </button>
      ))}
    </div>
  );
}

/* ---------------- Hoy ---------------- */

export function TodayAC(props: RowActions & {
  items: LifeItem[];
  briefing: Briefing;
  suggestions: Suggestion[];
  now: number;
  connected: boolean;
  loading: boolean;
  readAloud: boolean;
  greeting: string;
  snoozed: (item: LifeItem) => boolean;
  onSpeak: (text: string) => void;
  onNavigate: (view: DashView, area?: LifeAreaId) => void;
  onSuggestion: (suggestion: Suggestion) => void;
  onDismissSuggestion: (id: string) => void;
  onConnect: () => void;
  onRefreshMail?: () => void;
  refreshBusy?: boolean;
}) {
  const { t, briefing } = props;
  const groups = actionInbox(props.items, new Date(props.now), props.snoozed);
  const money = (Object.entries(briefing.money) as Array<[Currency, { out: number }]>)
    .filter(([, bucket]) => bucket.out > 0)
    .map(([currency, bucket]) => formatMoney(bucket.out, currency, props.locale));
  const lines = [
    briefing.actions === 0 ? t("briefNone") : briefing.actions === 1 ? t("briefOne") : t("briefMany", { count: briefing.actions }),
    briefing.top[0] ? t("briefFirst", { line: (briefing.top[0].line || briefing.top[0].title).replace(/[.\s]+$/, "") }) : "",
    briefing.agendaToday ? t("briefAgendaToday", { count: briefing.agendaToday }) : "",
    briefing.agendaWeek ? t("briefAgenda", { count: briefing.agendaWeek }) : "",
    briefing.deliveries ? (briefing.deliveries === 1 ? t("briefDeliveryOne") : t("briefDeliveries", { count: briefing.deliveries })) : "",
    briefing.renewals ? (briefing.renewals === 1 ? t("briefRenewalOne") : t("briefRenewals", { count: briefing.renewals })) : "",
    money.length ? t("briefMoney", { amounts: money.join(" + ") }) : "",
  ].filter(Boolean);
  if (!props.connected && !props.loading) {
    return <Empty text={t("emptyConnect")} action={{ label: t("connect"), run: props.onConnect }} />;
  }
  return (
    <div className="dx-today">
      <section className="card cc-action dx-brief" aria-labelledby="dx-brief-h" data-help-key="briefing" data-testid="dx-briefing">
        <header>
          <h2 id="dx-brief-h"><Sparkles className="i" aria-hidden />{props.greeting}</h2>
          <div className="dx-brief-acts">
            {props.onRefreshMail ? (
              <button
                type="button"
                className="btn sm"
                data-testid="dx-refresh-mail"
                data-help-key="refresh-mail"
                disabled={Boolean(props.refreshBusy)}
                onClick={props.onRefreshMail}
              >
                <RefreshCw className={props.refreshBusy ? "i sm app-spin" : "i sm"} aria-hidden />
                {props.refreshBusy ? t("refreshingMail") : t("refreshMail")}
              </button>
            ) : null}
            {props.readAloud ? (
              <button type="button" className="btn sm" onClick={() => props.onSpeak(lines.join(" "))}><Volume2 className="i sm" aria-hidden />{t("briefListen")}</button>
            ) : null}
          </div>
        </header>
        <p className="dx-brief-main">{lines[0]}</p>
        {lines.length > 1 ? <ul className="dx-brief-list">{lines.slice(1).map((line) => <li key={line}>{line}</li>)}</ul> : null}
        {briefing.top[0] ? (
          <button type="button" className="btn primary" onClick={() => props.onOpen(briefing.top[0])}>{t("briefGo")}<ChevronRight className="i sm" aria-hidden /></button>
        ) : null}
      </section>

      {props.suggestions.length ? (
        <section className="card dx-suggest" aria-labelledby="dx-sug-h" data-testid="dx-suggestions">
          <h2 id="dx-sug-h">{t("suggestTitle")}</h2>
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
        </section>
      ) : null}

      <header className="dx-h"><h2>{t("inboxTitle")}</h2><span className="cc-note">{t("inboxHint")}</span></header>
      <div className="dx-groups">
        {groups.map((group) => (
          <section key={group.theme} className="card dx-group" data-theme-group={group.theme} aria-label={t(THEME_KEY[group.theme])}>
            <header>
              <h3>{t(THEME_KEY[group.theme])} <span className="dx-n">{group.items.length}</span></h3>
              <button type="button" className="btn sm" onClick={() => props.onNavigate(THEME_VIEW[group.theme], group.theme === "family" ? "home" : undefined)}>{t("seeAll")}</button>
            </header>
            {group.items.length ? (
              <ul className="dx-list">
                {group.items.slice(0, 3).map((item) => <DashRow key={item.id} {...props} item={item} extra={group.theme === "orders" ? t(("stage_" + stageOf(item)) as DashKey) : undefined} />)}
              </ul>
            ) : <p className="dx-muted">{t("groupEmpty")}</p>}
          </section>
        ))}
      </div>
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

/* ---------------- Categorías ---------------- */

export function CategoriesAC(props: RowActions & {
  items: LifeItem[];
  area: LifeAreaId | null;
  onArea: (area: LifeAreaId | null) => void;
  snoozed: (item: LifeItem) => boolean;
  connected: boolean;
  onConnect: () => void;
}) {
  const { t } = props;
  const [filter, setFilter] = useState<ListFilter>("open");
  const groups = categoryGroups(props.items, props.snoozed);
  if (!props.connected) return <Empty text={t("emptyConnect")} action={{ label: t("connect"), run: props.onConnect }} />;
  if (props.area) {
    const group = groups.find((entry) => entry.area === props.area);
    const rows = (group?.items ?? []).filter((item) => filter === "all" ? true : filter === "done" ? !isOpen(item) : isOpen(item) && !props.snoozed(item));
    return (
      <section className="dx-section">
        <div className="sec-h">
          <button type="button" className="btn sm" onClick={() => props.onArea(null)}><ChevronLeft className="i sm" aria-hidden />{t("back")}</button>
          <h2>{props.areaLabel(props.area)}</h2>
        </div>
        <Filters t={t} value={filter} onChange={setFilter} />
        {rows.length ? <ul className="dx-list card">{rows.map((item) => <DashRow key={item.id} {...props} item={item} />)}</ul> : <Empty text={filter === "done" ? t("emptyDone") : t("emptyCategory")} />}
      </section>
    );
  }
  return (
    <section className="dx-section" data-testid="dx-categories">
      <div className="sec-h"><h2>{t("categoriesTitle")}</h2><span className="cc-note">{t("categoriesHint")}</span></div>
      <div className="dx-cats">
        {groups.map((group) => (
          <button key={group.area} type="button" className={group.items.length ? "card dx-cat" : "card dx-cat is-empty"} onClick={() => props.onArea(group.area)}>
            <b>{props.areaLabel(group.area)}</b>
            <small>{group.items.length ? t("categoryOpen", { count: group.open }) : t("categoryNone")}</small>
            {group.items[0] ? <span className="dx-cat-line">{group.items[0].line || group.items[0].title}</span> : null}
          </button>
        ))}
      </div>
    </section>
  );
}

function isOpen(item: LifeItem): boolean {
  return !["resolved", "closed", "archived", "no_action"].includes(item.status);
}

/* ---------------- Pagos y cargos / Pedidos / Seguridad ---------------- */

export function SectionAC(props: RowActions & {
  view: "payments" | "orders" | "security";
  items: LifeItem[];
  notes: AppNotification[];
  now: number;
  snoozed: (item: LifeItem) => boolean;
  connected: boolean;
  onConnect: () => void;
  onReadNote: (id: string) => void;
}) {
  const { t } = props;
  const [filter, setFilter] = useState<ListFilter>("open");
  const [tab, setTab] = useState<"payments" | "subscriptions">("payments");
  if (!props.connected) return <Empty text={t("emptyConnect")} action={{ label: t("connect"), run: props.onConnect }} />;
  const rows = sectionItems(props.items, props.view, filter, props.snoozed, tab);
  if (props.view === "orders") rows.sort((a, b) => Number(inTransit(b)) - Number(inTransit(a)) || b.when.localeCompare(a.when));
  const totals = monthTotals(props.items, new Date(props.now));
  const money = (Object.entries(totals) as Array<[Currency, { out: number; refunds: number; count: number }]>).filter(([, bucket]) => bucket.count > 0);
  const notes = props.view === "security" ? realNotes(props.notes) : [];
  const title = props.view === "payments" ? t("navPayments") : props.view === "orders" ? t("navOrders") : t("navSecurity");
  const empty = filter === "done" ? t("emptyDone") : props.view === "payments" ? (tab === "subscriptions" ? t("emptySubs") : t("emptyPayments")) : props.view === "orders" ? t("emptyOrders") : t("emptySecurity");
  return (
    <section className="dx-section" data-testid={"dx-" + props.view}>
      <div className="sec-h"><h2>{title}</h2></div>
      {props.view === "payments" ? (
        <>
          <div className="card dx-money" aria-label={t("monthTitle")}>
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
          <div className="filters dx-tabs" role="tablist">
            {(["payments", "subscriptions"] as const).map((value) => (
              <button key={value} type="button" role="tab" aria-selected={tab === value} className={tab === value ? "btn primary sm" : "btn sm"} onClick={() => setTab(value)}>{t(value === "payments" ? "tabPayments" : "tabSubs")}</button>
            ))}
          </div>
        </>
      ) : null}
      {notes.length ? (
        <div className="card dx-notes">
          <b>{t("securityNotes")}</b>
          {notes.map((note) => (
            <button key={note.id} type="button" className={note.read_at ? "dx-note" : "dx-note is-unread"} onClick={() => props.onReadNote(note.id)}>
              <span>{note.title}</span><small>{note.body}</small>
            </button>
          ))}
        </div>
      ) : null}
      <Filters t={t} value={filter} onChange={setFilter} />
      {rows.length ? (
        <ul className="dx-list card">
          {rows.map((item) => <DashRow key={item.id} {...props} item={item} extra={props.view === "orders" ? t(("stage_" + stageOf(item)) as DashKey) : themeOf(item) === "payments" && item.area === "subscriptions" && item.priceIncrease ? "↑" : undefined} />)}
        </ul>
      ) : <Empty text={empty} />}
    </section>
  );
}

/* ---------------- Agenda ---------------- */

export function AgendaPanel(props: {
  t: DashT;
  locale: string;
  items: AgendaItem[];
  now: number;
  extraction: boolean;
  loading: boolean;
  onOpenSource: (item: AgendaItem) => void;
  onClose?: () => void;
}) {
  const { t } = props;
  const days = agendaDays(props.items, new Date(props.now));
  return (
    <aside className="dx-agenda" aria-labelledby="dx-agenda-h" data-testid="dx-agenda">
      <header>
        <h2 id="dx-agenda-h"><CalendarDays className="i" aria-hidden />{t("agendaTitle")}</h2>
        {props.onClose ? <button type="button" className="x" aria-label={t("back")} onClick={props.onClose}><X className="i sm" /></button> : null}
      </header>
      <small className="dx-muted">{t("agendaHint")}</small>
      {days.length ? days.map((day) => (
        <section key={day.bucket} className="dx-agenda-day">
          <h3>{t(("bucket_" + day.bucket) as DashKey)}</h3>
          <ul>
            {day.items.map((item) => (
              <li key={item.source_type + item.source_id + item.kind}>
                <button type="button" className={item.status === "cancelled" ? "dx-ag is-cancelled" : "dx-ag"} onClick={() => props.onOpenSource(item)}>
                  <small>{when(item.starts_at, props.locale, item.time_known)} · {t(("kind_" + item.kind) as DashKey)}{item.status !== "active" ? " · " + t(("status_" + item.status) as DashKey) : ""}</small>
                  <span>{item.title}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )) : props.loading ? null : <p className="dx-muted">{t("agendaEmpty")}</p>}
      {!props.extraction ? <p className="dx-muted dx-agenda-note">{t("agendaOff")}</p> : null}
    </aside>
  );
}
