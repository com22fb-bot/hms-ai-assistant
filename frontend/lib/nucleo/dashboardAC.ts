/**
 * Tablero A+C (Bandeja de acción + Asistente proactivo), 16-dic-2026.
 *
 * Funciones PURAS (sin red, sin React) para que se prueben con node --test:
 * temas (Pagos y cargos, Pedidos, Seguridad, Familia), filtros, insignias sin
 * doble conteo, "Hecho" persistente para correos sin caso, moneda MXN/USD,
 * categorías, agenda, resumen del día y sugerencias por reglas (sin IA).
 */
import { dueBucket, orderStage, type OrderStage } from "./commandCenter.ts";
import { foldText, isOpenStatus, LIFE_AREA_IDS, type LifeAreaId, type LifeItem } from "./lifeAreas.ts";

export type ThemeId = "payments" | "orders" | "security" | "family";
export const THEMES: ThemeId[] = ["payments", "orders", "security", "family"];

export type DashView = "today" | "categories" | "payments" | "orders" | "security" | "settings";
/** Máximo 6 opciones de menú (pedido de Héctor). */
export const DASH_NAV: DashView[] = ["today", "categories", "payments", "orders", "security", "settings"];

const PAYMENT_AREAS = new Set<LifeAreaId>(["money", "bills", "subscriptions"]);
const FAMILY_AREAS = new Set<LifeAreaId>(["home", "health", "education"]);
/** Avisos de rutina: no son pendientes ni alertas (códigos y enlaces de acceso). */
const ROUTINE_KINDS = new Set(["verification_code", "magic_link"]);
const FAMILY_WORDS = /\b(familia|family|hij[oa]s?|escuela|colegio|school|kinder|guarderia|daycare|maestr[oa]|pediatra|vacuna|boleta|junta escolar)\b/;

export function isRoutine(item: Pick<LifeItem, "kind">): boolean {
  return Boolean(item.kind && ROUTINE_KINDS.has(item.kind));
}

export function themeOf(item: LifeItem): ThemeId | null {
  if (item.area === "promos") return null;
  if (PAYMENT_AREAS.has(item.area)) return "payments";
  if (item.area === "orders") return "orders";
  if (item.area === "security") return isRoutine(item) ? null : "security";
  if (FAMILY_AREAS.has(item.area)) return "family";
  if (FAMILY_WORDS.test(foldText([item.title, item.line, item.sender].filter(Boolean).join(" ")))) return "family";
  return null;
}

/* ---------- Hecho / Posponer persistentes ---------- */

export type DoneMap = Record<string, string>;
const KEEP_DONE_DAYS = 120;

/** Las líneas marcadas como hechas (también correos SIN caso) salen como resueltas. */
export function applyDone(items: LifeItem[], done: DoneMap): LifeItem[] {
  if (!done || !Object.keys(done).length) return items;
  return items.map((item) => {
    const ids = [item.id, ...(item.groupIds ?? [])];
    return ids.some((id) => done[id]) && isOpenStatus(item.status) ? { ...item, status: "resolved" } : item;
  });
}

export function markDoneIds(done: DoneMap, ids: string[], now = new Date()): DoneMap {
  const next = pruneDone(done, now);
  for (const id of ids) next[id] = now.toISOString();
  return next;
}

export function unmarkDoneIds(done: DoneMap, ids: string[]): DoneMap {
  const next = { ...done };
  for (const id of ids) delete next[id];
  return next;
}

export function pruneDone(done: DoneMap, now = new Date(), days = KEEP_DONE_DAYS): DoneMap {
  const limit = now.getTime() - days * 864e5;
  const entries = Object.entries(done ?? {}).filter(([, at]) => {
    const time = Date.parse(at);
    return Number.isFinite(time) && time >= limit;
  });
  // El servidor guarda como máximo 300: se quedan los más recientes.
  entries.sort((a, b) => b[1].localeCompare(a[1]));
  return Object.fromEntries(entries.slice(0, 280));
}

export function pruneSnooze(snooze: Record<string, string>, now = new Date()): Record<string, string> {
  return Object.fromEntries(Object.entries(snooze ?? {}).filter(([, until]) => Date.parse(until) > now.getTime()));
}

export type Snoozed = (item: LifeItem) => boolean;

/* ---------- Pedidos ---------- */

export function inTransit(item: LifeItem): boolean {
  if (item.area !== "orders" || !isOpenStatus(item.status)) return false;
  const stage = orderStage(item);
  return stage === "confirmed" || stage === "shipped";
}

export function stageOf(item: LifeItem): OrderStage {
  return orderStage(item);
}

/* ---------- Bandeja de acción (Hoy) ---------- */

/** ¿Pide acción? Casos abiertos, vencimientos de 7 días, prioridad alta, seguridad real, pedidos en camino. */
export function needsAction(item: LifeItem, now = new Date()): boolean {
  if (!isOpenStatus(item.status)) return false;
  const theme = themeOf(item);
  if (!theme) return false;
  const bucket = dueBucket(item, now);
  if (bucket === "overdue" || bucket === "today" || bucket === "tomorrow" || bucket === "week") return true;
  if (item.priority === "high" || item.priority === "critical") return true;
  if (theme === "security") return true;
  if (theme === "orders") return inTransit(item);
  if (item.source === "case") return true;
  return item.priceIncrease;
}

const URGENCY: Record<string, number> = { overdue: 0, today: 1, tomorrow: 2, week: 3, later: 5, none: 6 };

function rank(item: LifeItem, now: Date): number {
  const due = URGENCY[dueBucket(item, now)] ?? 6;
  const priority = item.priority === "critical" ? -2 : item.priority === "high" ? -1 : 0;
  return due + priority;
}

export type ActionGroup = { theme: ThemeId; items: LifeItem[] };

export function actionInbox(items: LifeItem[], now = new Date(), snoozed: Snoozed = () => false): ActionGroup[] {
  return THEMES.map((theme) => ({
    theme,
    items: items
      .filter((item) => !snoozed(item) && themeOf(item) === theme && needsAction(item, now))
      .sort((a, b) => rank(a, now) - rank(b, now) || b.when.localeCompare(a.when)),
  }));
}

/** Insignias: cada línea cuenta una sola vez. Hoy = pendientes; Pedidos = solo en camino. */
export function dashBadges(items: LifeItem[], now = new Date(), snoozed: Snoozed = () => false): Partial<Record<DashView, number>> {
  const ids = new Set<string>();
  for (const group of actionInbox(items, now, snoozed)) for (const item of group.items) ids.add(item.id);
  const transit = items.filter((item) => !snoozed(item) && inTransit(item)).length;
  return { today: ids.size, orders: transit };
}

/* ---------- Listas por sección ---------- */

export type ListFilter = "open" | "done" | "all";

export function sectionItems(items: LifeItem[], view: DashView, filter: ListFilter, snoozed: Snoozed = () => false, tab: "payments" | "subscriptions" = "payments"): LifeItem[] {
  return items.filter((item) => {
    if (view === "payments") {
      if (themeOf(item) !== "payments") return false;
      if (tab === "subscriptions" ? item.area !== "subscriptions" : item.area === "subscriptions") return false;
    } else if (view === "orders" && item.area !== "orders") return false;
    else if (view === "security" && themeOf(item) !== "security") return false;
    if (filter === "open") return isOpenStatus(item.status) && !snoozed(item);
    if (filter === "done") return !isOpenStatus(item.status);
    return true;
  });
}

/** Notificaciones que sí son alertas: nunca las de prueba. */
export function realNotes<T extends { notification_type?: string; title: string }>(notes: T[]): T[] {
  return notes.filter((note) => {
    const type = (note.notification_type || "").toLowerCase();
    return !type.includes("test") && !/\bprueba\b/i.test(note.title);
  });
}

/* ---------- Categorías ---------- */

export type CategoryGroup = { area: LifeAreaId; items: LifeItem[]; open: number };

/** TODAS las categorías: primero las que tienen correo (más pendientes arriba), luego las vacías. */
export function categoryGroups(items: LifeItem[], snoozed: Snoozed = () => false): CategoryGroup[] {
  const groups = LIFE_AREA_IDS.map((area) => {
    const own = items.filter((item) => item.area === area).sort((a, b) => b.when.localeCompare(a.when));
    return { area, items: own, open: own.filter((item) => isOpenStatus(item.status) && !snoozed(item)).length };
  });
  const order = (group: CategoryGroup) => LIFE_AREA_IDS.indexOf(group.area);
  return groups.sort((a, b) => {
    if (!a.items.length !== !b.items.length) return a.items.length ? -1 : 1;
    return b.open - a.open || order(a) - order(b);
  });
}

/* ---------- Dinero: moneda correcta ---------- */

export type Currency = "MXN" | "USD" | "EUR";
const ENGLISH = /\b(your|the|payment|order|receipt|charged|invoice|thank you|total)\b/;

export function currencyOf(item: Pick<LifeItem, "amountRaw" | "line" | "title" | "senderEmail" | "preview">): Currency {
  const raw = (item.amountRaw || "").toUpperCase();
  if (/€|EUR/.test(raw)) return "EUR";
  if (/USD|US\$|DOLARES|DÓLARES/.test(raw)) return "USD";
  if (/MXN|MX\$|PESOS/.test(raw)) return "MXN";
  const context = foldText([item.title, item.line, item.preview].filter(Boolean).join(" "));
  if (/\b(usd|dolares|dollars)\b/.test(context)) return "USD";
  if (/\b(mxn|pesos)\b/.test(context)) return "MXN";
  if ((item.senderEmail || "").toLowerCase().endsWith(".mx")) return "MXN";
  return ENGLISH.test(context) ? "USD" : "MXN";
}

export type MoneyTotals = Record<Currency, { out: number; refunds: number; count: number }>;

export function monthTotals(items: LifeItem[], now = new Date()): MoneyTotals {
  const totals: MoneyTotals = { MXN: { out: 0, refunds: 0, count: 0 }, USD: { out: 0, refunds: 0, count: 0 }, EUR: { out: 0, refunds: 0, count: 0 } };
  for (const item of items) {
    if (item.amount === null || themeOf(item) !== "payments" && item.area !== "orders") continue;
    const when = new Date(item.when);
    if (when.getFullYear() !== now.getFullYear() || when.getMonth() !== now.getMonth()) continue;
    const bucket = totals[currencyOf(item)];
    bucket.count += 1;
    if (item.refund) bucket.refunds += item.amount;
    else bucket.out += item.amount;
  }
  return totals;
}

export function formatMoney(value: number, currency: Currency, locale = "es-MX"): string {
  return new Intl.NumberFormat(locale, { style: "currency", currency, currencyDisplay: "code", maximumFractionDigits: 2 }).format(value);
}

/* ---------- Agenda (AGEN-01) ---------- */

export type AgendaKind = "due" | "delivery" | "renewal" | "trial_end" | "appointment" | "reservation" | "event";
export type AgendaItem = {
  source_type: "message" | "case";
  source_id: string;
  kind: AgendaKind;
  status: "active" | "changed" | "cancelled" | "unknown";
  starts_at: string;
  time_known: boolean;
  tz?: string;
  title: string;
};
export type AgendaBucket = "overdue" | "today" | "tomorrow" | "week" | "later";
export type AgendaDay = { bucket: AgendaBucket; items: AgendaItem[] };

function dayStart(date: Date): number {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
}

export function agendaBucket(item: Pick<AgendaItem, "starts_at" | "time_known">, now = new Date()): AgendaBucket {
  const when = new Date(item.starts_at);
  const diff = Math.round((dayStart(when) - dayStart(now)) / 864e5);
  if (diff < 0) return "overdue";
  if (diff === 0) return item.time_known && when.getTime() < now.getTime() ? "overdue" : "today";
  if (diff === 1) return "tomorrow";
  if (diff <= 7) return "week";
  return "later";
}

/** Agrupa por día; vencidos solo de la última semana; sin duplicados por título+día. */
export function agendaDays(items: AgendaItem[], now = new Date()): AgendaDay[] {
  const seen = new Set<string>();
  const order: AgendaBucket[] = ["overdue", "today", "tomorrow", "week", "later"];
  const days = new Map<AgendaBucket, AgendaItem[]>();
  const sorted = [...items].sort((a, b) => a.starts_at.localeCompare(b.starts_at));
  for (const item of sorted) {
    const key = foldText(item.title) + "|" + item.starts_at.slice(0, 10) + "|" + item.kind;
    if (seen.has(key)) continue;
    seen.add(key);
    const bucket = agendaBucket(item, now);
    if (bucket === "overdue" && now.getTime() - Date.parse(item.starts_at) > 7 * 864e5) continue;
    days.set(bucket, [...(days.get(bucket) ?? []), item]);
  }
  return order.filter((bucket) => days.has(bucket)).map((bucket) => ({ bucket, items: days.get(bucket) ?? [] }));
}

export function agendaUpcoming(items: AgendaItem[], now = new Date(), days = 7): AgendaItem[] {
  const limit = dayStart(now) + (days + 1) * 864e5;
  return items.filter((item) => item.status !== "cancelled" && Date.parse(item.starts_at) >= dayStart(now) && Date.parse(item.starts_at) < limit);
}

/* ---------- Resumen del día (C) ---------- */

export type Briefing = {
  actions: number;
  byTheme: Record<ThemeId, number>;
  top: LifeItem[];
  agendaToday: number;
  agendaWeek: number;
  deliveries: number;
  renewals: number;
  money: MoneyTotals;
};

export function dailyBriefing(items: LifeItem[], agenda: AgendaItem[], now = new Date(), snoozed: Snoozed = () => false): Briefing {
  const groups = actionInbox(items, now, snoozed);
  const byTheme = Object.fromEntries(groups.map((group) => [group.theme, group.items.length])) as Record<ThemeId, number>;
  const top = groups.flatMap((group) => group.items).sort((a, b) => rank(a, now) - rank(b, now)).slice(0, 3);
  const week = agendaUpcoming(agenda, now, 7);
  return {
    actions: groups.reduce((sum, group) => sum + group.items.length, 0),
    byTheme,
    top,
    agendaToday: week.filter((item) => agendaBucket(item, now) === "today").length,
    agendaWeek: week.length,
    deliveries: week.filter((item) => item.kind === "delivery").length,
    renewals: week.filter((item) => item.kind === "renewal" || item.kind === "trial_end").length,
    money: monthTotals(items, now),
  };
}

/* ---------- Sugerencias de Nexto (reglas, sin IA) ---------- */

export type Suggestion =
  | { id: string; kind: "rule"; sender: string; count: number }
  | { id: string; kind: "doneDelivered"; ids: string[] }
  | { id: string; kind: "priceIncrease"; item: LifeItem }
  | { id: string; kind: "trialEnds"; agenda: AgendaItem }
  | { id: string; kind: "doneOld"; ids: string[] };

export function suggestions(
  items: LifeItem[],
  agenda: AgendaItem[],
  rules: Array<{ kind: string; value: string }>,
  now = new Date(),
  dismissed: string[] = [],
): Suggestion[] {
  const out: Suggestion[] = [];
  const open = items.filter((item) => isOpenStatus(item.status));
  // 1) Un remitente que siempre trae cargos y aún no tiene regla.
  const senders = new Map<string, number>();
  for (const item of open) if (themeOf(item) === "payments" && item.sender) senders.set(item.sender, (senders.get(item.sender) ?? 0) + 1);
  const ruled = new Set(rules.filter((rule) => rule.kind === "sender").map((rule) => foldText(rule.value)));
  const best = [...senders.entries()].filter(([sender, count]) => count >= 2 && !ruled.has(foldText(sender))).sort((a, b) => b[1] - a[1])[0];
  if (best) out.push({ id: "rule:" + foldText(best[0]), kind: "rule", sender: best[0], count: best[1] });
  // 2) Pedidos ya entregados que siguen abiertos.
  const delivered = open.filter((item) => item.area === "orders" && orderStage(item) === "delivered").map((item) => item.id);
  if (delivered.length) out.push({ id: "delivered:" + delivered.length, kind: "doneDelivered", ids: delivered });
  // 3) Subida de precio.
  const increase = open.find((item) => item.priceIncrease);
  if (increase) out.push({ id: "price:" + increase.id, kind: "priceIncrease", item: increase });
  // 4) Fin de prueba gratis en los próximos 3 días.
  const trial = agendaUpcoming(agenda, now, 3).find((item) => item.kind === "trial_end");
  if (trial) out.push({ id: "trial:" + trial.source_id, kind: "trialEnds", agenda: trial });
  // 5) Avisos informativos de más de 30 días sin acción.
  const old = open
    .filter((item) => !needsAction(item, now) && now.getTime() - Date.parse(item.when) > 30 * 864e5)
    .map((item) => item.id);
  if (old.length >= 5) out.push({ id: "old:" + old.length, kind: "doneOld", ids: old });
  return out.filter((suggestion) => !dismissed.includes(suggestion.id)).slice(0, 3);
}

/* ---------- Nexto: interruptor en su propia pantalla ---------- */

/** Mismo resultado que el interruptor de Configuración › Apariencia. */
export function nextoSwitch(input: { guide: boolean; hiddenLocally: boolean }, on: boolean): { guide: boolean; hiddenLocally: boolean } {
  if (on) return { guide: true, hiddenLocally: false };
  return { guide: input.guide, hiddenLocally: true };
}
