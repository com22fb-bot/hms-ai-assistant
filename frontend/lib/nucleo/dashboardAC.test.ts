import assert from "node:assert/strict";
import test from "node:test";

import {
  actionInbox,
  agendaBucket,
  agendaDays,
  applyDone,
  categoryGroups,
  currencyOf,
  dailyBriefing,
  dashBadges,
  DASH_NAV,
  inTransit,
  markDoneIds,
  monthTotals,
  needsAction,
  nextoSwitch,
  pruneDone,
  pruneSnooze,
  realNotes,
  sectionItems,
  suggestions,
  themeOf,
  unmarkDoneIds,
  type AgendaItem,
} from "./dashboardAC.ts";
import { LIFE_AREA_IDS, type LifeItem } from "./lifeAreas.ts";
import { mergePrefs } from "./prefs.ts";

// Las fechas se agrupan en la zona del usuario (el navegador); fija la zona para que la prueba no dependa del servidor de CI.
process.env.TZ = "America/Mexico_City";

const NOW = new Date("2026-12-16T12:00:00-06:00");

function item(id: string, patch: Partial<LifeItem> = {}): LifeItem {
  return {
    id,
    source: "thread",
    caseId: null,
    messageId: id,
    title: "Aviso " + id,
    line: "Aviso " + id,
    area: "other",
    sender: "Remitente",
    when: "2026-12-15T10:00:00-06:00",
    dueAt: null,
    status: "new",
    priority: "normal",
    amount: null,
    amountRaw: null,
    refund: false,
    priceIncrease: false,
    reconciled: false,
    requestedAction: null,
    sourceCount: 1,
    ...patch,
  };
}

const FIXTURE: LifeItem[] = [
  item("pay-due", { source: "case", caseId: "c1", area: "bills", dueAt: "2026-12-16T23:59:00-06:00", amount: 1250, amountRaw: "$1,250.00 MXN" }),
  item("pay-usd", { area: "money", amount: 20, amountRaw: "$20.00", title: "Your receipt", line: "Your payment receipt" }),
  item("order-ship", { area: "orders", title: "Tu pedido fue enviado", line: "Tu pedido fue enviado" }),
  item("order-done", { area: "orders", title: "Tu pedido fue entregado", line: "Tu pedido fue entregado" }),
  item("sec-login", { area: "security", kind: "security_alert", title: "Nuevo inicio de sesión" }),
  item("sec-code", { area: "security", kind: "verification_code", title: "Tu código de verificación" }),
  item("family", { area: "home", source: "case", caseId: "c2", title: "Junta escolar" }),
  item("promo", { area: "promos", title: "Ofertas" }),
  item("sub", { area: "subscriptions", priceIncrease: true, title: "Sube el precio de tu plan" }),
];

test("menú: máximo 6 opciones, con Categorías y sin Áreas de vida ni Suscripciones", () => {
  assert.ok(DASH_NAV.length <= 6);
  assert.ok(DASH_NAV.includes("categories"));
  assert.ok(!DASH_NAV.includes("areas" as never));
  assert.ok(!DASH_NAV.includes("subs" as never));
});

test("temas: pagos, pedidos, seguridad real y familia; códigos y promociones fuera", () => {
  assert.equal(themeOf(FIXTURE[0]), "payments");
  assert.equal(themeOf(FIXTURE[8]), "payments");
  assert.equal(themeOf(FIXTURE[2]), "orders");
  assert.equal(themeOf(FIXTURE[4]), "security");
  assert.equal(themeOf(FIXTURE[5]), null);
  assert.equal(themeOf(FIXTURE[6]), "family");
  assert.equal(themeOf(FIXTURE[7]), null);
  assert.equal(themeOf(item("x", { title: "Boleta de calificaciones de la escuela" })), "family");
});

test("bandeja de acción: 4 grupos y solo lo que pide acción", () => {
  const groups = actionInbox(FIXTURE, NOW);
  assert.deepEqual(groups.map((group) => group.theme), ["payments", "orders", "security", "family"]);
  const ids = groups.flatMap((group) => group.items.map((entry) => entry.id));
  assert.ok(ids.includes("pay-due"));
  assert.ok(ids.includes("order-ship"));
  assert.ok(!ids.includes("order-done"), "entregado no pide acción");
  assert.ok(ids.includes("sec-login"));
  assert.ok(!ids.includes("sec-code"), "los códigos de rutina no cuentan");
  assert.ok(ids.includes("family"));
  assert.ok(!ids.includes("promo"));
  assert.ok(!ids.includes("pay-usd"), "un recibo informativo sin fecha no pide acción");
});

test("insignias: sin doble conteo; Pedidos solo cuenta en camino", () => {
  const badges = dashBadges(FIXTURE, NOW);
  const unique = new Set(actionInbox(FIXTURE, NOW).flatMap((group) => group.items.map((entry) => entry.id)));
  assert.equal(badges.today, unique.size);
  assert.equal(badges.orders, 1);
  assert.equal(badges.security, undefined);
  assert.equal(badges.categories, undefined);
  const twice = dashBadges([...FIXTURE, FIXTURE[0]], NOW);
  assert.equal(twice.today, badges.today, "la misma línea no cuenta dos veces");
});

test("pospuesto sale de la bandeja y de las insignias", () => {
  const snoozed = (entry: LifeItem) => entry.id === "pay-due";
  assert.equal(dashBadges(FIXTURE, NOW, snoozed).today, (dashBadges(FIXTURE, NOW).today ?? 0) - 1);
  assert.ok(!sectionItems(FIXTURE, "payments", "open", snoozed).some((entry) => entry.id === "pay-due"));
});

test("Hecho persiste para correos SIN caso (preferencias) y se puede deshacer", () => {
  const done = markDoneIds({}, ["sec-login"], NOW);
  const after = applyDone(FIXTURE, done);
  assert.equal(after.find((entry) => entry.id === "sec-login")?.status, "resolved");
  assert.ok(!actionInbox(after, NOW).flatMap((group) => group.items).some((entry) => entry.id === "sec-login"));
  // Recarga: las preferencias del servidor vuelven a pasar por mergePrefs.
  const reloaded = mergePrefs(JSON.parse(JSON.stringify({ doneItems: done })));
  assert.deepEqual(reloaded.doneItems, done);
  assert.equal(applyDone(FIXTURE, reloaded.doneItems).find((entry) => entry.id === "sec-login")?.status, "resolved");
  const undone = unmarkDoneIds(done, ["sec-login"]);
  assert.equal(applyDone(FIXTURE, undone).find((entry) => entry.id === "sec-login")?.status, "new");
});

test("Hecho de un grupo marca todas sus líneas; los registros viejos se podan", () => {
  const grouped = item("g", { groupIds: ["a", "b"] });
  assert.equal(applyDone([grouped], { b: NOW.toISOString() })[0].status, "resolved");
  const old = pruneDone({ viejo: "2026-01-01T00:00:00Z", nuevo: NOW.toISOString() }, NOW);
  assert.deepEqual(Object.keys(old), ["nuevo"]);
  assert.deepEqual(pruneSnooze({ a: "2026-12-01T00:00:00Z", b: "2026-12-20T00:00:00Z" }, NOW), { b: "2026-12-20T00:00:00Z" });
});

test("Posponer persiste en preferencias", () => {
  const prefs = mergePrefs({ snooze: { "thread:x": "2026-12-17T09:00:00.000Z" } });
  assert.equal(prefs.snooze["thread:x"], "2026-12-17T09:00:00.000Z");
});

test("Pagos y cargos: pestaña Suscripciones separada; Seguridad sin códigos", () => {
  assert.deepEqual(sectionItems(FIXTURE, "payments", "all").map((entry) => entry.id), ["pay-due", "pay-usd"]);
  assert.deepEqual(sectionItems(FIXTURE, "payments", "all", () => false, "subscriptions").map((entry) => entry.id), ["sub"]);
  assert.deepEqual(sectionItems(FIXTURE, "security", "all").map((entry) => entry.id), ["sec-login"]);
});

test("moneda: MXN y USD por separado, nunca todo en USD", () => {
  assert.equal(currencyOf(FIXTURE[0]), "MXN");
  assert.equal(currencyOf(FIXTURE[1]), "USD");
  assert.equal(currencyOf(item("p", { amountRaw: "$350.00", title: "Tu pago fue recibido" })), "MXN");
  assert.equal(currencyOf(item("e", { amountRaw: "12,00 €" })), "EUR");
  const totals = monthTotals(FIXTURE, NOW);
  assert.equal(totals.MXN.out, 1250);
  assert.equal(totals.USD.out, 20);
});

test("Categorías: TODAS las áreas, las que tienen correo primero", () => {
  const groups = categoryGroups(FIXTURE);
  assert.equal(groups.length, LIFE_AREA_IDS.length);
  const firstEmpty = groups.findIndex((group) => group.items.length === 0);
  assert.ok(groups.slice(firstEmpty).every((group) => group.items.length === 0));
  assert.equal(groups.find((group) => group.area === "orders")?.items.length, 2);
});

test("avisos de prueba nunca son alertas", () => {
  const notes = [
    { id: "1", title: "Prueba de Donexto", body: "", notification_type: "push_test", created_at: "", read_at: null },
    { id: "2", title: "Acceso nuevo", body: "", notification_type: "security", created_at: "", read_at: null },
  ];
  assert.deepEqual(realNotes(notes).map((note) => note.id), ["2"]);
});

const AGENDA: AgendaItem[] = [
  { source_type: "message", source_id: "m1", kind: "due", status: "active", starts_at: "2026-12-16T23:59:00-06:00", time_known: false, title: "Pago de tarjeta" },
  { source_type: "message", source_id: "m2", kind: "delivery", status: "active", starts_at: "2026-12-17T23:59:00-06:00", time_known: false, title: "Entrega de paquete" },
  { source_type: "message", source_id: "m3", kind: "trial_end", status: "active", starts_at: "2026-12-18T23:59:00-06:00", time_known: false, title: "Prueba gratis" },
  { source_type: "message", source_id: "m4", kind: "appointment", status: "cancelled", starts_at: "2026-12-19T10:30:00-06:00", time_known: true, title: "Cita" },
  { source_type: "message", source_id: "m5", kind: "event", status: "active", starts_at: "2027-01-20T10:00:00-06:00", time_known: true, title: "Evento" },
  { source_type: "message", source_id: "m6", kind: "due", status: "active", starts_at: "2026-11-01T23:59:00-06:00", time_known: false, title: "Viejo" },
  { source_type: "case", source_id: "c9", kind: "due", status: "active", starts_at: "2026-12-16T23:59:00-06:00", time_known: false, title: "Pago de tarjeta" },
];

test("agenda: agrupa por día, sin duplicados ni vencidos viejos", () => {
  const days = agendaDays(AGENDA, NOW);
  assert.deepEqual(days.map((day) => day.bucket), ["today", "tomorrow", "week", "later"]);
  assert.equal(days[0].items.length, 1, "el mismo pago de caso y correo sale una vez");
  assert.equal(agendaBucket({ starts_at: "2026-12-16T09:00:00-06:00", time_known: true }, NOW), "overdue");
});

test("resumen del día: acciones, agenda, entregas, renovaciones y dinero", () => {
  const brief = dailyBriefing(FIXTURE, AGENDA, NOW);
  assert.equal(brief.actions, dashBadges(FIXTURE, NOW).today);
  assert.equal(brief.top[0].id, "pay-due");
  assert.equal(brief.deliveries, 1);
  assert.equal(brief.renewals, 1);
  assert.equal(brief.agendaWeek, 4, "la cita cancelada no cuenta");
  assert.equal(brief.money.MXN.out, 1250);
});

test("sugerencias de Nexto por reglas, máximo 3 y se pueden descartar", () => {
  const items = [...FIXTURE, item("r1", { area: "money", sender: "Banco X" }), item("r2", { area: "bills", sender: "Banco X" })];
  const list = suggestions(items, AGENDA, [], NOW);
  assert.ok(list.length <= 3);
  assert.equal(list[0].kind, "rule");
  assert.ok(list.some((entry) => entry.kind === "doneDelivered"));
  const withRule = suggestions(items, AGENDA, [{ kind: "sender", value: "banco x" }, { kind: "sender", value: "Remitente" }], NOW);
  assert.ok(!withRule.some((entry) => entry.kind === "rule"));
  const dismissed = suggestions(items, AGENDA, [], NOW, [list[0].id]);
  assert.ok(!dismissed.some((entry) => entry.id === list[0].id));
});

test("pedidos: en camino vs entregado", () => {
  assert.equal(inTransit(FIXTURE[2]), true);
  assert.equal(inTransit(FIXTURE[3]), false);
  assert.equal(needsAction(FIXTURE[3], NOW), false);
});

test("Nexto: el interruptor de su pantalla queda igual que el de Configuración", () => {
  assert.deepEqual(nextoSwitch({ guide: true, hiddenLocally: false }, false), { guide: true, hiddenLocally: true });
  assert.deepEqual(nextoSwitch({ guide: true, hiddenLocally: true }, true), { guide: true, hiddenLocally: false });
  assert.deepEqual(nextoSwitch({ guide: false, hiddenLocally: false }, true), { guide: true, hiddenLocally: false });
});
