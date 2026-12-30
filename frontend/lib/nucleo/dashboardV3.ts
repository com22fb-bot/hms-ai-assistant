/**
 * Paquete I: una sola lista por urgencia, para todas las categorías.
 * Solo presentación: no borra ni cierra casos. Lo histórico sigue en Pendientes › Historial.
 */
import { dayOffset } from "./commandCenter.ts";
import { isRoutine, realNotes, themeOf } from "./dashboardAC.ts";
import { foldText, isOpenStatus, type LifeAreaId, type LifeItem } from "./lifeAreas.ts";
import { ruleMatches } from "./rules.ts";
import type { AlertRule } from "./prefs.ts";

export const HISTORY_DAYS = 180;
const DAY = 864e5;

export type UiLang = "es" | "en" | "fr" | "it" | "pt";
export type Pair = readonly [string, string];
export function tr(lang: string, es: string, en: string, vars?: Record<string, string | number>): string {
  const text = lang === "es" ? es : en;
  return vars ? text.replace(/\{(\w+)\}/g, (_, k: string) => String(vars[k] ?? "")) : text;
}

export type TodayBucket = "urgent" | "today" | "week" | "recent";
export const TODAY_BUCKETS: TodayBucket[] = ["urgent", "today", "week", "recent"];
export type ReasonCode =
  | "overdue" | "dueToday" | "dueSoon" | "critical" | "high" | "security"
  | "orderProblem" | "payment" | "price" | "rule" | "review" | "action" | "case";

export type AttentionEntry = { item: LifeItem; bucket: TodayBucket; reason: ReasonCode; rule?: string };

type Snoozed = (item: LifeItem) => boolean;

function ageDays(item: LifeItem, now: Date): number {
  const t = Date.parse(item.when);
  return Number.isNaN(t) ? Number.POSITIVE_INFINITY : (now.getTime() - t) / DAY;
}

function dueOffset(item: LifeItem, now: Date): number | null {
  if (!item.dueAt || Number.isNaN(Date.parse(item.dueAt))) return null;
  return dayOffset(item.dueAt, now);
}

/** Histórico: sin actividad en 180 días y sin una fecha próxima o reciente. */
export function isHistorical(item: LifeItem, now = new Date()): boolean {
  if (ageDays(item, now) <= HISTORY_DAYS) return false;
  const due = dueOffset(item, now);
  if (due !== null && due >= -30) return false;
  return true;
}

const ORDER_PROBLEM = /\b(retras\w*|demor\w*|atras\w*|cancel\w*|anulad\w*|devuel\w*|devoluci\w*|reembols\w*|fall\w*|problema\w*|extravi\w*|no (se )?(pudo|puede|llego)|intento de entrega|delayed|delay|cancell?ed|returned|return|refund\w*|failed|failure|undeliverable|lost package|delivery exception|issue with)\b/;

export function orderProblem(item: LifeItem): boolean {
  if (item.area !== "orders") return false;
  const text = foldText([item.title, item.subject, item.line, item.requestedAction].filter(Boolean).join(" "));
  return ORDER_PROBLEM.test(text);
}

export function isFamily(item: LifeItem): boolean {
  return themeOf(item) === "family" || item.area === "home" || item.area === "health" || item.area === "education";
}

export type CategoryId = LifeAreaId | "family" | "payments";

export function isPayment(item: LifeItem): boolean {
  return item.area === "money" || item.area === "bills" || item.area === "subscriptions";
}

const INFO_KINDS = new Set(["receipt", "transfer_received", "transfer_sent", "statement", "order_delivered", "order_shipped", "order_placed", "promo", "terms_update", "social"]);

export function attentionOf(item: LifeItem, now = new Date(), rules: AlertRule[] = []): AttentionEntry | null {
  if (!isOpenStatus(item.status) || item.deactivated) return null;
  if (isHistorical(item, now)) return null;
  if (isRoutine(item)) return null;
  const rule = rules.find((r) => ruleMatches(r, item));
  if (item.area === "promos" && !rule) return null;

  const due = dueOffset(item, now);
  const kind = item.kind || item.insight?.kind || "";
  const high = item.priority === "high" || item.priority === "critical";

  if (item.area === "orders") {
    if (!orderProblem(item) && !rule) return null;
    if (orderProblem(item)) {
      return { item, bucket: high || (due !== null && due < 0) ? "urgent" : due === 0 ? "today" : due !== null && due > 0 && due <= 7 ? "week" : "recent", reason: "orderProblem" };
    }
  }

  if (due !== null && due < 0) return { item, bucket: "urgent", reason: "overdue" };
  if (item.priority === "critical") return { item, bucket: "urgent", reason: "critical" };
  if (due === 0) return { item, bucket: "today", reason: "dueToday" };
  if (due !== null && due <= 7) return { item, bucket: "week", reason: "dueSoon" };

  if (rule) return { item, bucket: high ? "today" : "recent", reason: "rule", rule: rule.value };
  if (item.area === "security") return { item, bucket: high ? "today" : "recent", reason: "security" };
  if (high) return { item, bucket: "today", reason: "high" };
  if (kind === "payment_declined" || kind === "debt_overdue") return { item, bucket: "today", reason: "payment" };
  if (item.priceIncrease) return { item, bucket: "recent", reason: "price" };
  if (item.needsReview) return { item, bucket: "recent", reason: "review" };
  if (INFO_KINDS.has(kind) && !item.requestedAction) return null;
  if (item.requestedAction && item.requestedAction.trim()) return { item, bucket: "recent", reason: "action" };
  if (item.source === "case" && item.priority !== "low" && item.area !== "social") return { item, bucket: "recent", reason: "case" };
  return null;
}

const PRIORITY: Record<string, number> = { critical: 0, high: 1, normal: 2, medium: 2, low: 3 };

function compareEntries(a: AttentionEntry, b: AttentionEntry): number {
  const bucket = TODAY_BUCKETS.indexOf(a.bucket) - TODAY_BUCKETS.indexOf(b.bucket);
  if (bucket) return bucket;
  const p = (PRIORITY[a.item.priority] ?? 2) - (PRIORITY[b.item.priority] ?? 2);
  if (a.bucket === "week" || a.bucket === "urgent") {
    const ad = a.item.dueAt ? Date.parse(a.item.dueAt) : Number.POSITIVE_INFINITY;
    const bd = b.item.dueAt ? Date.parse(b.item.dueAt) : Number.POSITIVE_INFINITY;
    if (a.item.priority === "critical" || b.item.priority === "critical") {
      if (p) return p;
    }
    if (ad !== bd && a.bucket === "week") return ad - bd;
  }
  if (p) return p;
  if (a.bucket === "urgent" && a.item.dueAt && b.item.dueAt) return a.item.dueAt.localeCompare(b.item.dueAt);
  return b.item.when.localeCompare(a.item.when);
}

export function todayEntries(items: LifeItem[], now = new Date(), snoozed: Snoozed = () => false, rules: AlertRule[] = []): AttentionEntry[] {
  const seen = new Set<string>();
  const out: AttentionEntry[] = [];
  for (const item of items) {
    if (seen.has(item.id) || snoozed(item)) continue;
    seen.add(item.id);
    const entry = attentionOf(item, now, rules);
    if (entry) out.push(entry);
  }
  return out.sort(compareEntries);
}

export function reasonText(entry: AttentionEntry, lang: string, locale: string): string {
  const { item, reason } = entry;
  const date = item.dueAt && !Number.isNaN(Date.parse(item.dueAt))
    ? new Intl.DateTimeFormat(locale, { day: "numeric", month: "short" }).format(new Date(item.dueAt))
    : "";
  switch (reason) {
    case "overdue": return tr(lang, "Venció el {date}", "Overdue since {date}", { date });
    case "dueToday": return tr(lang, "Es para hoy", "Due today");
    case "dueSoon": return tr(lang, "Fecha próxima: {date}", "Upcoming date: {date}", { date });
    case "critical": return tr(lang, "Prioridad crítica", "Critical priority");
    case "high": return tr(lang, "Prioridad alta", "High priority");
    case "security": return tr(lang, "Revisa esta alerta de seguridad", "Review this security alert");
    case "orderProblem": return tr(lang, "Tu pedido tiene un problema que conviene revisar", "Your order has a problem to review");
    case "payment": return tr(lang, "Hay un problema con este pago", "There is a problem with this payment");
    case "price": return tr(lang, "Subió el precio", "The price went up");
    case "rule": return tr(lang, "Coincide con tu regla «{rule}»", "Matches your rule “{rule}”", { rule: entry.rule ?? "" });
    case "review": return tr(lang, "Pendiente de revisar", "Needs review");
    case "action": return tr(lang, "Acción: {action}", "Action: {action}", { action: (item.requestedAction ?? "").trim() });
    default: return tr(lang, "Asunto abierto que requiere tu atención", "Open matter that needs your attention");
  }
}

export type PendingFilter = "open" | "scheduled" | "snoozed" | "done" | "history";

/** Todo caso abierto es accionable; los correos sin caso solo si piden atención o coinciden con una regla. */
export function isActionable(item: LifeItem, now: Date, rules: AlertRule[] = []): boolean {
  if (item.area === "promos" && !rules.some((r) => ruleMatches(r, item))) return false;
  if (isRoutine(item)) return false;
  if (item.source === "case") return true;
  return attentionOf(item, now, rules) !== null;
}

export function pendingItems(
  items: LifeItem[],
  filter: PendingFilter,
  category: CategoryId | "all",
  now: Date,
  snoozed: Snoozed,
  rules: AlertRule[] = [],
): LifeItem[] {
  const rows = items.filter((item) => {
    if (category === "family") {
      if (!isFamily(item)) return false;
    } else if (category === "payments") {
      if (!isPayment(item)) return false;
    } else if (category !== "all" && item.area !== category) return false;
    const open = isOpenStatus(item.status);
    if (filter === "scheduled") return item.source === "case" && item.status === "scheduled" && !snoozed(item);
    if (filter === "done") return !open;
    if (!open) return false;
    if (filter === "snoozed") return snoozed(item);
    if (snoozed(item)) return false;
    if (filter === "history") return isHistorical(item, now) && (item.source === "case" || item.area !== "promos");
    return !isHistorical(item, now) && isActionable(item, now, rules);
  });
  if (filter === "open") {
    const rank = (item: LifeItem) => {
      const e = attentionOf(item, now, rules);
      return e ? TODAY_BUCKETS.indexOf(e.bucket) : TODAY_BUCKETS.length;
    };
    return rows.sort((a, b) => rank(a) - rank(b) || (PRIORITY[a.priority] ?? 2) - (PRIORITY[b.priority] ?? 2) || b.when.localeCompare(a.when));
  }
  return rows.sort((a, b) => b.when.localeCompare(a.when));
}

export type AlertEntry<N> =
  | { type: "item"; key: string; item: LifeItem; reason: ReasonCode; rule?: string }
  | { type: "note"; key: string; note: N };

/** Una sola lista para la campana: el contador es exactamente su longitud. */
export function unifiedAlerts<N extends { id: string; title: string; notification_type?: string; read_at: string | null }>(
  items: LifeItem[],
  notes: N[],
  rules: AlertRule[],
  now: Date,
  snoozed: Snoozed,
): AlertEntry<N>[] {
  const out: AlertEntry<N>[] = [];
  const seen = new Set<string>();
  for (const item of items) {
    if (seen.has(item.id)) continue;
    seen.add(item.id);
    if (!isOpenStatus(item.status) || item.deactivated || snoozed(item) || isHistorical(item, now)) continue;
    const rule = rules.find((r) => ruleMatches(r, item));
    let reason: ReasonCode | null = null;
    if (rule) reason = "rule";
    else if (item.area === "promos" || isRoutine(item)) reason = null;
    else if (item.area === "security") reason = "security";
    else if (item.priority === "high" || item.priority === "critical") reason = item.priority === "critical" ? "critical" : "high";
    else if (item.priceIncrease) reason = "price";
    if (reason) out.push({ type: "item", key: "item:" + item.id, item, reason, rule: rule?.value });
  }
  for (const note of realNotes(notes)) {
    if (!note.read_at && !seen.has("note:" + note.id)) {
      seen.add("note:" + note.id);
      out.push({ type: "note", key: "note:" + note.id, note });
    }
  }
  return out;
}

export type DownloadIssue = { kind: "running" | "failed" | "partial" | "pending"; errors?: number } | null;

/** Resume el estado existente de la importación; no hace consultas nuevas. */
export function downloadIssueFrom(status: {
  phase?: string;
  job_status?: string | null;
  active?: unknown;
  needs_initial_import?: boolean;
  progress?: { errors?: number; expected?: number; downloaded?: number } | null;
} | null | undefined): DownloadIssue {
  if (!status) return null;
  const errors = Number(status.progress?.errors ?? 0) || 0;
  const js = String(status.job_status ?? "");
  if (status.active) return { kind: "running", errors };
  if (status.phase === "failed" || js === "failed") return { kind: "failed", errors };
  if (["partial", "paused", "cancelled", "interrupted"].includes(js) || status.phase === "partial" || status.phase === "paused") return { kind: "partial", errors };
  if (errors > 0) return { kind: "partial", errors };
  if (status.needs_initial_import) return { kind: "pending" };
  return null;
}
