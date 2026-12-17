import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import {
  EMPTY_FILTERS,
  HECHOS_SECTION,
  SECTION_ORDER,
  TONE,
  applyOptimisticStatus,
  buildAgendaV2,
  cargoLine,
  cargoStatus,
  fmtDay,
  liveDateCdmx,
  newItemPayload,
  nextToggleEstado,
  normResponsable,
  notePatch,
  paidPatch,
  rowKind,
  sectionTone,
  sensitiveReason,
  statusPatch,
  type NewItemInput,
} from "./agendaV2.ts";
import { DONUT_COLORS, SEVERITY_COLOR } from "./paymentsAgenda.ts";
import type { AgendaRow } from "./agendaVivo.ts";

const NOW = new Date("2026-12-17T02:30:00Z"); // 16-dic 8:30 p. m. CDMX
let n = 0;
function item(p: { estado?: "pendiente" | "en_curso" | "hecho"; section?: string; who?: string; num?: number | null; sortOrder?: number | null; title?: string; detail?: string; evidence?: string | null; updated?: string } = {}): AgendaRow {
  n += 1;
  const estado = p.estado ?? "pendiente";
  return {
    id: "a" + n,
    external_id: "agenda-item-" + n,
    occurred_at: "2026-12-15T12:00:00Z",
    created_at: "2026-12-15T12:00:00Z",
    updated_at: p.updated ?? "2026-12-16T12:00:00Z",
    sort_order: p.sortOrder === undefined ? (p.num === undefined ? n : p.num) : p.sortOrder,
    title: p.title ?? "Punto " + n,
    detail: p.detail ?? "",
    status: estado === "hecho" ? "resuelto" : "abierto",
    ended_at: estado === "hecho" ? "2026-12-16T01:00:00Z" : null,
    evidence_url: p.evidence ?? null,
    meta: { kind: "agenda", estado, historial: [] },
    metadata: { kind: "agenda_item", section: p.section ?? SECTION_ORDER[0], responsable: p.who ?? "Asistente", item_number: p.num === undefined ? n : p.num },
  } as AgendaRow;
}
function cargo(concept: string, m: Record<string, unknown>): AgendaRow {
  n += 1;
  return { id: "c" + n, external_id: "agenda-cargo-" + n, occurred_at: "2026-12-01T00:00:00Z", title: concept, detail: "", status: "abierto",
    meta: { kind: "agenda", estado: "pendiente" }, metadata: { kind: "cargo", concept, ...m } } as AgendaRow;
}
const pedido = (): AgendaRow => ({ id: "p" + ++n, occurred_at: "2026-12-16T00:00:00Z", updated_at: "2026-12-16T00:00:00Z", title: "Pedido técnico", detail: "", status: "abierto", meta: { kind: "pedido", estado: "pendiente" } }) as AgendaRow;

test("solo usa colores ya existentes del panel (agenda de pagos)", () => {
  const existing = new Set([...Object.values(SEVERITY_COLOR), ...DONUT_COLORS]);
  for (const c of Object.values(TONE)) assert.ok(existing.has(c), c);
  for (const [i, sec] of [...SECTION_ORDER, HECHOS_SECTION, "Sección libre"].entries()) {
    assert.ok(existing.has(sectionTone(sec, i)), sec);
  }
});

test("clasifica filas: agenda, cargo, pedido de bitácora y otros", () => {
  assert.equal(rowKind(item()), "agenda_item");
  assert.equal(rowKind(cargo("Cargo X", {})), "cargo");
  assert.equal(rowKind(pedido()), "pedido");
  assert.equal(rowKind({ ...pedido(), meta: { kind: "diario" } } as AgendaRow), "otro");
});

test("KPIs, bloques dinámicos sin encabezados vacíos, ordenados por sort_order y cerrados al final", () => {
  const rows = [
    item({ section: SECTION_ORDER[7], num: 34, sortOrder: 34 }),
    item({ section: SECTION_ORDER[1], num: 7, sortOrder: 7 }),
    item({ section: SECTION_ORDER[0], num: 2, sortOrder: 2, estado: "en_curso" }),
    item({ section: SECTION_ORDER[0], num: 1, sortOrder: 1 }),
    item({ section: SECTION_ORDER[0], num: 4, sortOrder: 4, estado: "hecho" }),
    item({ section: "Cerrados desde el 8-dic", num: null, sortOrder: null, estado: "hecho" }),
    pedido(),
  ];
  const v = buildAgendaV2(rows, EMPTY_FILTERS, NOW);
  assert.deepEqual(v.kpis, { pendiente: 3, en_curso: 1, hecho: 2 });
  // Solo aparecen los bloques presentes (sin los 4 encabezados viejos vacíos) en orden de sort_order + cerrados al final.
  assert.deepEqual(v.sections.map((s) => s.name), [SECTION_ORDER[0], SECTION_ORDER[1], SECTION_ORDER[7], HECHOS_SECTION]);
  assert.deepEqual(v.sections[0].items.map((c) => c.number), [1, 2]);
  assert.equal(v.sections[0].open, 2);
  assert.equal(v.sections.at(-1)!.name, HECHOS_SECTION);
  assert.equal(v.sections.at(-1)!.items.length, 2);
  assert.equal(v.bitacora.length, 0);
  assert.equal(buildAgendaV2(rows, EMPTY_FILTERS, NOW, { bitacora: true }).bitacora.length, 1);
  assert.equal(v.totalItems, 6);
  // Sin filas no se renderiza ningún encabezado vacío.
  assert.deepEqual(buildAgendaV2([], EMPTY_FILTERS, NOW).sections, []);
});

test("Lo que te toca a ti: solo abiertos con Héctor como responsable", () => {
  const rows = [item({ who: "Héctor" }), item({ who: "Héctor + Asistente", estado: "en_curso" }), item({ who: "Héctor", estado: "hecho" }), item({ who: "Asistente" })];
  const v = buildAgendaV2(rows, EMPTY_FILTERS, NOW);
  assert.equal(v.mine.length, 2);
  assert.equal(buildAgendaV2([item({ who: "Asistente" })], EMPTY_FILTERS, NOW).mine.length, 0);
  assert.equal(normResponsable("hector"), "Héctor");
  assert.equal(normResponsable("Héctor + Asistente"), "Héctor + Asistente");
  assert.equal(normResponsable(null), "");
});

test("filtros: búsqueda sin acentos (incl. evidencia), estado, responsable, sección y vacío", () => {
  const rows = [
    item({ title: "Conexión de Yahoo", who: "Héctor" }),
    item({ title: "Tiendas", section: SECTION_ORDER[4], evidence: "https://github.com/com22fb-bot/hms-ai-assistant/pull/251" }),
    item({ title: "Cerrado", estado: "hecho" }),
  ];
  const count = (f: Partial<typeof EMPTY_FILTERS>) => buildAgendaV2(rows, { ...EMPTY_FILTERS, ...f }, NOW).visibleItems;
  assert.equal(count({ query: "CONEXION" }), 1);
  assert.equal(count({ query: "pr #251" }), 1);
  assert.equal(count({ estado: "hecho" }), 1);
  assert.equal(count({ responsable: "Héctor" }), 1);
  assert.equal(count({ responsable: "Asistente" }), 2);
  assert.equal(count({ section: SECTION_ORDER[4] }), 1);
  assert.equal(count({ section: HECHOS_SECTION }), 1);
  assert.equal(count({ query: "nada que coincida" }), 0);
  assert.equal(buildAgendaV2([], EMPTY_FILTERS, NOW).totalItems, 0);
});

test("cargos: Pagado / Vencido / Vence hoy / Próximo con el día de CDMX y orden por urgencia", () => {
  assert.equal(cargoStatus({ due_date: "2026-12-09" }, NOW), "Vencido");
  assert.equal(cargoStatus({ due_date: "2026-12-16" }, NOW), "Vence hoy"); // 02:30 UTC del 17 = 16 en CDMX
  assert.equal(cargoStatus({ due_date: "2026-12-20" }, NOW), "Próximo");
  assert.equal(cargoStatus({ due_date: "2026-12-09", paid_at: "2026-12-16T20:00:00Z" }, NOW), "Pagado");
  assert.equal(cargoStatus({ charge_status: "Pagado", next_charge: "2027-01-15" }, NOW), "Pagado");
  const v = buildAgendaV2([
    cargo("Cargo Railway Hobby 5 USD", { amount: 5, currency: "USD", charge_status: "Pagado", next_charge: "2027-01-15" }),
    cargo("Cargo ChatGPT Go 100 MXN", { amount: 100, currency: "MXN", due_date: "2026-12-09" }),
  ], EMPTY_FILTERS, NOW);
  assert.deepEqual(v.cargos.map((c) => c.status), ["Vencido", "Pagado"]);
  assert.equal(cargoLine(v.cargos[0]), "100.00 MXN · venció 9-dic-2026 · sin confirmar");
  assert.equal(cargoLine(v.cargos[1]), "5.00 USD · próximo cobro 15-ene-2027");
  assert.equal(fmtDay("2026-12-09"), "9-dic-2026");
});

test("fecha en vivo con formato de la agenda en imágenes (hora CDMX)", () => {
  assert.equal(liveDateCdmx(NOW), "16-dic-2026 · 8:30 p. m. (hora CDMX)");
  assert.equal(liveDateCdmx(new Date("2026-12-16T17:55:00Z")), "16-dic-2026 · 11:55 a. m. (hora CDMX)");
  assert.equal(liveDateCdmx(new Date("2026-12-16T06:05:00Z")), "16-dic-2026 · 12:05 a. m. (hora CDMX)");
});

test("rechaza correos, tokens y secretos en textos nuevos", () => {
  assert.equal(sensitiveReason("Revisar tiendas mañana"), null);
  assert.ok(sensitiveReason("escribir a alguien@correo.com"));
  assert.ok(sensitiveReason("token ghp_" + "a".repeat(30)));
  assert.ok(sensitiveReason("sk-" + "b".repeat(30)));
  assert.ok(sensitiveReason("contraseña: hola123"));
  assert.ok(sensitiveReason("x".repeat(45)));
});

const NEW: NewItemInput = { title: "Revisar assetlinks", summary: "Publicar archivo", section: SECTION_ORDER[4], responsable: "Héctor", priority: 2, estado: "pendiente", targetDate: "2026-12-20", evidenceUrl: "https://github.com/com22fb-bot/hms-ai-assistant/pull/251" };

test("nuevo pendiente: fila válida con prefijo agenda-item y metadata limpia", () => {
  const r = newItemPayload(NEW, "2026-12-17T02:30:00.000Z", "abc123");
  assert.ok("row" in r);
  const row = (r as { row: Record<string, unknown> }).row;
  assert.equal(row.external_id, "agenda-item-admin-abc123");
  assert.equal(row.evidence_type, "pr");
  assert.deepEqual((row.meta as { estado: string }).estado, "pendiente");
  assert.deepEqual(row.metadata, { kind: "agenda_item", section: SECTION_ORDER[4], responsable: "Héctor", target_date: "2026-12-20", created_in: "admin", ui_updated_at: "2026-12-17T02:30:00.000Z" });
  assert.ok("error" in newItemPayload({ ...NEW, title: "x" }, "t", "n"));
  assert.ok("error" in newItemPayload({ ...NEW, summary: "mi correo a@b.com" }, "t", "n"));
  assert.ok("error" in newItemPayload({ ...NEW, evidenceUrl: "javascript:alert(1)" }, "t", "n"));
  assert.ok("error" in newItemPayload({ ...NEW, evidenceUrl: "https://evil.example/x" }, "t", "n"));
});

test("cambio de estado, casilla optimista, nota y pago generan parches consistentes sin perder metadata", () => {
  assert.equal(nextToggleEstado("pendiente"), "hecho");
  assert.equal(nextToggleEstado("en_curso"), "hecho");
  assert.equal(nextToggleEstado("hecho"), "pendiente");

  const row = item({ who: "Héctor" });
  const other = item({ who: "Asistente" });
  const opt = applyOptimisticStatus([row, other], row.id, "hecho", "2026-12-17T02:30:00Z");
  assert.ok(opt);
  assert.equal(opt.prevRow, row);
  assert.equal(opt.nextRows[0].status, "resuelto");
  assert.equal(opt.nextRows[0].completed_at, "2026-12-17T02:30:00Z");
  assert.equal(opt.nextRows[1], other);
  assert.equal(applyOptimisticStatus([row], "inexistente", "hecho", "2026-12-17T02:30:00Z"), null);

  const done = statusPatch(row, "hecho", "2026-12-17T02:30:00Z");
  assert.equal(done.status, "resuelto");
  assert.equal(done.completed_at, "2026-12-17T02:30:00Z");
  assert.equal(done.meta.estado, "hecho");
  assert.deepEqual(done.meta.historial.at(-1), { estado: "hecho", at: "2026-12-17T02:30:00Z" });
  assert.equal((done.metadata as { responsable: string }).responsable, "Héctor");
  const reopened = statusPatch({ ...row, ...done } as AgendaRow, "pendiente", "2026-12-17T03:00:00Z");
  assert.equal(reopened.status, "abierto");
  assert.equal(reopened.ended_at, null);
  assert.equal(reopened.completed_at, null);
  assert.equal(reopened.meta.historial.length, 2);
  const note = notePatch(row, "  Listo para revisar  ", "2026-12-17T02:31:00Z");
  assert.ok("patch" in note);
  assert.deepEqual((note as { patch: { metadata: { notas: unknown[] } } }).patch.metadata.notas, [{ at: "2026-12-17T02:31:00Z", text: "Listo para revisar" }]);
  assert.ok("error" in notePatch(row, "   ", "t"));
  assert.ok("error" in notePatch(row, "llave sk-" + "z".repeat(30), "t"));
  const paid = paidPatch(cargo("Cargo X", { due_date: "2026-12-09" }), "2026-12-17T02:32:00Z", "user-1");
  assert.equal(paid.metadata.charge_status, "Pagado");
  assert.equal(paid.metadata.paid_by, "user-1");
  assert.equal(paid.meta.estado, "hecho");
});

test("el panel solo escribe con la sesión del admin, incluye casillas accesibles y sin llaves ni Slack", () => {
  const src = readFileSync(new URL("../app/admin/AgendaVivo.tsx", import.meta.url), "utf8");
  assert.doesNotMatch(src, /service_role|SECRET_KEY|slack/i);
  assert.match(src, /from "@\/lib\/supabase"/);
  assert.match(src, /type="checkbox"/);
  assert.match(src, /applyOptimisticStatus/);
  assert.match(src, /Para: LSCA Héctor M. Salcido Roacho · Donexto/);
  assert.match(src, /No tienes acciones pendientes para hoy/);
});
