import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

import { HELP_ALIASES, HELP_ENTRIES, helpEntryForKey } from "./helpKb.ts";
import { detectInstallPlatform, normalizeQuestion, routeQuestion, suggestionsForScreen } from "./helpRouter.ts";
import { askLocal } from "./commandCenter.ts";
import { downloadIssueFrom, pendingItems, todayEntries, unifiedAlerts } from "./dashboardV3.ts";
import type { LifeItem } from "./lifeAreas.ts";

const root = fileURLToPath(new URL("../../", import.meta.url));
const read = (path: string) => readFileSync(join(root, path), "utf8");

function sources(dir: string): string[] {
  const out: string[] = [];
  for (const name of readdirSync(join(root, dir))) {
    const rel = join(dir, name);
    if (statSync(join(root, rel)).isDirectory()) out.push(...sources(rel));
    else if (/\.(tsx|ts)$/.test(name) && !/\.test\./.test(name)) out.push(rel);
  }
  return out;
}

function covered(key: string, where: string) {
  const entry = helpEntryForKey(key);
  assert.ok(entry, "Falta ayuda para «" + key + "» en " + where);
  assert.ok(!entry.hoverOnly, "La ayuda de «" + key + "» no responde preguntas");
  assert.ok(entry.target.view || entry.target.action, "La ayuda de «" + key + "» no tiene destino");
}

test("cobertura: toda opción de navegación tiene ayuda", () => {
  const app = read("components/nucleo/NucleoApp.tsx");
  for (const name of ["NAV", "NAV_AC"]) {
    const match = app.match(new RegExp("const " + name + "\\b[\\s\\S]*?=\\s*\\[([\\s\\S]*?)\\];"));
    assert.ok(match, name);
    const ids = [...match[1].matchAll(/id:\s*"([^"]+)"/g)].map((m) => m[1]);
    assert.ok(ids.length > 0, name);
    for (const id of ids) covered("nav-" + id, name);
  }
  const nav = app.match(/const NAV_AC\b[\s\S]*?=\s*\[([\s\S]*?)\];/)![1];
  assert.deepEqual([...nav.matchAll(/id:\s*"([^"]+)"/g)].map((m) => m[1]), ["today", "pending", "agenda", "mail", "categories", "settings"]);
  const mobile = app.match(/<nav className="tabbar"[\s\S]*?<\/nav>/);
  assert.ok(mobile);
  const keys = [...mobile[0].matchAll(/helpKey="([^"]+)"/g)].map((m) => m[1]);
  assert.deepEqual(keys.slice(0, 5), ["nav-today", "nav-pending", "agenda", "nav-mail", "nav-menu"]);
  for (const key of keys) covered(key, "barra inferior");
});

test("cobertura: toda pestaña de Configuración tiene ayuda", () => {
  const settings = read("components/nucleo/SettingsView.tsx");
  const type = settings.match(/export type SettingsTab\s*=([\s\S]*?);/);
  assert.ok(type);
  const tabs = [...type[1].matchAll(/"([^"]+)"/g)].map((m) => m[1]);
  assert.ok(tabs.length >= 6);
  for (const tab of tabs) covered("tab" + tab.charAt(0).toUpperCase() + tab.slice(1), "Configuración");
});

test("cobertura: todo data-help-key de la interfaz tiene ayuda", () => {
  let count = 0;
  for (const file of [...sources("components"), ...sources("app")]) {
    const text = read(file);
    for (const m of text.matchAll(/(?:data-help-key|\bhelpKey)\s*=\s*(?:"([^"]+)"|'([^']+)'|\{\s*["']([^"']+)["']\s*\})/g)) {
      const key = m[1] ?? m[2] ?? m[3];
      if (key.includes("${")) continue; // selector dinámico, no es una clave fija
      covered(key, file);
      count++;
    }
    // Expresiones dinámicas: solo se permiten las que esta prueba ya expande o reenvía.
    for (const m of text.matchAll(/data-help-key=\{([\s\S]*?)\}(?=[\s/>])/g)) {
      const expr = m[1].trim();
      if (/^["']/.test(expr)) continue;
      const known = expr.includes("nav-") && expr.includes("item.id")
        || expr.includes("tab") && expr.includes("charAt(0)")
        || expr === "helpKey";
      assert.ok(known, "data-help-key dinámico sin comprobar en " + file + ": " + expr);
    }
  }
  assert.ok(count > 40);
});

test("cobertura: catálogo único y cada entrada lleva a algún lugar", () => {
  const ids = HELP_ENTRIES.map((e) => e.id);
  assert.equal(new Set(ids).size, ids.length, "ids repetidos");
  for (const entry of HELP_ENTRIES) covered(entry.id, "helpKb");
  for (const [alias, id] of Object.entries(HELP_ALIASES)) assert.ok(ids.includes(id), alias + " → " + id);
  for (const view of ["today", "pending", "agenda", "mail", "categories", "alerts", "settings"]) {
    for (const id of suggestionsForScreen(view, "mail")) covered(id, view);
  }
});

const QUESTIONS: Array<[string, string]> = [
  ["cómo instalo la app", "installAndroid"],
  ["¿Cómo instalo Donexto en mi iPhone?", "installIos"],
  ["q hago para instlar la app en mi cel", "installAndroid"],
  ["instalar windows", "installWindows"],
  ["quiero poner donexto en mi mac", "installMac"],
  ["abrí el enlace en whatsapp y no puedo instalar", "installInApp"],
  ["cómo desinstalo la aplicación", "uninstall"],
  ["cómo actualizo la aplicación", "updateApp"],
  ["está en google play?", "installAndroid"],
  ["cómo conecto yahoo con contraseña de app", "connectYahoo"],
  ["vincular mi cuenta de gmail", "connectGmail"],
  ["cómo conecto outlook", "connectOutlook"],
  ["conectar icloud", "connectIcloud"],
  ["cómo elimino mi cuenta", "deleteAccount"],
  ["quiero borrar mi cuenta de donexto", "deleteAccount"],
  ["puedo desconectar mi correo", "disconnectMail"],
  ["cómo marco un pendiente como hecho", "done"],
  ["cómo pospongo un asunto", "snooze"],
  ["descartar un caso", "dismiss"],
  ["cómo reabro un caso", "reopen"],
  ["dónde veo mis pendientes", "pending"],
  ["dónde está la agenda", "agenda"],
  ["cómo busco un correo", "mailSearch"],
  ["cómo creo una regla", "rules"],
  ["cambiar el tema", "theme"],
  ["cómo oculto a nexto", "hideNexto"],
  ["activar notificasiones", "notifications"],
  ["configurasion", "settings"],
  ["qué pasa si no tengo internet", "offline"],
  ["atajos de teclado", "shortcuts"],
  ["cómo importo correos anteriores", "importMail"],
  ["dónde veo los asuntos antiguos", "history"],
  ["hola, quisiera saber cómo puedo instalar la aplicación en mi computadora con windows, gracias", "installWindows"],
  ["donexto puede borrar mis correos?", "readOnly"],
  ["cómo cierro sesión", "logout"],
];

test("preguntas naturales en español", () => {
  const failures: string[] = [];
  for (const [question, expected] of QUESTIONS) {
    const route = routeQuestion(question, null, "android");
    const got = route.entries[0]?.id ?? route.kind;
    if (got !== expected || route.kind === "mail") failures.push(question + " → " + got + " (esperado " + expected + ")");
  }
  assert.deepEqual(failures, []);
});

test("instalación: detecta dispositivo y explica todos los pasos", () => {
  assert.equal(detectInstallPlatform("Mozilla/5.0 (Linux; Android 14) Chrome/120"), "android");
  assert.equal(detectInstallPlatform("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) Safari/604"), "ios");
  assert.equal(detectInstallPlatform("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120"), "windows");
  assert.equal(detectInstallPlatform("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) Safari/605"), "mac");
  assert.equal(detectInstallPlatform("Mozilla/5.0 (Linux; Android 14; wv) WhatsApp"), "inapp");
  for (const id of ["installAndroid", "installIos", "installWindows", "installMac", "installInApp", "uninstall", "updateApp"]) {
    const entry = HELP_ENTRIES.find((e) => e.id === id)!;
    assert.ok((entry.copy.es.steps?.length ?? 0) >= 3, id);
  }
  const ios = HELP_ENTRIES.find((e) => e.id === "installIos")!;
  assert.match(ios.copy.es.steps!.join(" "), /Compartir/);
  assert.match(ios.copy.es.steps!.join(" "), /Agregar a inicio/);
  assert.match(HELP_ENTRIES.find((e) => e.id === "install")!.copy.es.body, /instalar-android\.html/);
  assert.match(HELP_ENTRIES.find((e) => e.id === "installAndroid")!.copy.es.steps!.join(" "), /instalar-android\.html/);
  assert.doesNotMatch(HELP_ENTRIES.find((e) => e.id === "installAndroid")!.copy.es.steps!.join(" "), /menú ⋮/);
  assert.equal(routeQuestion("cómo instalo la app", null, "mac").entries[0].id, "installMac");
});

test("repreguntas: recuerda el tema anterior", () => {
  let route = routeQuestion("cómo instalo la app", null, "android");
  for (const [q, id] of [["¿y en iPhone?", "installIos"], ["¿y en Windows?", "installWindows"], ["y en mac", "installMac"], ["¿y en Android?", "installAndroid"]]) {
    route = routeQuestion(q, route.context, "android");
    assert.equal(route.entries[0]?.id, id, q);
    assert.equal(route.followUp, true, q);
  }
  const connect = routeQuestion("cómo conecto gmail", null, "android");
  assert.equal(routeQuestion("¿y yahoo?", connect.context, "android").entries[0]?.id, "connectYahoo");
});

test("separa ayuda y búsqueda de correos", () => {
  for (const q of ["busca correo de instalación de Telmex", "pedidos amazon", "factura de luz", "correos de yahoo", "buscar en mis correos factura de CFE"]) {
    const route = routeQuestion(q, null, "android");
    assert.equal(route.kind, "mail", q);
    assert.equal(route.entries.length, 0, q);
  }
  assert.equal(routeQuestion("busca correo de instalación de Telmex").mailQuery, "instalación de Telmex");
  const ambiguous = routeQuestion("pedidos", null, "android");
  assert.equal(ambiguous.kind, "ambiguous");
  assert.equal(ambiguous.entries[0]?.id, "orders");

  const items = [make("a", { title: "Instalación de Telmex", line: "Instalación de Telmex", sender: "Telmex" })];
  const route = routeQuestion("busca correo de instalación de Telmex");
  assert.ok(askLocal(items, route.mailQuery, NOW).hits.some((h) => h.id === "a"));
});

test("pregunta desconocida: sugiere temas útiles", () => {
  const route = routeQuestion("cómo hago zzzz qqq", null, "android", "agenda");
  assert.equal(route.kind, "unknown");
  assert.ok(route.suggestions.length > 0);
  assert.equal(route.suggestions[0].id, "agenda");
  assert.deepEqual(normalizeQuestion("¿Q hago, xq?"), ["que", "hago", "porque"]);
});

const NOW = new Date("2026-12-26T12:00:00-06:00");
function make(id: string, patch: Partial<LifeItem> = {}): LifeItem {
  return {
    id, source: "case", caseId: id, messageId: null, title: "Aviso " + id, line: "Aviso " + id,
    area: "other", sender: "Remitente", when: "2026-12-25T10:00:00-06:00", dueAt: null,
    status: "new", priority: "normal", amount: null, amountRaw: null, refund: false,
    priceIncrease: false, reconciled: false, requestedAction: null, sourceCount: 1, ...patch,
  };
}

test("Hoy: todas las categorías, urgencia real y pedidos solo con problema", () => {
  const items = [
    make("work", { area: "work" }),
    make("gov", { area: "government", dueAt: "2026-12-24T12:00:00-06:00" }),
    make("travel", { area: "travel", dueAt: "2026-12-26T18:00:00-06:00" }),
    make("ins", { area: "insurance", dueAt: "2026-12-29T12:00:00-06:00" }),
    make("order", { area: "orders", title: "Pedido confirmado", line: "Pedido confirmado" }),
    make("late", { area: "orders", title: "Tu pedido está retrasado", line: "Tu pedido está retrasado" }),
    make("old", { area: "work", when: "2012-01-01T00:00:00Z", priority: "critical" }),
  ];
  const rows = todayEntries(items, NOW);
  assert.deepEqual(rows.slice(0, 3).map((r) => r.item.id), ["gov", "travel", "ins"]);
  const ids = rows.map((r) => r.item.id);
  assert.ok(ids.includes("work"));
  assert.ok(ids.includes("late"));
  assert.ok(!ids.includes("order"));
  assert.ok(!ids.includes("old"));
  assert.deepEqual(pendingItems(items, "history", "all", NOW, () => false).map((i) => i.id), ["old"]);
  assert.equal(items.find((i) => i.id === "old")!.status, "new");
});

test("Pendientes y alertas: familia, filtros y reglas", () => {
  const items = [
    make("h", { area: "home" }), make("s", { area: "health" }), make("e", { area: "education" }),
    make("w", { area: "work", sender: "Jefe" }), make("d", { status: "resolved" }), make("z", { area: "travel" }),
  ];
  const snoozed = (i: LifeItem) => i.id === "z";
  assert.deepEqual(pendingItems(items, "open", "family", NOW, snoozed).map((i) => i.id).sort(), ["e", "h", "s"]);
  assert.deepEqual(pendingItems(items, "snoozed", "all", NOW, snoozed).map((i) => i.id), ["z"]);
  assert.deepEqual(pendingItems(items, "done", "all", NOW, snoozed).map((i) => i.id), ["d"]);
  const rules = [{ id: "r", kind: "sender" as const, value: "Jefe", enabled: true }];
  const notes = [
    { id: "n1", title: "Aviso", read_at: null },
    { id: "n2", title: "Leído", read_at: "2026-12-25" },
  ];
  const alerts = unifiedAlerts(items, notes, rules, NOW, snoozed);
  assert.deepEqual(alerts.map((a) => a.key), ["item:w", "note:n1"]);
});

test("descarga: avisa si está incompleta o falló", () => {
  assert.equal(downloadIssueFrom({ job_status: "completed", progress: { errors: 0 } }), null);
  assert.equal(downloadIssueFrom({ job_status: "completed", progress: { errors: 3 } })?.kind, "partial");
  assert.equal(downloadIssueFrom({ job_status: "failed" })?.kind, "failed");
  assert.equal(downloadIssueFrom({ job_status: "partial" })?.kind, "partial");
  assert.equal(downloadIssueFrom({ active: { id: "x" } })?.kind, "running");
});
