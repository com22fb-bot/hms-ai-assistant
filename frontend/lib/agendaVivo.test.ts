import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import {
  SIN_PAQUETE,
  applyFilters,
  buildView,
  clockCdmx,
  compareItems,
  formatCdmx,
  groupByPackage,
  isAgendaRow,
  isTodayCdmx,
  matchesSearch,
  mergeRows,
  safeEvidenceUrl,
  semaforo,
  sortItems,
  toAgendaItem,
  type AgendaRow,
} from "./agendaVivo.ts";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");

let seq = 0;
function row(p: Partial<AgendaRow> & { estado?: "pendiente" | "en_curso" | "hecho" } = {}): AgendaRow {
  const { estado = "pendiente", ...rest } = p;
  seq += 1;
  return {
    id: "id-" + seq,
    occurred_at: "2026-12-16T15:00:00Z",
    updated_at: "2026-12-16T15:00:00Z",
    title: "Tarea " + seq,
    detail: "",
    severity: "info",
    status: estado === "hecho" ? "resuelto" : "abierto",
    ended_at: estado === "hecho" ? "2026-12-16T20:00:00Z" : null,
    meta: { kind: "pedido", estado, historial: [] },
    ...rest,
  };
}

const NOW = new Date("2026-12-17T01:30:00Z"); // 16-dic 19:30 CDMX

test("en curso va antes que pendientes y terminados", () => {
  const items = [row({ estado: "hecho" }), row({ estado: "pendiente", priority: 1 }), row({ estado: "en_curso", priority: 5 })].map(toAgendaItem);
  assert.deepEqual(sortItems(items).map((i) => i.estado), ["en_curso", "pendiente", "hecho"]);
});

test("dentro del mismo estado ordena por prioridad, luego sort_order, luego antigüedad", () => {
  const a = toAgendaItem(row({ priority: 2, sort_order: 5, title: "a" }));
  const b = toAgendaItem(row({ priority: 1, sort_order: 9, title: "b" }));
  const c = toAgendaItem(row({ priority: 2, sort_order: 1, title: "c" }));
  const d = toAgendaItem(row({ priority: 2, title: "d" })); // sin sort_order va al final
  const e = toAgendaItem(row({ priority: 2, sort_order: 1, title: "e", occurred_at: "2026-12-10T00:00:00Z" }));
  assert.deepEqual([a, b, c, d, e].sort(compareItems).map((i) => i.title), ["b", "e", "c", "a", "d"]);
});

test("prioridad se limita a 1–5 y por defecto es 3", () => {
  assert.equal(toAgendaItem(row({ priority: 9 })).priority, 5);
  assert.equal(toAgendaItem(row({ priority: 0 })).priority, 1);
  assert.equal(toAgendaItem(row()).priority, 3);
});

test("agrupa pendientes por paquete; grupos por mejor prioridad y 'Sin paquete' al final", () => {
  const items = [
    row({ package: "P3", priority: 3 }),
    row({ package: "P2", priority: 1 }),
    row({ priority: 1 }),
    row({ package: "P3", priority: 2 }),
    row({ meta: { kind: "pedido", estado: "pendiente", paquete: "P4" } }),
  ].map(toAgendaItem);
  const groups = groupByPackage(items);
  assert.deepEqual(groups.map((g) => g.package), ["P2", "P3", "P4", SIN_PAQUETE]);
  assert.deepEqual(groups[1].items.map((i) => i.priority), [2, 3]);
});

test("formato CDMX 24 h con zona America/Mexico_City", () => {
  assert.equal(formatCdmx("2026-12-17T01:45:07Z"), "16/12/2026 19:45 CDMX");
  assert.equal(formatCdmx("2026-12-17T01:45:07Z", true), "16/12/2026 19:45:07 CDMX");
  assert.equal(formatCdmx("2026-07-01T05:05:00Z"), "30/06/2026 23:05 CDMX");
  assert.equal(formatCdmx(null), "—");
  assert.equal(formatCdmx("no-es-fecha"), "—");
  assert.equal(clockCdmx(new Date("2026-12-16T18:00:09Z")), "12:00:09");
});

test("'hoy' se calcula con el día de CDMX, no el de UTC", () => {
  assert.equal(isTodayCdmx("2026-12-16T06:30:00Z", NOW), true); // 00:30 CDMX del 16
  assert.equal(isTodayCdmx("2026-12-16T05:30:00Z", NOW), false); // 23:30 CDMX del 15
  assert.equal(isTodayCdmx(null, NOW), false);
});

test("solo se muestran URLs de evidencia https de dominios permitidos", () => {
  assert.equal(safeEvidenceUrl("https://github.com/com22fb-bot/hms-ai-assistant/pull/250"), "https://github.com/com22fb-bot/hms-ai-assistant/pull/250");
  assert.ok(safeEvidenceUrl("https://www.donexto.com/admin"));
  assert.ok(safeEvidenceUrl("https://app.donexto.com/"));
  assert.ok(safeEvidenceUrl("https://app.notion.com/p/abc"));
  for (const bad of [
    "javascript:alert(1)",
    "JaVaScRiPt:alert(1)",
    "data:text/html,hola",
    "http://github.com/x",
    "https://github.com.evil.com/x",
    "https://evil.com/?u=https://github.com",
    "https://user:pass@github.com/x",
    "https://github.com:8443/x",
    " https://github.com/x y",
    "",
    null,
    42,
  ]) {
    assert.equal(safeEvidenceUrl(bad), null, String(bad));
  }
});

test("la evidencia insegura no llega a la tarjeta y se etiqueta PR/commit", () => {
  const it = toAgendaItem(row({
    evidence_url: "javascript:alert(1)",
    metadata: { evidencias: [
      "https://github.com/com22fb-bot/hms-ai-assistant/pull/249",
      { url: "https://github.com/com22fb-bot/hms-ai-assistant/commit/fdedec2abc", type: "commit" },
      "https://github.com/com22fb-bot/hms-ai-assistant/pull/249",
      "https://evil.example/x",
    ] },
  }));
  assert.deepEqual(it.evidence.map((e) => e.label), ["PR #249", "Commit fdedec2"]);
});

test("búsqueda sin distinguir mayúsculas ni acentos", () => {
  const it = toAgendaItem(row({ title: "Conexión de Yahoo", detail: "Paquete de SEGURIDAD", package: "P2" }));
  assert.equal(matchesSearch(it, "conexion"), true);
  assert.equal(matchesSearch(it, "YAHOO seguridad"), true);
  assert.equal(matchesSearch(it, "p2"), true);
  assert.equal(matchesSearch(it, "gmail"), false);
  assert.equal(matchesSearch(it, "   "), true);
});

test("deduplica por id en actualizaciones en vivo y conserva la versión más reciente", () => {
  const base = row({ title: "v1", updated_at: "2026-12-16T10:00:00Z" });
  const other = row();
  const newer = { ...base, title: "v2", updated_at: "2026-12-16T11:00:00Z" };
  const older = { ...base, title: "v0", updated_at: "2026-12-16T09:00:00Z" };
  let rows = mergeRows([base, other], [newer]);
  assert.equal(rows.length, 2);
  assert.equal(rows.find((r) => r.id === base.id)?.title, "v2");
  rows = mergeRows(rows, [older, newer, newer]);
  assert.equal(rows.length, 2);
  assert.equal(rows.find((r) => r.id === base.id)?.title, "v2");
  rows = mergeRows(rows, [], [other.id]);
  assert.deepEqual(rows.map((r) => r.id), [base.id]);
});

test("solo entran pedidos, entradas con estado o con paquete (no respaldos ni alertas)", () => {
  assert.equal(isAgendaRow(row()), true);
  assert.equal(isAgendaRow({ ...row(), meta: { kind: "diario", result: "ok" } }), false);
  assert.equal(isAgendaRow({ ...row(), meta: null, package: "P2" }), true);
});

test("vista completa: secciones, hoy, historial y estados vacíos/filtrados", () => {
  const rows = [
    row({ estado: "en_curso", package: "P2", title: "Paquete 2", started_at: "2026-12-16T20:00:00Z", updated_at: "2026-12-17T01:00:00Z" }),
    row({ estado: "pendiente", package: "P3", title: "Tiendas" }),
    row({ estado: "hecho", title: "Viejo", occurred_at: "2026-12-09T18:00:00Z", ended_at: "2026-12-10T18:00:00Z", updated_at: "2026-12-10T18:00:00Z" }),
    row({ estado: "hecho", title: "Nuevo", completed_at: "2026-12-16T22:00:00Z", updated_at: "2026-12-16T22:00:00Z" }),
    { ...row(), meta: { kind: "diario" }, title: "Respaldo" },
  ];
  const v = buildView(rows, { query: "", package: "", estado: "" }, NOW);
  assert.equal(v.total, 4);
  assert.deepEqual(v.enCurso.map((i) => i.title), ["Paquete 2"]);
  assert.equal(v.pendientesCount, 1);
  assert.deepEqual(v.terminados.map((i) => i.title), ["Nuevo", "Viejo"]);
  assert.deepEqual(v.hoy.map((i) => i.title), ["Paquete 2", "Nuevo", "Tiendas"]);
  assert.equal(formatCdmx(v.terminados[0].completedAt), "16/12/2026 16:00 CDMX");
  assert.deepEqual(v.packages, ["P2", "P3", SIN_PAQUETE]);

  const none = buildView(rows, { query: "no existe", package: "", estado: "" }, NOW);
  assert.equal(none.enCurso.length + none.pendientesCount + none.terminados.length + none.hoy.length, 0);
  assert.equal(none.total, 4);
  const onlyP3 = buildView(rows, { query: "", package: "P3", estado: "" }, NOW);
  assert.deepEqual([onlyP3.enCurso.length, onlyP3.pendientesCount, onlyP3.terminados.length], [0, 1, 0]);
  const onlyHecho = applyFilters(rows.filter(isAgendaRow).map(toAgendaItem), { query: "", package: "", estado: "hecho" });
  assert.equal(onlyHecho.length, 2);
  const empty = buildView([], { query: "", package: "", estado: "" }, NOW);
  assert.deepEqual([empty.total, empty.enCurso.length, empty.pendientes.length, empty.terminados.length], [0, 0, 0, 0]);
});

test("semáforo: urgente por prioridad 1, detenido sin avance en 24 h, activo si no", () => {
  assert.equal(semaforo(toAgendaItem(row({ priority: 1 })), NOW), "urgente");
  assert.equal(semaforo(toAgendaItem(row({ updated_at: "2026-12-14T00:00:00Z", occurred_at: "2026-12-14T00:00:00Z" })), NOW), "detenido");
  assert.equal(semaforo(toAgendaItem(row({ updated_at: "2026-12-17T00:00:00Z" })), NOW), "activo");
});

test("la vista no define colores propios: solo tokens existentes del panel", () => {
  const css = read("../app/admin/agendaVivo.css");
  const noComments = css.replace(/\/\*[\s\S]*?\*\//g, "");
  assert.doesNotMatch(noComments, /#[0-9a-f]{3,8}\b/i);
  assert.doesNotMatch(noComments, /\b(rgb|rgba|hsl|hsla|oklch|lab)\(/i);
  // Única variable propia: --tone, que solo puede apuntar a otro token existente (var(--…)).
  for (const m of noComments.matchAll(/(--[a-z0-9-]+)\s*:\s*([^;]+);/gi)) {
    assert.equal(m[1], "--tone", "no declara variables nuevas: " + m[1]);
    assert.match(m[2].trim(), /^var\(--p-[a-z]+\)$/);
  }
});

test("la vista no llama a Slack ni usa llaves de servicio en el cliente", () => {
  const src = read("../app/admin/AgendaVivo.tsx") + read("./agendaVivo.ts");
  assert.doesNotMatch(src, /slack/i);
  assert.doesNotMatch(src, /service_role|SECRET_KEY|SUPABASE_SECRET/);
  assert.match(read("../app/admin/AgendaVivo.tsx"), /from "@\/lib\/supabase"/);
});

test("la migración es aditiva, idempotente y no toca RLS existente", () => {
  const sql = read("../../supabase/migrations/20261216_002_admin_events_agenda_vivo.sql").replace(/--.*$/gm, "");
  for (const col of ["package", "priority", "sort_order", "started_at", "completed_at", "evidence_url", "evidence_type", "metadata"]) {
    assert.match(sql, new RegExp("add column if not exists " + col + "\\b"));
  }
  assert.doesNotMatch(sql, /drop\s+(table|column|policy)/i);
  assert.doesNotMatch(sql, /disable row level security|grant .* to anon|delete from/i);
  assert.match(sql, /priority between 1 and 5/);
});
