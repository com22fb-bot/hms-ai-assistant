"use client";

import { Check, ChevronDown, Filter, Loader2, Plus, RefreshCw, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type FormEvent } from "react";

import { type PedidoEstado } from "@/lib/bitacoraEstado";
import { clockCdmx, formatCdmx, mergeRows, type AgendaRow } from "@/lib/agendaVivo";
import {
  EMPTY_FILTERS,
  ESTADO_PILL,
  HECHOS_SECTION,
  SECTION_ORDER,
  TONE,
  applyOptimisticStatus,
  buildAgendaV2,
  cargoLine,
  fmtDay,
  liveDateCdmx,
  newItemPayload,
  nextToggleEstado,
  notePatch,
  paidPatch,
  sectionTone,
  type AgendaCard,
  type Cargo,
  type Filters,
  type NewItemInput,
} from "@/lib/agendaV2";
import { supabase } from "@/lib/supabase";
import "@/app/admin/agendaVivo.css";
import { useModalClose } from "@/hooks/useModalClose";

const POLL_LIVE_MS = 60_000;
const POLL_OFFLINE_MS = 30_000;
type Conn = "conectando" | "en_vivo" | "actualizando" | "reconectando";
const tone = (color: string) => ({ ["--tone" as string]: color }) as CSSProperties;
const ESTADO_TONE: Record<PedidoEstado, string> = { pendiente: TONE.pendiente, en_curso: TONE.en_curso, hecho: TONE.hecho };
const CARGO_TONE: Record<Cargo["status"], string> = { Pagado: TONE.hecho, Vencido: TONE.pendiente, "Vence hoy": TONE.pendiente, Próximo: TONE.esperando };
const ESTADO_ICON: Record<PedidoEstado, string> = { pendiente: "○", en_curso: "◐", hecho: "✓" };

function Card({
  c,
  blockColor,
  saving,
  onOpen,
  onToggle,
}: {
  c: AgendaCard;
  blockColor: string;
  saving: boolean;
  onOpen: (id: string) => void;
  onToggle: (id: string) => void;
}) {
  const borderColor = c.estado === "hecho" ? TONE.hecho : c.estado === "en_curso" ? TONE.en_curso : blockColor;
  const done = c.estado === "hecho";
  return (
    <article
      id={"ag-item-" + c.id}
      className="dx-ag__card"
      style={tone(borderColor)}
      data-estado={c.estado}
      data-saving={saving || undefined}
      data-readonly={c.isBitacora || undefined}
    >
      {!c.isBitacora && (
        <label className="dx-ag__check-wrap" title={done ? "Marcar como pendiente" : "Marcar como hecho"}>
          <input
            type="checkbox"
            className="dx-ag__checkbox"
            checked={done}
            disabled={saving}
            onChange={() => onToggle(c.id)}
            aria-label={(done ? "Marcar como pendiente: " : "Marcar como hecho: ") + c.title}
          />
        </label>
      )}
      <button type="button" className="dx-ag__card-btn" onClick={() => onOpen(c.id)} aria-label={"Abrir detalle: " + c.title}>
        <span className="dx-ag__pill" style={tone(ESTADO_TONE[c.estado])}>{ESTADO_ICON[c.estado]} {ESTADO_PILL[c.estado]}</span>
        <strong className="dx-ag__card-title">{c.number != null ? c.number + ". " : ""}{c.title}</strong>
        {c.responsable && <span className="dx-ag__who" data-hector={c.responsable.includes("Héctor")}>Responsable: {c.responsable}</span>}
        {c.summary && <span className="dx-ag__summary">{c.summary}</span>}
        <span className="dx-ag__foot">
          {c.evidence.map((e) => <span key={e.url} className="dx-ag__badge">{e.label}</span>)}
          <span>{saving ? "Guardando…" : "Actualizado " + formatCdmx(c.updatedAt).slice(0, 16)}</span>
        </span>
      </button>
    </article>
  );
}

function Drawer({ c, busy, error, onClose, onStatus, onNote }: {
  c: AgendaCard; busy: boolean; error: string | null; onClose: () => void;
  onStatus: (estado: PedidoEstado) => void; onNote: (text: string) => Promise<boolean>;
}) {
  const [confirmClose, setConfirmClose] = useState(false);
  const [note, setNote] = useState("");
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    ref.current?.focus();
  }, [onClose]);
  useModalClose(onClose);
  const change = (estado: PedidoEstado) => {
    if (estado === c.estado) return;
    if (estado === "hecho" && !confirmClose) { setConfirmClose(true); return; }
    setConfirmClose(false);
    onStatus(estado);
  };
  return (
    <div className="dx-ag__overlay" role="presentation" data-dx-backdrop="" onClick={onClose}>
      <aside ref={ref} tabIndex={-1} className="dx-ag__drawer" role="dialog" aria-modal="true" aria-label={c.title} onClick={(e) => e.stopPropagation()} style={tone(ESTADO_TONE[c.estado])}>
        <header className="dx-ag__drawer-head dx-modal-sticky-head">
          <span className="dx-ag__pill">{ESTADO_ICON[c.estado]} {ESTADO_PILL[c.estado]}</span>
          <button type="button" className="dx-ag__icon dx-modal-close" data-dx-close="" onClick={onClose} aria-label="Cerrar detalle"><X size={18} /></button>
        </header>
        <h3>{c.number != null ? c.number + ". " : ""}{c.title}</h3>
        <dl className="dx-ag__dl">
          <dt>Responsable</dt><dd>{c.responsable || "—"}</dd>
          <dt>Sección</dt><dd>{c.section}</dd>
          <dt>Prioridad</dt><dd>P{c.priority}</dd>
          {c.targetDate && <><dt>Fecha objetivo</dt><dd>{fmtDay(c.targetDate)}</dd></>}
          <dt>Creado</dt><dd>{formatCdmx(c.createdAt, true)}</dd>
          <dt>Iniciado</dt><dd>{formatCdmx(c.startedAt, true)}</dd>
          <dt>Actualizado</dt><dd>{formatCdmx(c.updatedAt, true)}</dd>
          <dt>Terminado</dt><dd>{formatCdmx(c.completedAt, true)}</dd>
        </dl>
        {c.summary && <p className="dx-ag__detail">{c.summary}</p>}
        {c.evidence.length > 0 && (
          <p className="dx-ag__foot">
            {c.evidence.map((e) => <a key={e.url} className="dx-ag__badge" href={e.url} target="_blank" rel="noopener noreferrer">{e.label} ↗</a>)}
          </p>
        )}
        {!c.isBitacora && (
          <div className="dx-ag__actions" role="group" aria-label="Cambiar estado">
            {(["pendiente", "en_curso", "hecho"] as PedidoEstado[]).map((e) => (
              <button key={e} type="button" className="dx-ag__btn" aria-pressed={c.estado === e} disabled={busy} style={tone(ESTADO_TONE[e])} onClick={() => change(e)}>
                {ESTADO_ICON[e]} {ESTADO_PILL[e]}
              </button>
            ))}
          </div>
        )}
        {confirmClose && (
          <div className="dx-ag__confirm" role="alert">
            <span>¿Marcar como hecho? Quedará en «{HECHOS_SECTION}» con la hora exacta.</span>
            <button type="button" className="dx-ag__btn" style={tone(TONE.hecho)} onClick={() => change("hecho")} disabled={busy}>Sí, marcar hecho</button>
            <button type="button" className="dx-ag__btn dx-ag__btn--ghost" onClick={() => setConfirmClose(false)}>Cancelar</button>
          </div>
        )}
        {!c.isBitacora && (
          <form className="dx-ag__note" onSubmit={async (e) => { e.preventDefault(); if (await onNote(note)) setNote(""); }}>
            <label htmlFor="ag-note">Nota rápida</label>
            <textarea id="ag-note" rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Sin correos, contraseñas ni tokens" />
            <button type="submit" className="dx-ag__btn" disabled={busy || !note.trim()} style={tone(TONE.mint)}>Agregar nota</button>
          </form>
        )}
        {error && <p className="dx-ag__error" role="alert">{error}</p>}
        {(c.notas.length > 0 || c.historial.length > 0) && (
          <>
            <h4>Historial y notas</h4>
            <ol className="dx-ag__timeline">
              {[...c.historial.map((h) => ({ at: h.at, text: "Estado: " + (ESTADO_PILL[h.estado] ?? h.estado) })), ...c.notas.map((n) => ({ at: n.at, text: "Nota: " + n.text }))]
                .sort((a, b) => Date.parse(b.at) - Date.parse(a.at))
                .map((h, i) => <li key={h.at + i}><span>{formatCdmx(h.at, true)}</span> {h.text}</li>)}
            </ol>
          </>
        )}
      </aside>
    </div>
  );
}

function NewItemModal({ sections, busy, error, onClose, onSave }: {
  sections: string[]; busy: boolean; error: string | null; onClose: () => void; onSave: (v: NewItemInput) => void;
}) {
  const options = sections.length > 0 ? sections : [...SECTION_ORDER];
  useModalClose(onClose, { enabled: !busy });
  const [v, setV] = useState<NewItemInput>({
    title: "",
    summary: "",
    section: options[0] ?? SECTION_ORDER[0],
    responsable: "Asistente",
    priority: 2,
    estado: "pendiente",
    targetDate: "",
    evidenceUrl: "",
  });
  const set = <K extends keyof NewItemInput>(k: K, val: NewItemInput[K]) => setV((p) => ({ ...p, [k]: val }));
  const submit = (e: FormEvent) => { e.preventDefault(); onSave(v); };
  return (
    <div className="dx-ag__overlay" role="presentation" data-dx-backdrop="" onClick={onClose}>
      <form className="dx-ag__drawer dx-ag__form" role="dialog" aria-modal="true" aria-label="Nuevo pendiente" onClick={(e) => e.stopPropagation()} onSubmit={submit}>
        <header className="dx-ag__drawer-head dx-modal-sticky-head"><h3>Nuevo pendiente</h3><button type="button" className="dx-ag__icon dx-modal-close" data-dx-close="" onClick={onClose} aria-label="Cerrar"><X size={18} /></button></header>
        <label>Título<input required minLength={3} maxLength={200} value={v.title} onChange={(e) => set("title", e.target.value)} /></label>
        <label>Resumen<textarea rows={3} maxLength={2000} value={v.summary} onChange={(e) => set("summary", e.target.value)} placeholder="Sin correos, contraseñas ni tokens" /></label>
        <div className="dx-ag__row">
          <label>Sección<select value={v.section} onChange={(e) => set("section", e.target.value)}>{options.map((s) => <option key={s}>{s}</option>)}</select></label>
          <label>Responsable<select value={v.responsable} onChange={(e) => set("responsable", e.target.value as NewItemInput["responsable"])}><option>Asistente</option><option>Héctor</option><option>Héctor + Asistente</option></select></label>
        </div>
        <div className="dx-ag__row">
          <label>Prioridad<select value={v.priority} onChange={(e) => set("priority", Number(e.target.value))}>{[1, 2, 3, 4, 5].map((p) => <option key={p} value={p}>P{p}</option>)}</select></label>
          <label>Estado inicial<select value={v.estado} onChange={(e) => set("estado", e.target.value as PedidoEstado)}><option value="pendiente">Pendiente</option><option value="en_curso">En curso</option></select></label>
          <label>Fecha objetivo<input type="date" value={v.targetDate} onChange={(e) => set("targetDate", e.target.value)} /></label>
        </div>
        <label>Evidencia (opcional)<input type="url" inputMode="url" placeholder="https://github.com/…" value={v.evidenceUrl} onChange={(e) => set("evidenceUrl", e.target.value)} /></label>
        {error && <p className="dx-ag__error" role="alert">{error}</p>}
        <div className="dx-ag__actions">
          <button type="submit" className="dx-ag__btn" style={tone(TONE.mint)} disabled={busy}>{busy ? <Loader2 className="dx-admin__spin" size={16} /> : <Plus size={16} />} Guardar</button>
          <button type="button" className="dx-ag__btn dx-ag__btn--ghost" onClick={onClose}>Cancelar</button>
        </div>
      </form>
    </div>
  );
}

/** preview: filas fijas sin conexión (solo para revisar el diseño en local; el panel nunca lo usa). */
export function AgendaVivo({ preview }: { preview?: AgendaRow[] } = {}) {
  const [rows, setRows] = useState<AgendaRow[] | null>(preview ?? null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [conn, setConn] = useState<Conn>(preview ? "en_vivo" : "conectando");
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const [now, setNow] = useState(() => new Date());
  const [f, setF] = useState<Filters>(EMPTY_FILTERS);
  const [showBitacora, setShowBitacora] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({ [HECHOS_SECTION]: true });
  const [openId, setOpenId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [savingIds, setSavingIds] = useState<Record<string, boolean>>({});
  const [lastToggle, setLastToggle] = useState<{ id: string; title: string; estado: PedidoEstado } | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [confirmPaid, setConfirmPaid] = useState<string | null>(null);
  const [cargoOpen, setCargoOpen] = useState<string | null>(null);
  const loadingRef = useRef(false);

  const load = useCallback(async () => {
    if (loadingRef.current) return;
    loadingRef.current = true;
    setConn((c) => (c === "en_vivo" ? "actualizando" : c));
    try {
      const { data, error } = await supabase.from("admin_events").select("*").order("occurred_at", { ascending: false }).limit(1000);
      if (error) { setLoadError("No fue posible cargar la agenda."); return; }
      setLoadError(null);
      const fresh = (data ?? []) as AgendaRow[];
      const ids = new Set(fresh.map((d) => d.id));
      setRows((prev) => mergeRows(fresh, (prev ?? []).filter((r) => ids.has(r.id))));
      const t = new Date();
      setUpdatedAt(t);
      setNow(t);
    } finally {
      loadingRef.current = false;
      setConn((c) => (c === "actualizando" ? "en_vivo" : c));
    }
  }, []);

  useEffect(() => {
    if (preview) return;
    const first = window.setTimeout(() => void load(), 0);
    const channel = supabase
      .channel("admin-agenda-vivo")
      .on("postgres_changes", { event: "*", schema: "public", table: "admin_events" }, (payload) => {
        if (payload.eventType === "DELETE") {
          const id = (payload.old as { id?: string })?.id;
          if (id) setRows((prev) => mergeRows(prev ?? [], [], [id]));
        } else {
          setRows((prev) => mergeRows(prev ?? [], [payload.new as AgendaRow]));
        }
        const t = new Date();
        setUpdatedAt(t);
        setNow(t);
      })
      .subscribe((status) => {
        if (status === "SUBSCRIBED") setConn("en_vivo");
        else if (status === "CHANNEL_ERROR" || status === "TIMED_OUT" || status === "CLOSED") setConn("reconectando");
      });
    return () => { window.clearTimeout(first); void supabase.removeChannel(channel); };
  }, [load, preview]);

  useEffect(() => {
    if (preview) return;
    const id = window.setInterval(() => void load(), conn === "reconectando" ? POLL_OFFLINE_MS : POLL_LIVE_MS);
    const clock = window.setInterval(() => setNow(new Date()), 30_000);
    const onVisible = () => document.visibilityState === "visible" && void load();
    document.addEventListener("visibilitychange", onVisible);
    return () => { window.clearInterval(id); window.clearInterval(clock); document.removeEventListener("visibilitychange", onVisible); };
  }, [conn, load, preview]);

  const view = useMemo(() => buildAgendaV2(rows ?? [], f, now, { bitacora: showBitacora }), [rows, f, now, showBitacora]);
  const allCards = useMemo(() => [...view.sections.flatMap((s) => s.items), ...view.mine, ...view.bitacora], [view]);
  const open = openId ? allCards.find((c) => c.id === openId) ?? null : null;
  const rowById = (id: string) => (rows ?? []).find((r) => r.id === id);
  const filtered = Boolean(f.query.trim() || f.estado || f.responsable || f.section);

  const persist = async (id: string, patch: Record<string, unknown>) => {
    if (preview) { setRows((prev) => mergeRows(prev ?? [], [{ ...(prev ?? []).find((r) => r.id === id)!, ...patch, updated_at: new Date().toISOString() } as AgendaRow])); return true; }
    setBusy(true);
    setActionError(null);
    try {
      const { data, error } = await supabase.from("admin_events").update(patch).eq("id", id).select("*").single();
      if (error || !data) { setActionError("No se pudo guardar. Revisa tu sesión de administrador."); return false; }
      setRows((prev) => mergeRows(prev ?? [], [data as AgendaRow]));
      return true;
    } finally {
      setBusy(false);
    }
  };

  const applyStatus = async (id: string, estado: PedidoEstado, showUndo = false) => {
    const res = applyOptimisticStatus(rows ?? [], id, estado, new Date().toISOString());
    if (!res) return false;
    setActionError(null);
    setRows(res.nextRows);
    if (showUndo) setLastToggle({ id, title: res.prevRow.title, estado });
    if (preview) return true;
    setSavingIds((prev) => ({ ...prev, [id]: true }));
    setBusy(true);
    try {
      const { data, error } = await supabase.from("admin_events").update(res.patch).eq("id", id).select("*").single();
      if (error || !data) {
        setRows((prev) => (prev ?? []).map((r) => (r.id === id ? res.prevRow : r)));
        if (showUndo) setLastToggle(null);
        setActionError("No se pudo guardar el estado. Revisa tu conexión o sesión de administrador.");
        return false;
      }
      setRows((prev) => mergeRows(prev ?? [], [data as AgendaRow]));
      return true;
    } catch {
      setRows((prev) => (prev ?? []).map((r) => (r.id === id ? res.prevRow : r)));
      if (showUndo) setLastToggle(null);
      setActionError("Error de red al guardar el estado. Se restauró el valor anterior.");
      return false;
    } finally {
      setSavingIds((prev) => {
        const next = { ...prev };
        delete next[id];
        return next;
      });
      setBusy(false);
    }
  };

  const onStatus = (id: string, estado: PedidoEstado) => {
    void applyStatus(id, estado, false);
  };

  const onToggle = (id: string) => {
    const card = allCards.find((c) => c.id === id);
    const row = rowById(id);
    if (!row) return;
    const currentEstado: PedidoEstado = card?.estado ?? (row.status === "resuelto" ? "hecho" : "pendiente");
    void applyStatus(id, nextToggleEstado(currentEstado), true);
  };

  const onNote = async (id: string, text: string) => {
    const row = rowById(id);
    if (!row) return false;
    const r = notePatch(row, text, new Date().toISOString());
    if ("error" in r) { setActionError(r.error); return false; }
    return persist(id, r.patch);
  };
  const onPaid = async (id: string) => {
    const row = rowById(id);
    if (!row) return;
    const { data: sess } = preview ? { data: { session: null } } : await supabase.auth.getSession();
    if (await persist(id, paidPatch(row, new Date().toISOString(), sess.session?.user?.id ?? null))) setConfirmPaid(null);
  };
  const onCreate = async (input: NewItemInput) => {
    const r = newItemPayload(input, new Date().toISOString(), crypto.randomUUID().slice(0, 8));
    if ("error" in r) { setActionError(r.error); return; }
    if (preview) { setRows((prev) => [...(prev ?? []), { id: "local-" + Date.now(), occurred_at: new Date().toISOString(), ...r.row } as AgendaRow]); setCreating(false); return; }
    setBusy(true);
    setActionError(null);
    try {
      const { data, error } = await supabase.from("admin_events").insert(r.row).select("*").single();
      if (error || !data) { setActionError("No se pudo crear el pendiente."); return; }
      setRows((prev) => mergeRows(prev ?? [], [data as AgendaRow]));
      setCreating(false);
    } finally {
      setBusy(false);
    }
  };

  const openItem = (id: string, sectionName?: string) => {
    if (sectionName) setCollapsed((c) => ({ ...c, [sectionName]: false }));
    window.requestAnimationFrame(() => {
      document.getElementById("ag-item-" + id)?.scrollIntoView({ behavior: "smooth", block: "center" });
      setActionError(null);
      setOpenId(id);
    });
  };
  const toggleEstado = (estado: PedidoEstado) => setF((p) => ({ ...p, estado: p.estado === estado ? "" : estado }));

  if (rows === null && !loadError) {
    return <section className="dx-pay dx-ag"><p className="dx-ag__muted"><Loader2 className="dx-admin__spin" size={16} /> Cargando agenda…</p></section>;
  }

  const connLabel = conn === "en_vivo" ? "Actualizado en vivo" : conn === "actualizando" ? "Actualizando…" : conn === "reconectando" ? "Reconectando…" : "Conectando…";
  const sectionNamesList = view.sections.map((s) => s.name);
  const openSectionNames = sectionNamesList.filter((s) => s !== HECHOS_SECTION);
  const visibleSections = view.sections.filter((s) => s.items.length > 0);

  return (
    <section className="dx-pay dx-ag" aria-label="Agenda de salida a producción">
      <header className="dx-ag__head">
        <div>
          <p className="dx-pay__eyebrow">DONEXTO</p>
          <h2>Agenda de salida a producción</h2>
          <p className="dx-ag__date">{liveDateCdmx(now)}</p>
          <p className="dx-ag__kicker">Resumen del día</p>
        </div>
        <div className="dx-ag__status">
          <span className="dx-ag__live" data-conn={conn} role="status"><i aria-hidden /> {connLabel}</span>
          <span className="dx-ag__muted">{updatedAt ? clockCdmx(updatedAt) + " CDMX" : ""}</span>
          <button type="button" className="dx-ag__icon" onClick={() => void load()} aria-label="Actualizar ahora" title="Actualizar ahora"><RefreshCw size={16} /></button>
        </div>
      </header>

      {loadError && <p className="dx-ag__error" role="alert">{loadError}</p>}

      <div className="dx-ag__kpis" role="group" aria-label="Filtrar por estado">
        {([["pendiente", "pendientes", TONE.kpiPendientes], ["en_curso", "en curso", TONE.en_curso], ["hecho", "hechos", TONE.hecho]] as const).map(([k, label, color]) => (
          <button key={k} type="button" className="dx-ag__kpi" style={tone(color)} aria-pressed={f.estado === k} onClick={() => toggleEstado(k)}>
            <strong>{view.kpis[k]}</strong>
            <span>{label}</span>
          </button>
        ))}
      </div>

      <div className="dx-ag__bar" role="search">
        <input type="search" className="dx-ag__search" placeholder="Buscar en la agenda…" aria-label="Buscar en la agenda" value={f.query} onChange={(e) => setF((p) => ({ ...p, query: e.target.value }))} />
        <button type="button" className="dx-ag__btn dx-ag__btn--ghost dx-ag__filters-toggle" aria-expanded={filtersOpen} onClick={() => setFiltersOpen((o) => !o)}><Filter size={16} /> Filtros</button>
        <div className="dx-ag__filters" data-open={filtersOpen}>
          <select aria-label="Estado" value={f.estado} onChange={(e) => setF((p) => ({ ...p, estado: e.target.value as Filters["estado"] }))}>
            <option value="">Estado: todos</option><option value="pendiente">Pendiente</option><option value="en_curso">En curso</option><option value="hecho">Hecho</option>
          </select>
          <select aria-label="Responsable" value={f.responsable} onChange={(e) => setF((p) => ({ ...p, responsable: e.target.value as Filters["responsable"] }))}>
            <option value="">Responsable: todos</option><option value="Héctor">Héctor</option><option value="Asistente">Asistente</option>
          </select>
          <select aria-label="Sección" value={f.section} onChange={(e) => setF((p) => ({ ...p, section: e.target.value }))}>
            <option value="">Sección: todas</option>{sectionNamesList.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          <button type="button" className="dx-ag__btn dx-ag__btn--ghost" onClick={() => setF(EMPTY_FILTERS)} disabled={!filtered}>Limpiar filtros</button>
          <label className="dx-ag__check"><input type="checkbox" checked={showBitacora} onChange={(e) => setShowBitacora(e.target.checked)} /> Ver también bitácora técnica</label>
        </div>
        <button type="button" className="dx-ag__btn" style={tone(TONE.mint)} onClick={() => { setActionError(null); setCreating(true); }} aria-label="Nuevo pendiente"><Plus size={16} /> <span className="dx-ag__hide-sm">Nuevo pendiente</span></button>
      </div>

      <div className="dx-ag__top">
        <section className="dx-ag__panel" aria-labelledby="ag-cargos">
          <h3 id="ag-cargos" className="dx-ag__h" style={tone(TONE.esperando)}><i aria-hidden /> Cargos: lo que vence hoy o está vencido</h3>
          <div className="dx-ag__box">
            {view.cargos.length === 0 ? <p className="dx-ag__muted">Sin cargos registrados.</p> : view.cargos.map((c) => (
              <div key={c.id} className="dx-ag__cargo" style={tone(CARGO_TONE[c.status])}>
                <i className="dx-ag__dot" aria-hidden />
                <div className="dx-ag__cargo-main">
                  <strong>{c.concept}</strong>
                  <span className="dx-ag__muted">{cargoLine(c)}</span>
                  {cargoOpen === c.id && <span className="dx-ag__muted">{c.detail || "Sin notas."}{c.paidAt ? " · Marcado pagado " + formatCdmx(c.paidAt) : ""}</span>}
                  <span className="dx-ag__cargo-actions">
                    {c.status !== "Pagado" && (confirmPaid === c.id ? (
                      <>
                        <button type="button" className="dx-ag__btn dx-ag__btn--sm" style={tone(TONE.hecho)} disabled={busy} onClick={() => void onPaid(c.id)}><Check size={14} /> Confirmar pago</button>
                        <button type="button" className="dx-ag__btn dx-ag__btn--sm dx-ag__btn--ghost" onClick={() => setConfirmPaid(null)}>Cancelar</button>
                      </>
                    ) : (
                      <button type="button" className="dx-ag__btn dx-ag__btn--sm" style={tone(TONE.hecho)} onClick={() => setConfirmPaid(c.id)}>Marcar como pagado</button>
                    ))}
                    <button type="button" className="dx-ag__btn dx-ag__btn--sm dx-ag__btn--ghost" aria-expanded={cargoOpen === c.id} onClick={() => setCargoOpen((o) => (o === c.id ? null : c.id))}>Ver detalle</button>
                  </span>
                </div>
                <span className="dx-ag__status-text">{c.status}</span>
              </div>
            ))}
          </div>
        </section>

        <section className="dx-ag__panel" aria-labelledby="ag-mine">
          <h3 id="ag-mine" className="dx-ag__h" style={tone(TONE.mint)}><i aria-hidden /> Lo que te toca a ti ({view.mine.length})</h3>
          <div className="dx-ag__box">
            {view.mine.length === 0 ? <p className="dx-ag__muted">No tienes acciones pendientes para hoy</p> : (
              <ol className="dx-ag__mine">
                {view.mine.map((c) => (
                  <li key={c.id} style={tone(c.estado === "en_curso" ? TONE.en_curso : TONE.mint)}>
                    <button type="button" onClick={() => openItem(c.id, c.section)}><i aria-hidden /> <span>{c.number != null ? c.number + ". " : ""}{c.title}</span></button>
                  </li>
                ))}
              </ol>
            )}
          </div>
        </section>
      </div>

      {actionError && !open && !creating && <p className="dx-ag__error" role="alert">{actionError}</p>}
      {lastToggle && (
        <div className="dx-ag__toast" role="status">
          <span>{lastToggle.estado === "hecho" ? "✓ Marcado como hecho:" : "○ Reabierto como pendiente:"} <strong>{lastToggle.title}</strong></span>
          <button
            type="button"
            className="dx-ag__btn dx-ag__btn--sm dx-ag__btn--ghost"
            disabled={Boolean(savingIds[lastToggle.id])}
            onClick={() => void applyStatus(lastToggle.id, nextToggleEstado(lastToggle.estado), false).then((ok) => ok && setLastToggle(null))}
          >
            Deshacer
          </button>
          <button type="button" className="dx-ag__icon dx-ag__icon--sm" onClick={() => setLastToggle(null)} aria-label="Cerrar aviso"><X size={14} /></button>
        </div>
      )}
      {filtered && view.visibleItems === 0 && <p className="dx-ag__muted">Nada coincide con la búsqueda o los filtros.</p>}
      {view.totalItems === 0 && <p className="dx-ag__muted">Aún no hay puntos de agenda sincronizados.</p>}

      {visibleSections.map((s, idx) => {
        const isHechos = s.name === HECHOS_SECTION;
        const isCollapsed = collapsed[s.name] ?? false;
        const color = sectionTone(s.name, idx);
        return (
          <section key={s.name} className="dx-ag__section">
            <h3 className="dx-ag__h" style={tone(color)}>
              <button type="button" aria-expanded={!isCollapsed} onClick={() => setCollapsed((c) => ({ ...c, [s.name]: !isCollapsed }))}>
                <i aria-hidden /> {s.name} <small>({isHechos ? s.items.length + " hechos" : s.open + " abiertos"})</small>
                <ChevronDown size={18} className="dx-ag__chev" data-open={!isCollapsed} aria-hidden />
              </button>
            </h3>
            {!isCollapsed && (
              <div className="dx-ag__cards">
                {s.items.map((c) => (
                  <Card
                    key={c.id}
                    c={c}
                    blockColor={color}
                    saving={Boolean(savingIds[c.id])}
                    onOpen={(id) => openItem(id)}
                    onToggle={onToggle}
                  />
                ))}
              </div>
            )}
          </section>
        );
      })}

      {showBitacora && (
        <section className="dx-ag__section">
          <h3 className="dx-ag__h" style={tone(TONE.neutro)}><span><i aria-hidden /> Bitácora técnica <small>({view.bitacora.length})</small></span></h3>
          <div className="dx-ag__cards">
            {view.bitacora.map((c) => (
              <Card
                key={c.id}
                c={c}
                blockColor={TONE.neutro}
                saving={false}
                onOpen={(id) => openItem(id)}
                onToggle={onToggle}
              />
            ))}
          </div>
        </section>
      )}

      <footer className="dx-ag__footer">Para: LSCA Héctor M. Salcido Roacho · Donexto</footer>

      {open && <Drawer c={open} busy={busy} error={actionError} onClose={() => setOpenId(null)} onStatus={(e) => onStatus(open.id, e)} onNote={(t) => onNote(open.id, t)} />}
      {creating && <NewItemModal sections={openSectionNames} busy={busy} error={actionError} onClose={() => setCreating(false)} onSave={(v) => void onCreate(v)} />}
    </section>
  );
}
