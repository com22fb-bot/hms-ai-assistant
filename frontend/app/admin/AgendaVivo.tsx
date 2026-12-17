"use client";

import { CheckCircle2, Loader2, RefreshCw, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ESTADO_LABEL, type PedidoEstado } from "@/lib/bitacoraEstado";
import {
  buildView,
  clockCdmx,
  formatCdmx,
  mergeRows,
  semaforo,
  type AgendaItem,
  type AgendaRow,
} from "@/lib/agendaVivo";
import { supabase } from "@/lib/supabase";
import "@/app/admin/agendaVivo.css";

// Respaldo si Realtime no entrega cambios: se vuelve a leer cada 30 s (60 s si está en vivo).
const POLL_LIVE_MS = 60_000;
const POLL_OFFLINE_MS = 30_000;

type Conn = "conectando" | "en_vivo" | "reconectando";
type MobileTab = "en_curso" | "pendientes";
const SEMAFORO_LABEL = { activo: "Activo", detenido: "Sin avance en 24 h", urgente: "Prioritario" } as const;

function Evidence({ item }: { item: AgendaItem }) {
  if (!item.evidence.length) return null;
  return (
    <span className="dx-av__evidence">
      {item.evidence.map((e) => (
        <a key={e.url} href={e.url} target="_blank" rel="noopener noreferrer">
          {e.label}
        </a>
      ))}
    </span>
  );
}

function ItemCard({ item, now, onOpen }: { item: AgendaItem; now: Date; onOpen: (id: string) => void }) {
  const sem = semaforo(item, now);
  return (
    <article className="dx-av__card" data-semaforo={sem}>
      <button type="button" className="dx-av__card-main" onClick={() => onOpen(item.id)}>
        <span className="dx-av__meta">
          <span className="dx-av__dot" aria-label={SEMAFORO_LABEL[sem]} title={SEMAFORO_LABEL[sem]} />
          <span className="dx-av__pill">{item.package}</span>
          <span className="dx-av__pill">P{item.priority}</span>
          <span className="dx-av__estado">{ESTADO_LABEL[item.estado]}</span>
        </span>
        <strong className="dx-av__title">{item.title}</strong>
        <span className="dx-av__times">
          {item.startedAt && <span>Inicio: {formatCdmx(item.startedAt)}</span>}
          <span>Última actividad: {formatCdmx(item.lastActivity)}</span>
        </span>
      </button>
      <Evidence item={item} />
    </article>
  );
}

function DoneCard({ item, onOpen }: { item: AgendaItem; onOpen: (id: string) => void }) {
  return (
    <article className="dx-av__card dx-av__card--done">
      <button type="button" className="dx-av__card-main" onClick={() => onOpen(item.id)}>
        <strong className="dx-av__title">
          <CheckCircle2 size={15} aria-hidden /> {item.title}
        </strong>
        <span className="dx-av__times">
          <span>Terminado: {formatCdmx(item.completedAt)}</span>
          <span className="dx-av__pill">{item.package}</span>
        </span>
      </button>
      <Evidence item={item} />
    </article>
  );
}

function Drawer({ item, onClose }: { item: AgendaItem; onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="dx-av__overlay" role="presentation" onClick={onClose}>
      <aside className="dx-av__drawer" role="dialog" aria-modal="true" aria-label={item.title} onClick={(e) => e.stopPropagation()}>
        <header className="dx-av__drawer-head">
          <h3>{item.title}</h3>
          <button type="button" className="dx-admin__btn dx-admin__btn--ghost" onClick={onClose} aria-label="Cerrar">
            <X size={16} />
          </button>
        </header>
        <dl className="dx-av__dl">
          <dt>Estado</dt><dd>{ESTADO_LABEL[item.estado]}</dd>
          <dt>Paquete</dt><dd>{item.package}</dd>
          <dt>Prioridad</dt><dd>P{item.priority}</dd>
          <dt>Registrado</dt><dd>{formatCdmx(item.occurredAt, true)}</dd>
          <dt>Inicio</dt><dd>{formatCdmx(item.startedAt, true)}</dd>
          <dt>Terminado</dt><dd>{formatCdmx(item.completedAt, true)}</dd>
          <dt>Última actividad</dt><dd>{formatCdmx(item.lastActivity, true)}</dd>
        </dl>
        {item.detail && <p className="dx-av__detail">{item.detail}</p>}
        <Evidence item={item} />
        {item.historial.length > 0 && (
          <>
            <h4>Historial</h4>
            <ol className="dx-av__timeline">
              {item.historial.map((h, i) => (
                <li key={h.at + i}>
                  <strong>{ESTADO_LABEL[h.estado] ?? h.estado}</strong> — {formatCdmx(h.at, true)}
                </li>
              ))}
            </ol>
          </>
        )}
      </aside>
    </div>
  );
}

export function AgendaVivo() {
  const [rows, setRows] = useState<AgendaRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [conn, setConn] = useState<Conn>("conectando");
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const [now, setNow] = useState(() => new Date());
  const [query, setQuery] = useState("");
  const [pkg, setPkg] = useState("");
  const [estado, setEstado] = useState<PedidoEstado | "">("");
  const [mobileTab, setMobileTab] = useState<MobileTab>("en_curso");
  const [openId, setOpenId] = useState<string | null>(null);
  const loadingRef = useRef(false);

  const load = useCallback(async () => {
    if (loadingRef.current) return;
    loadingRef.current = true;
    setLoading(true);
    try {
      const { data, error: err } = await supabase
        .from("admin_events")
        .select("*")
        .order("occurred_at", { ascending: false })
        .limit(1000);
      if (err) {
        setError("No fue posible cargar la agenda.");
        return;
      }
      setError(null);
      // Reemplaza con la lectura completa pero conserva cambios más recientes llegados en vivo.
      const fresh = (data ?? []) as AgendaRow[];
      const ids = new Set(fresh.map((d) => d.id));
      setRows((prev) => mergeRows(fresh, (prev ?? []).filter((r) => ids.has(r.id))));
      const t = new Date();
      setUpdatedAt(t);
      setNow(t);
    } finally {
      loadingRef.current = false;
      setLoading(false);
    }
  }, []);

  // Carga inicial + Realtime (respeta RLS: solo admins reciben cambios).
  useEffect(() => {
    const first = window.setTimeout(() => void load(), 0);
    const channel = supabase
      .channel("admin-agenda-vivo")
      .on("postgres_changes", { event: "*", schema: "public", table: "admin_events" }, (payload) => {
        const t = new Date();
        if (payload.eventType === "DELETE") {
          const id = (payload.old as { id?: string })?.id;
          if (id) setRows((prev) => mergeRows(prev ?? [], [], [id]));
        } else {
          setRows((prev) => mergeRows(prev ?? [], [payload.new as AgendaRow]));
        }
        setUpdatedAt(t);
        setNow(t);
      })
      .subscribe((status) => {
        if (status === "SUBSCRIBED") setConn("en_vivo");
        else if (status === "CHANNEL_ERROR" || status === "TIMED_OUT" || status === "CLOSED") setConn("reconectando");
      });
    return () => {
      window.clearTimeout(first);
      void supabase.removeChannel(channel);
    };
  }, [load]);

  // Lectura periódica de respaldo + al volver a la pestaña.
  useEffect(() => {
    const id = window.setInterval(() => void load(), conn === "en_vivo" ? POLL_LIVE_MS : POLL_OFFLINE_MS);
    const onVisible = () => document.visibilityState === "visible" && void load();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [conn, load]);

  const view = useMemo(() => buildView(rows ?? [], { query, package: pkg, estado }, now), [rows, query, pkg, estado, now]);
  const allItems = useMemo(
    () => [...view.enCurso, ...view.pendientes.flatMap((g) => g.items), ...view.hoy, ...view.terminados],
    [view],
  );
  const openItem = openId ? allItems.find((i) => i.id === openId) ?? null : null;
  const filtered = Boolean(query.trim() || pkg || estado);
  const clearFilters = () => {
    setQuery("");
    setPkg("");
    setEstado("");
  };

  if (rows === null && !error) {
    return (
      <section className="dx-admin__section dx-av">
        <p className="dx-av__muted"><Loader2 className="dx-admin__spin" size={16} /> Cargando agenda en vivo…</p>
      </section>
    );
  }

  const emptyText = filtered ? "Nada coincide con la búsqueda o los filtros." : null;

  return (
    <section className="dx-admin__section dx-av" aria-label="Agenda y pendientes en vivo">
      <header className="dx-av__head">
        <div>
          <p className="dx-av__eyebrow">Donexto Admin</p>
          <h2>Agenda y pendientes en vivo</h2>
        </div>
        <div className="dx-av__status">
          <span className="dx-av__conn" data-conn={conn} role="status">
            <span className="dx-av__dot" aria-hidden />
            {conn === "en_vivo" ? "En vivo" : conn === "reconectando" ? "Reconectando…" : "Conectando…"}
          </span>
          <span className="dx-av__muted">Actualizado: {updatedAt ? clockCdmx(updatedAt) + " CDMX" : "—"}</span>
          <button type="button" className="dx-admin__btn dx-admin__btn--ghost" onClick={() => void load()} disabled={loading} aria-label="Actualizar ahora" title="Actualizar ahora">
            {loading ? <Loader2 className="dx-admin__spin" size={16} /> : <RefreshCw size={16} />} ↻
          </button>
        </div>
      </header>

      {error && <div className="dx-admin__alert is-error" role="alert">{error}</div>}

      <div className="dx-av__toolbar" role="search">
        <input
          type="search"
          className="dx-av__search"
          placeholder="Buscar…"
          aria-label="Buscar en la agenda"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <button type="button" className={filtered ? "dx-av__chip" : "dx-av__chip is-active"} onClick={clearFilters}>Todos</button>
        <select className="dx-av__chip" aria-label="Paquete" value={pkg} onChange={(e) => setPkg(e.target.value)}>
          <option value="">Paquete</option>
          {view.packages.map((p) => <option key={p} value={p}>{p}</option>)}
        </select>
        <select className="dx-av__chip" aria-label="Estado" value={estado} onChange={(e) => setEstado(e.target.value as PedidoEstado | "")}>
          <option value="">Estado</option>
          <option value="en_curso">En curso</option>
          <option value="pendiente">Pendiente</option>
          <option value="hecho">Realizado</option>
        </select>
      </div>

      <div className="dx-av__tabs" role="tablist" aria-label="Vista">
        <button type="button" role="tab" aria-selected={mobileTab === "en_curso"} className={mobileTab === "en_curso" ? "is-active" : ""} onClick={() => setMobileTab("en_curso")}>
          En curso ({view.enCurso.length})
        </button>
        <button type="button" role="tab" aria-selected={mobileTab === "pendientes"} className={mobileTab === "pendientes" ? "is-active" : ""} onClick={() => setMobileTab("pendientes")}>
          Pendientes ({view.pendientesCount})
        </button>
      </div>

      <div className="dx-av__grid">
        <div className="dx-av__main">
          <section className="dx-av__block" data-mobile-hidden={mobileTab !== "en_curso"}>
            <h3 className="dx-av__h"><span className="dx-av__dot" data-tone="activo" aria-hidden /> EN CURSO <small>({view.enCurso.length})</small></h3>
            {view.enCurso.length === 0 ? (
              <p className="dx-av__empty">{emptyText ?? "No hay trabajo en curso en este momento."}</p>
            ) : (
              view.enCurso.map((it) => <ItemCard key={it.id} item={it} now={now} onOpen={setOpenId} />)
            )}
          </section>
          <section className="dx-av__block" data-mobile-hidden={mobileTab !== "pendientes"}>
            <h3 className="dx-av__h"><span className="dx-av__dot" data-tone="detenido" aria-hidden /> PENDIENTES <small>({view.pendientesCount})</small></h3>
            {view.pendientes.length === 0 ? (
              <p className="dx-av__empty">{emptyText ?? "Sin pendientes. ¡Todo al día!"}</p>
            ) : (
              view.pendientes.map((g) => (
                <div key={g.package} className="dx-av__group">
                  <h4>{g.package} <small>({g.items.length})</small></h4>
                  {g.items.map((it) => <ItemCard key={it.id} item={it} now={now} onOpen={setOpenId} />)}
                </div>
              ))
            )}
          </section>
        </div>

        <aside className="dx-av__side">
          <details className="dx-av__block" open>
            <summary className="dx-av__h">Agenda viva — Hoy <small>({view.hoy.length})</small></summary>
            {view.hoy.length === 0 ? (
              <p className="dx-av__empty">{emptyText ?? "Sin actividad registrada hoy."}</p>
            ) : (
              <ol className="dx-av__today">
                {view.hoy.map((it) => (
                  <li key={it.id}>
                    <button type="button" onClick={() => setOpenId(it.id)}>
                      <span className="dx-av__muted">{formatCdmx(it.lastActivity).slice(11, 16)}</span>
                      <span>{it.title}</span>
                      <span className="dx-av__estado">{ESTADO_LABEL[it.estado]}</span>
                    </button>
                  </li>
                ))}
              </ol>
            )}
          </details>
          <details className="dx-av__block" open>
            <summary className="dx-av__h">Historial de terminados <small>({view.terminados.length})</small></summary>
            {view.terminados.length === 0 ? (
              <p className="dx-av__empty">{emptyText ?? "Todavía no hay terminados."}</p>
            ) : (
              view.terminados.map((it) => <DoneCard key={it.id} item={it} onOpen={setOpenId} />)
            )}
          </details>
        </aside>
      </div>

      {openItem && <Drawer item={openItem} onClose={() => setOpenId(null)} />}
    </section>
  );
}
