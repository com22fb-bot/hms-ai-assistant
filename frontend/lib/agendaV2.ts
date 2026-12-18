// Agenda de salida a producción v2 (/admin › Agenda en vivo). Lógica pura, probada en agendaV2.test.ts.
// Misma jerarquía que la agenda en imágenes (agenda_diaria_grafica.py): KPIs, cargos, "Lo que te toca a ti"
// y tarjetas por bloque dinámico con casillas clicables. Los datos vienen de public.admin_events
// (metadata.kind = agenda_item | cargo).
import { estadoOf, type HistorialItem, type PedidoEstado } from "./bitacoraEstado.ts";
import { DONUT_COLORS, SEVERITY_COLOR } from "./paymentsAgenda.ts";
import { cdmxDayKey, safeEvidenceUrl, type AgendaRow } from "./agendaVivo.ts";

/** Paleta: SOLO colores ya existentes del panel (agenda de pagos). No se agregan colores nuevos. */
export const TONE = {
  pendiente: SEVERITY_COLOR.rojo,
  en_curso: DONUT_COLORS[2],
  hecho: SEVERITY_COLOR.verde,
  esperando: SEVERITY_COLOR.naranja,
  kpiPendientes: SEVERITY_COLOR.naranja,
  mint: DONUT_COLORS[0],
  morado: DONUT_COLORS[3],
  neutro: SEVERITY_COLOR.luego,
} as const;

export const ESTADO_PILL: Record<PedidoEstado, string> = { pendiente: "pendiente", en_curso: "en curso", hecho: "hecho" };
export const SECTION_ORDER = [
  "Bloque 1 — Seguridad y operación crítica",
  "Bloque 2 — Correo (Yahoo) y bajada",
  "Bloque 3 — Motor de clasificación (motor legacy; BRAIN_V1 apagado)",
  "Bloque 4 — Tablero (Hoy) y producto",
  "Bloque 5 — Lanzamiento en tiendas",
  "Bloque 6 — Mercadotecnia",
  "Bloque 7 — Administración y mantenimiento al arrancar producción",
  "Bloque 8 — Pospuesto (hasta presupuesto / expansión)",
] as const;
export const HECHOS_SECTION = "Ya cerrados (referencia)";
export const OTRAS_SECTION = "Otros pendientes";

export type Responsable = "Héctor" | "Asistente" | "Héctor + Asistente" | "";
export type Note = { at: string; text: string };

export type AgendaCard = {
  id: string;
  externalId: string | null;
  number: number | null;
  sortOrder: number | null;
  title: string;
  summary: string;
  estado: PedidoEstado;
  responsable: Responsable;
  section: string;
  priority: number;
  createdAt: string;
  startedAt: string | null;
  updatedAt: string;
  completedAt: string | null;
  targetDate: string | null;
  evidence: { url: string; label: string }[];
  historial: HistorialItem[];
  notas: Note[];
  isBitacora: boolean;
};

export type CargoStatus = "Pagado" | "Vencido" | "Vence hoy" | "Próximo";
export type Cargo = {
  id: string;
  concept: string;
  amount: number | null;
  currency: string;
  dueDate: string | null;
  nextCharge: string | null;
  status: CargoStatus;
  paidAt: string | null;
  detail: string;
};

type Meta = Record<string, unknown>;
const md = (row: AgendaRow): Meta => (row.metadata && typeof row.metadata === "object" ? (row.metadata as Meta) : {});
const str = (v: unknown) => (typeof v === "string" ? v : "");

export type RowKind = "agenda_item" | "cargo" | "pedido" | "otro";
export function rowKind(row: AgendaRow): RowKind {
  const k = md(row).kind;
  if (k === "agenda_item" || k === "cargo") return k;
  if (row.meta?.kind === "pedido") return "pedido";
  return "otro";
}

export function normResponsable(v: unknown): Responsable {
  const s = str(v).toLowerCase();
  const h = s.includes("héctor") || s.includes("hector");
  const a = s.includes("asistente");
  if (h && a) return "Héctor + Asistente";
  if (h) return "Héctor";
  if (a) return "Asistente";
  return "";
}

function evidenceOf(row: AgendaRow): { url: string; label: string }[] {
  const urls: unknown[] = [row.evidence_url];
  const extra = md(row).evidencias;
  if (Array.isArray(extra)) urls.push(...extra.map((e) => (e && typeof e === "object" ? (e as { url?: unknown }).url : e)));
  const out: { url: string; label: string }[] = [];
  for (const u of urls) {
    const safe = safeEvidenceUrl(u);
    if (!safe || out.some((e) => e.url === safe)) continue;
    const pr = safe.match(/\/pull\/(\d+)/);
    const commit = safe.match(/\/commit\/([0-9a-f]{7,40})/i);
    out.push({ url: safe, label: pr ? "PR #" + pr[1] : commit ? "Commit " + commit[1].slice(0, 7) : /notion\./.test(safe) ? "Notion" : "Evidencia" });
  }
  return out;
}

export function toCard(row: AgendaRow): AgendaCard {
  const m = md(row);
  const estado = estadoOf(row);
  const historial = Array.isArray(row.meta?.historial) ? (row.meta!.historial as HistorialItem[]) : [];
  const notas = Array.isArray(m.notas) ? (m.notas as Note[]).filter((n) => n && typeof n.text === "string") : [];
  const isBitacora = rowKind(row) !== "agenda_item";
  const num = typeof m.item_number === "number" && Number.isFinite(m.item_number) ? (m.item_number as number) : null;
  const sortOrder = typeof row.sort_order === "number" && Number.isFinite(row.sort_order) ? row.sort_order : null;
  return {
    id: row.id,
    externalId: (row as { external_id?: string | null }).external_id ?? null,
    number: num,
    sortOrder,
    title: row.title,
    summary: row.detail ?? "",
    estado,
    responsable: normResponsable(m.responsable),
    section: str(m.section) || (isBitacora ? "Bitácora técnica" : OTRAS_SECTION),
    priority: typeof row.priority === "number" ? row.priority : 3,
    createdAt: row.created_at ?? row.occurred_at,
    startedAt: row.started_at ?? null,
    updatedAt: row.updated_at ?? row.occurred_at,
    completedAt: estado === "hecho" ? row.completed_at ?? row.ended_at ?? null : null,
    targetDate: str(m.target_date) || null,
    evidence: evidenceOf(row),
    historial,
    notas,
    isBitacora,
  };
}

/** Fecha "YYYY-MM-DD" de hoy en CDMX. */
export const todayCdmx = (now: Date) => cdmxDayKey(now);

export function cargoStatus(m: Meta, now: Date): CargoStatus {
  if (m.paid_at || m.charge_status === "Pagado") return "Pagado";
  const due = str(m.next_charge) || str(m.due_date);
  if (!due) return "Próximo";
  const today = todayCdmx(now);
  if (due.slice(0, 10) < today) return "Vencido";
  if (due.slice(0, 10) === today) return "Vence hoy";
  return "Próximo";
}

export function toCargo(row: AgendaRow, now: Date): Cargo {
  const m = md(row);
  const amount = typeof m.amount === "number" ? m.amount : Number.parseFloat(str(m.amount)) || null;
  return {
    id: row.id,
    concept: str(m.concept) || row.title,
    amount,
    currency: str(m.currency),
    dueDate: str(m.due_date) || null,
    nextCharge: str(m.next_charge) || null,
    status: cargoStatus(m, now),
    paidAt: str(m.paid_at) || null,
    detail: row.detail ?? "",
  };
}

const MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
/** "2026-12-15" → "15-dic-2026". */
export function fmtDay(iso: string | null | undefined): string {
  const m = (iso ?? "").match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!m) return "—";
  return Number(m[3]) + "-" + MESES[Number(m[2]) - 1] + "-" + m[1];
}

export function cargoLine(c: Cargo): string {
  const amount = c.amount != null ? c.amount.toFixed(2) + (c.currency ? " " + c.currency : "") : "";
  const when =
    c.status === "Pagado"
      ? c.nextCharge ? "próximo cobro " + fmtDay(c.nextCharge) : "pagado"
      : c.status === "Vencido" ? "venció " + fmtDay(c.dueDate ?? c.nextCharge) + " · sin confirmar"
      : c.status === "Vence hoy" ? "vence hoy"
      : "vence " + fmtDay(c.dueDate ?? c.nextCharge);
  return [amount, when].filter(Boolean).join(" · ");
}

export type Filters = { query: string; estado: PedidoEstado | ""; responsable: "" | "Héctor" | "Asistente"; section: string };
export const EMPTY_FILTERS: Filters = { query: "", estado: "", responsable: "", section: "" };

const fold = (s: string) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
export function matchesCard(c: AgendaCard, f: Filters): boolean {
  if (f.estado && c.estado !== f.estado) return false;
  if (f.responsable && !c.responsable.includes(f.responsable)) return false;
  if (f.section && sectionOf(c) !== f.section) return false;
  const q = fold(f.query.trim());
  if (!q) return true;
  const hay = fold([c.title, c.summary, c.section, c.number ?? "", ...c.evidence.flatMap((e) => [e.label, e.url])].join(" "));
  return q.split(/\s+/).every((w) => hay.includes(w));
}

/** Los hechos van todos a "Ya cerrados (referencia)"; los abiertos se quedan en su bloque. */
export const sectionOf = (c: AgendaCard) => (c.estado === "hecho" ? HECHOS_SECTION : c.section);

const ESTADO_RANK: Record<PedidoEstado, number> = { en_curso: 0, pendiente: 1, hecho: 2 };
export function compareCards(a: AgendaCard, b: AgendaCard): number {
  if (a.estado === "hecho" && b.estado === "hecho") {
    return Date.parse(b.completedAt ?? b.updatedAt) - Date.parse(a.completedAt ?? a.updatedAt) || a.id.localeCompare(b.id);
  }
  return (
    (a.number ?? a.sortOrder ?? 1e9) - (b.number ?? b.sortOrder ?? 1e9) ||
    ESTADO_RANK[a.estado] - ESTADO_RANK[b.estado] ||
    a.priority - b.priority ||
    Date.parse(a.createdAt) - Date.parse(b.createdAt) ||
    a.id.localeCompare(b.id)
  );
}

/**
 * Bloques dinámicos presentes en public.admin_events (sin encabezados vacíos heredados),
 * ordenados por sort_order / número de pendiente (Bloque 1..8), más "Ya cerrados (referencia)" al final.
 */
export function sectionNames(cards: AgendaCard[]): string[] {
  const minRank = new Map<string, number>();
  for (const c of cards) {
    if (c.estado === "hecho") continue;
    const rank = c.sortOrder ?? c.number ?? Number.POSITIVE_INFINITY;
    const prev = minRank.get(c.section);
    if (prev === undefined || rank < prev) minRank.set(c.section, rank);
  }
  const active = [...minRank.keys()].sort((a, b) => {
    const diff = (minRank.get(a) ?? Number.POSITIVE_INFINITY) - (minRank.get(b) ?? Number.POSITIVE_INFINITY);
    return diff !== 0 ? diff : a.localeCompare(b, "es", { numeric: true });
  });
  if (cards.some((c) => c.estado === "hecho")) active.push(HECHOS_SECTION);
  return active;
}

const SECTION_FALLBACK_TONES = [TONE.pendiente, TONE.esperando, TONE.en_curso, TONE.mint, TONE.morado, TONE.neutro] as const;

/** Color de acento del bloque (solo tokens existentes de SEVERITY_COLOR / DONUT_COLORS). */
export function sectionTone(sectionName: string, index = 0): string {
  if (sectionName === HECHOS_SECTION) return TONE.hecho;
  const s = fold(sectionName);
  if (/^bloque\s*1\b|seguridad|bloquea/.test(s)) return TONE.pendiente;
  if (/^bloque\s*2\b|correo|bajada/.test(s)) return TONE.esperando;
  if (/^bloque\s*3\b|motor|clasificacion/.test(s)) return TONE.en_curso;
  if (/^bloque\s*4\b|tablero|producto/.test(s)) return TONE.mint;
  if (/^bloque\s*5\b|tienda/.test(s)) return TONE.esperando;
  if (/^bloque\s*6\b|mercadotecnia/.test(s)) return TONE.morado;
  if (/^bloque\s*7\b|administracion|mantenimiento/.test(s)) return TONE.en_curso;
  if (/^bloque\s*8\b|pospuesto/.test(s)) return TONE.neutro;
  return SECTION_FALLBACK_TONES[Math.abs(index) % SECTION_FALLBACK_TONES.length];
}

export type Section = { name: string; items: AgendaCard[]; open: number };
export type AgendaV2 = {
  kpis: { pendiente: number; en_curso: number; hecho: number };
  cargos: Cargo[];
  mine: AgendaCard[];
  sections: Section[];
  bitacora: AgendaCard[];
  totalItems: number;
  visibleItems: number;
};

export function buildAgendaV2(rows: AgendaRow[], f: Filters, now: Date, opts: { bitacora?: boolean } = {}): AgendaV2 {
  const items = rows.filter((r) => rowKind(r) === "agenda_item").map(toCard);
  const kpis = { pendiente: 0, en_curso: 0, hecho: 0 };
  for (const c of items) kpis[c.estado] += 1;
  const rank: Record<CargoStatus, number> = { Vencido: 0, "Vence hoy": 1, Próximo: 2, Pagado: 3 };
  const cargos = rows
    .filter((r) => rowKind(r) === "cargo")
    .map((r) => toCargo(r, now))
    .sort((a, b) => rank[a.status] - rank[b.status] || a.concept.localeCompare(b.concept, "es"));
  const mine = items.filter((c) => c.estado !== "hecho" && c.responsable.includes("Héctor")).sort(compareCards);
  const visible = items.filter((c) => matchesCard(c, f));
  const sections = sectionNames(items).map((name) => {
    const list = visible.filter((c) => sectionOf(c) === name).sort(compareCards);
    return { name, items: list, open: list.filter((c) => c.estado !== "hecho").length };
  });
  const bitacora = opts.bitacora
    ? rows.filter((r) => rowKind(r) === "pedido").map(toCard).filter((c) => matchesCard({ ...c, section: c.section }, { ...f, section: "" }))
        .sort((a, b) => Date.parse(b.updatedAt) - Date.parse(a.updatedAt)).slice(0, 80)
    : [];
  return { kpis, cargos, mine, sections, bitacora, totalItems: items.length, visibleItems: visible.length };
}

// ---------------------------------------------------------------- escrituras (las aplica el panel con la sesión del admin; RLS)

/** Rechaza texto con correos, tokens o secretos. Devuelve el motivo o null si está bien. */
export function sensitiveReason(text: string): string | null {
  const t = text ?? "";
  if (/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/i.test(t)) return "No escribas correos electrónicos aquí.";
  if (/\b(sk|pk|rk)[-_][A-Za-z0-9_-]{12,}|\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}|\bxox[abpr]-[A-Za-z0-9-]{10,}|\bAKIA[0-9A-Z]{16}\b|\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}/.test(t))
    return "Parece un token o llave secreta; no se guarda.";
  if (/(contrase(ñ|n)a|password|passwd|secret|token|api[_ -]?key)\s*[:=]\s*\S+/i.test(t)) return "No escribas contraseñas ni llaves.";
  if (/\b[A-Za-z0-9+/_-]{40,}\b/.test(t)) return "Hay una cadena larga que parece un secreto; quítala.";
  return null;
}

export type NewItemInput = {
  title: string;
  summary: string;
  section: string;
  responsable: Responsable;
  priority: number;
  estado: PedidoEstado;
  targetDate: string;
  evidenceUrl: string;
};

export function newItemPayload(input: NewItemInput, nowIso: string, nonce: string): { error: string } | { row: Record<string, unknown> } {
  const title = input.title.trim();
  const summary = input.summary.trim();
  if (title.length < 3 || title.length > 200) return { error: "El título debe tener entre 3 y 200 caracteres." };
  if (summary.length > 2000) return { error: "El resumen es demasiado largo (máx. 2000)." };
  const bad = sensitiveReason(title + "\n" + summary);
  if (bad) return { error: bad };
  let evidence: string | null = null;
  if (input.evidenceUrl.trim()) {
    evidence = safeEvidenceUrl(input.evidenceUrl);
    if (!evidence) return { error: "La evidencia debe ser https de github.com, donexto.com o Notion." };
  }
  if (input.targetDate && !/^\d{4}-\d{2}-\d{2}$/.test(input.targetDate)) return { error: "Fecha objetivo inválida." };
  const priority = Math.min(5, Math.max(1, Math.round(input.priority || 3)));
  const estado = input.estado;
  const done = estado === "hecho";
  return {
    row: {
      title,
      detail: summary,
      source: "manual",
      severity: "info",
      status: done ? "resuelto" : "abierto",
      ended_at: done ? nowIso : null,
      created_by: "admin-agenda",
      external_id: "agenda-item-admin-" + nonce,
      priority,
      evidence_url: evidence,
      evidence_type: evidence ? (/\/pull\//.test(evidence) ? "pr" : /\/commit\//.test(evidence) ? "commit" : "otro") : null,
      meta: { kind: "agenda", estado, historial: [{ estado, at: nowIso }] },
      metadata: {
        kind: "agenda_item",
        section: input.section || OTRAS_SECTION,
        responsable: input.responsable || "Asistente",
        target_date: input.targetDate || null,
        created_in: "admin",
        ui_updated_at: nowIso,
      },
    },
  };
}

type Row = AgendaRow & { metadata?: Meta | null };

/** Alterna entre hecho y pendiente al hacer clic en la casilla de una tarjeta. */
export function nextToggleEstado(estado: PedidoEstado): PedidoEstado {
  return estado === "hecho" ? "pendiente" : "hecho";
}

export function statusPatch(row: Row, estado: PedidoEstado, nowIso: string) {
  const hist = Array.isArray(row.meta?.historial) ? [...(row.meta!.historial as HistorialItem[])] : [];
  if (!hist.length || hist[hist.length - 1]?.estado !== estado) hist.push({ estado, at: nowIso });
  const done = estado === "hecho";
  return {
    status: done ? "resuelto" : "abierto",
    ended_at: done ? row.ended_at ?? nowIso : null,
    completed_at: done ? row.completed_at ?? nowIso : null,
    meta: { ...(row.meta ?? {}), estado, historial: hist },
    metadata: { ...md(row), ui_updated_at: nowIso },
  };
}

/** Aplica el cambio de estado optimista sobre la lista en memoria y devuelve el parche y la fila previa para revertir si falla la red. */
export function applyOptimisticStatus(rows: AgendaRow[], id: string, estado: PedidoEstado, nowIso: string) {
  const prevRow = rows.find((r) => r.id === id);
  if (!prevRow) return null;
  const patch = statusPatch(prevRow, estado, nowIso);
  const optimisticRow: AgendaRow = { ...prevRow, ...patch, updated_at: nowIso } as AgendaRow;
  return {
    nextRows: rows.map((r) => (r.id === id ? optimisticRow : r)),
    patch,
    prevRow,
  };
}

export function notePatch(row: Row, text: string, nowIso: string): { error: string } | { patch: { metadata: Meta } } {
  const t = text.trim();
  if (!t) return { error: "Escribe la nota." };
  if (t.length > 500) return { error: "La nota es demasiado larga (máx. 500)." };
  const bad = sensitiveReason(t);
  if (bad) return { error: bad };
  const m = md(row);
  const notas = Array.isArray(m.notas) ? [...(m.notas as Note[])] : [];
  notas.push({ at: nowIso, text: t });
  return { patch: { metadata: { ...m, notas: notas.slice(-50), ui_updated_at: nowIso } } };
}

export function paidPatch(row: Row, nowIso: string, userId: string | null) {
  const m = md(row);
  return {
    status: "resuelto",
    ended_at: row.ended_at ?? nowIso,
    meta: { ...(row.meta ?? {}), estado: "hecho" as PedidoEstado },
    metadata: { ...m, charge_status: "Pagado", paid_at: nowIso, paid_by: userId ?? "admin", ui_updated_at: nowIso },
  };
}

/** "16-dic-2026 · 8:30 p. m. (hora CDMX)", como el subtítulo de la agenda en imágenes. */
export function liveDateCdmx(now: Date): string {
  const parts: Record<string, string> = {};
  for (const p of new Intl.DateTimeFormat("en-US", { timeZone: "America/Mexico_City", year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "2-digit", hourCycle: "h23" }).formatToParts(now)) parts[p.type] = p.value;
  const h = Number(parts.hour) % 24;
  const h12 = h % 12 || 12;
  return Number(parts.day) + "-" + MESES[Number(parts.month) - 1] + "-" + parts.year + " · " + h12 + ":" + parts.minute + " " + (h < 12 ? "a. m." : "p. m.") + " (hora CDMX)";
}
