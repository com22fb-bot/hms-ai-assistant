// Agenda y Pendientes en vivo de /admin (lógica pura, probada en agendaVivo.test.ts).
// Sin datos personales ni secretos: solo título, detalle, paquete, prioridad, fechas y evidencia.
import { estadoOf, type EstadoEvent, type HistorialItem, type PedidoEstado } from "./bitacoraEstado.ts";

export const CDMX_TZ = "America/Mexico_City";
export const SIN_PAQUETE = "Sin paquete";
export const DEFAULT_PRIORITY = 3;
const STALE_MS = 24 * 60 * 60 * 1000;

export type EvidenceType = "pr" | "commit" | "deploy" | "doc" | "otro";

/** Fila de public.admin_events tal como llega de Supabase (columnas nuevas opcionales). */
export type AgendaRow = EstadoEvent & {
  id: string;
  occurred_at: string;
  updated_at?: string | null;
  created_at?: string | null;
  title: string;
  detail?: string | null;
  severity?: string | null;
  source?: string | null;
  package?: string | null;
  priority?: number | null;
  sort_order?: number | null;
  started_at?: string | null;
  completed_at?: string | null;
  evidence_url?: string | null;
  evidence_type?: string | null;
  metadata?: Record<string, unknown> | null;
};

export type Evidence = { url: string; type: EvidenceType; label: string };

export type AgendaItem = {
  id: string;
  title: string;
  detail: string;
  estado: PedidoEstado;
  package: string;
  priority: number;
  sortOrder: number;
  severity: string;
  occurredAt: string;
  startedAt: string | null;
  completedAt: string | null;
  lastActivity: string;
  evidence: Evidence[];
  historial: HistorialItem[];
};

export type Semaforo = "activo" | "detenido" | "urgente";

const ALLOWED_HOSTS = new Set([
  "github.com",
  "donexto.com",
  "www.donexto.com",
  "app.donexto.com",
  "app.notion.com",
  "notion.so",
  "www.notion.so",
]);

/** Solo https a dominios permitidos, sin usuario/contraseña embebidos. Si no, null (no se muestra). */
export function safeEvidenceUrl(raw: unknown): string | null {
  if (typeof raw !== "string") return null;
  const value = raw.trim();
  if (!value || value.length > 500 || /[\u0000-\u001f\s]/.test(value)) return null;
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return null;
  }
  if (url.protocol !== "https:" || url.username || url.password || url.port) return null;
  if (!ALLOWED_HOSTS.has(url.hostname.toLowerCase())) return null;
  return url.toString();
}

function evidenceType(url: string, declared: unknown): EvidenceType {
  if (declared === "pr" || declared === "commit" || declared === "deploy" || declared === "doc" || declared === "otro") return declared;
  if (/github\.com\/.+\/pull\/\d+/.test(url)) return "pr";
  if (/github\.com\/.+\/commit\/[0-9a-f]{7,40}/i.test(url)) return "commit";
  if (/notion\.(so|com)/.test(url)) return "doc";
  return "otro";
}

export function evidenceLabel(url: string, type: EvidenceType): string {
  const pr = url.match(/\/pull\/(\d+)/);
  if (type === "pr" && pr) return "PR #" + pr[1];
  const commit = url.match(/\/commit\/([0-9a-f]{7,40})/i);
  if (type === "commit" && commit) return "Commit " + commit[1].slice(0, 7);
  if (type === "deploy") return "Despliegue";
  if (type === "doc") return "Documento";
  return "Evidencia";
}

function collectEvidence(row: AgendaRow): Evidence[] {
  const candidates: Array<{ url: unknown; type?: unknown }> = [{ url: row.evidence_url, type: row.evidence_type }];
  const extra = row.metadata?.evidencias;
  if (Array.isArray(extra)) {
    for (const e of extra) {
      if (e && typeof e === "object") candidates.push({ url: (e as { url?: unknown }).url, type: (e as { type?: unknown }).type });
      else candidates.push({ url: e });
    }
  }
  const metaRun = row.meta?.run_url;
  if (metaRun) candidates.push({ url: metaRun });
  const seen = new Set<string>();
  const out: Evidence[] = [];
  for (const c of candidates) {
    const url = safeEvidenceUrl(c.url);
    if (!url || seen.has(url)) continue;
    seen.add(url);
    const type = evidenceType(url, c.type);
    out.push({ url, type, label: evidenceLabel(url, type) });
  }
  return out;
}

const clampPriority = (p: unknown) => {
  const n = typeof p === "number" && Number.isFinite(p) ? Math.round(p) : DEFAULT_PRIORITY;
  return Math.min(5, Math.max(1, n));
};

/** Entra a la agenda: pedidos, entradas con seguimiento explícito o con paquete asignado. */
export function isAgendaRow(row: AgendaRow): boolean {
  const kind = row.meta?.kind;
  return kind === "pedido" || typeof row.meta?.estado === "string" || Boolean(row.package && row.package.trim());
}

function firstHist(hist: HistorialItem[], estados: PedidoEstado[]): string | null {
  const hit = hist.find((h) => estados.includes(h.estado));
  return hit?.at ?? null;
}

export function toAgendaItem(row: AgendaRow): AgendaItem {
  const estado = estadoOf(row);
  const historial = Array.isArray(row.meta?.historial) ? (row.meta!.historial as HistorialItem[]) : [];
  const metaPkg = typeof row.meta?.paquete === "string" ? (row.meta.paquete as string) : "";
  const pkg = (row.package ?? metaPkg ?? "").trim() || SIN_PAQUETE;
  const startedAt = row.started_at ?? (estado === "pendiente" ? null : firstHist(historial, ["en_curso", "hecho"]));
  const completedAt = estado === "hecho" ? row.completed_at ?? row.ended_at ?? firstHist(historial, ["hecho"]) : null;
  const lastHist = historial.length ? historial[historial.length - 1].at : null;
  const lastActivity = [row.updated_at, lastHist, completedAt, startedAt, row.occurred_at]
    .filter((v): v is string => typeof v === "string" && !Number.isNaN(Date.parse(v)))
    .sort((a, b) => Date.parse(b) - Date.parse(a))[0] ?? row.occurred_at;
  return {
    id: row.id,
    title: row.title,
    detail: row.detail ?? "",
    estado,
    package: pkg,
    priority: clampPriority(row.priority),
    sortOrder: typeof row.sort_order === "number" && Number.isFinite(row.sort_order) ? row.sort_order : Number.MAX_SAFE_INTEGER,
    severity: row.severity ?? "info",
    occurredAt: row.occurred_at,
    startedAt,
    completedAt,
    lastActivity,
    evidence: collectEvidence(row),
    historial,
  };
}

export const ESTADO_RANK: Record<PedidoEstado, number> = { en_curso: 0, pendiente: 1, hecho: 2 };

/** En curso antes que pendientes (y terminados al final); luego prioridad (1 = más alta), sort_order y antigüedad. */
export function compareItems(a: AgendaItem, b: AgendaItem): number {
  return (
    ESTADO_RANK[a.estado] - ESTADO_RANK[b.estado] ||
    a.priority - b.priority ||
    a.sortOrder - b.sortOrder ||
    Date.parse(a.occurredAt) - Date.parse(b.occurredAt) ||
    a.id.localeCompare(b.id)
  );
}

export function sortItems(items: AgendaItem[]): AgendaItem[] {
  return [...items].sort(compareItems);
}

export type PackageGroup = { package: string; items: AgendaItem[] };

/** Agrupa por paquete; los grupos van por su mejor prioridad y nombre, "Sin paquete" al final. */
export function groupByPackage(items: AgendaItem[]): PackageGroup[] {
  const map = new Map<string, AgendaItem[]>();
  for (const it of sortItems(items)) {
    const list = map.get(it.package) ?? [];
    list.push(it);
    map.set(it.package, list);
  }
  return [...map.entries()]
    .map(([pkg, list]) => ({ package: pkg, items: list }))
    .sort((a, b) => {
      if (a.package === SIN_PAQUETE) return 1;
      if (b.package === SIN_PAQUETE) return -1;
      return a.items[0].priority - b.items[0].priority || a.package.localeCompare(b.package, "es", { numeric: true });
    });
}

const fold = (s: string) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

/** Búsqueda sin distinguir mayúsculas ni acentos en título, detalle y paquete. */
export function matchesSearch(item: AgendaItem, query: string): boolean {
  const q = fold(query.trim());
  if (!q) return true;
  const hay = fold(item.title + " " + item.detail + " " + item.package);
  return q.split(/\s+/).every((word) => hay.includes(word));
}

export type AgendaFilters = { query: string; package: string; estado: PedidoEstado | "" };

export function applyFilters(items: AgendaItem[], f: AgendaFilters): AgendaItem[] {
  return items.filter(
    (it) => (!f.package || it.package === f.package) && (!f.estado || it.estado === f.estado) && matchesSearch(it, f.query),
  );
}

const rowStamp = (r: AgendaRow) => Date.parse(r.updated_at ?? r.created_at ?? r.occurred_at) || 0;

/** Une filas por id (sin duplicados); ante dos versiones gana la más reciente (updated_at). */
export function mergeRows(current: AgendaRow[], incoming: AgendaRow[], removedIds: string[] = []): AgendaRow[] {
  const map = new Map<string, AgendaRow>();
  for (const r of current) map.set(r.id, r);
  for (const r of incoming) {
    if (!r || !r.id) continue;
    const prev = map.get(r.id);
    if (!prev || rowStamp(r) >= rowStamp(prev)) map.set(r.id, r);
  }
  for (const id of removedIds) map.delete(id);
  return [...map.values()];
}

const DATE_PARTS = new Intl.DateTimeFormat("es-MX", {
  timeZone: CDMX_TZ,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hourCycle: "h23",
});

function cdmxParts(d: Date): Record<string, string> {
  const out: Record<string, string> = {};
  for (const p of DATE_PARTS.formatToParts(d)) out[p.type] = p.value;
  return out;
}

/** "16/12/2026 19:45 CDMX" (24 h, America/Mexico_City). */
export function formatCdmx(iso: string | null | undefined, withSeconds = false): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  const p = cdmxParts(d);
  return p.day + "/" + p.month + "/" + p.year + " " + p.hour + ":" + p.minute + (withSeconds ? ":" + p.second : "") + " CDMX";
}

/** "19:45:07" en hora CDMX. */
export function clockCdmx(d: Date): string {
  const p = cdmxParts(d);
  return p.hour + ":" + p.minute + ":" + p.second;
}

export function cdmxDayKey(d: Date): string {
  const p = cdmxParts(d);
  return p.year + "-" + p.month + "-" + p.day;
}

export function isTodayCdmx(iso: string | null | undefined, now: Date): boolean {
  if (!iso) return false;
  const d = new Date(iso);
  return !Number.isNaN(d.getTime()) && cdmxDayKey(d) === cdmxDayKey(now);
}

export function semaforo(item: AgendaItem, now: Date): Semaforo {
  if (item.severity === "grave" || item.severity === "critico" || item.priority === 1) return "urgente";
  if (now.getTime() - Date.parse(item.lastActivity) > STALE_MS) return "detenido";
  return "activo";
}

export type AgendaView = {
  enCurso: AgendaItem[];
  pendientes: PackageGroup[];
  pendientesCount: number;
  hoy: AgendaItem[];
  terminados: AgendaItem[];
  packages: string[];
  total: number;
};

/** Arma todas las secciones de la vista a partir de las filas crudas y los filtros. */
export function buildView(rows: AgendaRow[], filters: AgendaFilters, now: Date, historyLimit = 60): AgendaView {
  const all = rows.filter(isAgendaRow).map(toAgendaItem);
  const packages = [...new Set(all.map((i) => i.package))].sort((a, b) =>
    a === SIN_PAQUETE ? 1 : b === SIN_PAQUETE ? -1 : a.localeCompare(b, "es", { numeric: true }),
  );
  const items = applyFilters(all, filters);
  const enCurso = sortItems(items.filter((i) => i.estado === "en_curso"));
  const pend = items.filter((i) => i.estado === "pendiente");
  const terminados = items
    .filter((i) => i.estado === "hecho")
    .sort((a, b) => Date.parse(b.completedAt ?? b.lastActivity) - Date.parse(a.completedAt ?? a.lastActivity))
    .slice(0, historyLimit);
  const hoy = items
    .filter((i) => i.estado === "en_curso" || isTodayCdmx(i.lastActivity, now))
    .sort((a, b) => Date.parse(b.lastActivity) - Date.parse(a.lastActivity));
  return { enCurso, pendientes: groupByPackage(pend), pendientesCount: pend.length, hoy, terminados, packages, total: all.length };
}
