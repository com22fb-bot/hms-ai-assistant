// Lista de casos con estado scheduled en todos los dispositivos.
// sh e2e/build.sh && DEVICE_SHOTS=/workspace/informes/don104_dispositivos node e2e/cases-devices.mjs
import { createServer } from "node:http";
import { readFileSync, mkdirSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const pw = await import(process.env.PLAYWRIGHT_CORE || "playwright-core");
const here = dirname(fileURLToPath(import.meta.url));
const require = createRequire(join(here, "cases-devices.mjs"));
let axePath = process.env.AXE_CORE_PATH;
if (!axePath) {
  try { axePath = require.resolve("../node_modules/axe-core/axe.min.js"); }
  catch { axePath = require.resolve("axe-core/axe.min.js"); }
}
const dist = join(here, "dist");
const out = resolve(process.env.DEVICE_SHOTS || join(dist, "cases-devices"));
mkdirSync(out, { recursive: true });

const UA = {
  ios: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1",
  ipad: "Mozilla/5.0 (iPad; CPU OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1",
  mac: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15",
  android: "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Mobile Safari/537.36",
  huawei: "Mozilla/5.0 (Linux; Android 12; HUAWEI P50) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/114.0.0.0 Mobile Safari/537.36 HuaweiBrowser/14.0.6.302",
  tab: "Mozilla/5.0 (Linux; Android 14; SM-X710) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36",
  win: "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36",
  edge: "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36 Edg/130.0",
};

const baseDevices = [
  { id: "iphone-se", name: "iPhone SE", engine: "webkit", w: 375, h: 667, touch: true, ua: UA.ios, safe: { top: 20, bottom: 0, side: 0 }, ci: true },
  { id: "iphone-15-pro-max", name: "iPhone 15 Pro Max", engine: "webkit", w: 430, h: 932, touch: true, ua: UA.ios, safe: { top: 59, bottom: 34, side: 0 }, ci: true },
  { id: "ipad-mini", name: "iPad Mini", engine: "webkit", w: 768, h: 1024, touch: true, ua: UA.ipad, safe: { top: 24, bottom: 20, side: 0 }, ci: true },
  { id: "ipad-pro", name: "iPad Pro", engine: "webkit", w: 1024, h: 1366, touch: true, ua: UA.ipad, safe: { top: 24, bottom: 20, side: 0 } },
  { id: "mac-safari", name: "Mac Safari", engine: "webkit", w: 1440, h: 900, ua: UA.mac, ci: true },
  { id: "android-small", name: "Android pequeño", engine: "chromium", w: 360, h: 740, touch: true, mobile: true, ua: UA.android, ci: true },
  { id: "pixel", name: "Pixel", engine: "chromium", w: 412, h: 915, touch: true, mobile: true, ua: UA.android },
  { id: "huawei", name: "Huawei", engine: "chromium", w: 360, h: 780, touch: true, mobile: true, ua: UA.huawei, ci: true },
  { id: "galaxy-tab", name: "Galaxy Tab", engine: "chromium", w: 800, h: 1280, touch: true, mobile: true, ua: UA.tab },
  { id: "windows-1366", name: "Windows Chrome 1366", engine: "chromium", w: 1366, h: 768, ua: UA.win, ci: true },
  { id: "windows-1920", name: "Windows Chrome 1920", engine: "chromium", w: 1920, h: 1080, ua: UA.win },
  { id: "windows-edge", name: "Windows Edge", engine: "edge", w: 1366, h: 768, ua: UA.edge },
  { id: "firefox-desktop", name: "Firefox escritorio", engine: "firefox", w: 1366, h: 768, ci: true },
  { id: "firefox-android", name: "Firefox Android", engine: "firefox", w: 412, h: 915, touch: true, noMobile: true },
  { id: "iphone-se-texto-200", name: "iPhone SE texto 200%", engine: "webkit", w: 375, h: 667, touch: true, ua: UA.ios, safe: { top: 20, bottom: 0, side: 0 }, zoom: true, portraitOnly: true, ci: true },
];

let devices = [];
for (const d of baseDevices) {
  if (!d.touch) { devices.push({ ...d }); continue; }
  devices.push({ ...d, id: d.id + "-vertical" });
  if (!d.portraitOnly) {
    const iphone15 = d.id === "iphone-15-pro-max";
    devices.push({
      ...d, id: d.id + "-horizontal", w: d.h, h: d.w, landscape: true, ci: Boolean(d.ci && (d.id === "iphone-15-pro-max" || d.id === "android-small")),
      safe: d.safe ? (iphone15 ? { top: 0, bottom: 21, side: 59 } : d.id === "iphone-se" ? { top: 0, bottom: 0, side: 0 } : { top: 24, bottom: 20, side: 0 }) : undefined,
    });
  }
}
if (process.env.DEVICE_SUBSET === "1") devices = devices.filter((d) => d.ci);
if (process.env.DEVICE_FILTER) devices = devices.filter((d) => new RegExp(process.env.DEVICE_FILTER).test(d.id));


const LABELS = {
  es: ["Programado", "Sin acción", "Requiere revisión", "Estado desconocido"],
  en: ["Scheduled", "No action", "Needs review", "Unknown status"],
  fr: ["Planifié", "Sans action", "À vérifier", "Statut inconnu"],
  it: ["Programmato", "Nessuna azione", "Da verificare", "Stato sconosciuto"],
  pt: ["Agendado", "Sem ação", "Requer revisão", "Estado desconhecido"],
};
const LANGS = Object.keys(LABELS);

const server = createServer((req, res) => {
  const url = new URL(req.url, "http://localhost");
  try {
    if (url.pathname === "/" || url.pathname === "/index.html") {
      res.writeHead(200, { "content-type": "text/html" });
      res.end('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="./cases.css"></head><body><div id="root"></div><script src="./cases.js"></script></body></html>');
      return;
    }
    const file = url.pathname.slice(1);
    if (!/^[a-z0-9.-]+$/i.test(file)) throw new Error("ruta inválida");
    res.writeHead(200, { "content-type": file.endsWith(".js") ? "text/javascript" : file.endsWith(".css") ? "text/css" : "application/octet-stream" });
    res.end(readFileSync(join(dist, file)));
  } catch {
    res.writeHead(404); res.end();
  }
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const origin = "http://127.0.0.1:" + server.address().port;

async function launch(engine) {
  if (engine === "edge") {
    try { return await pw.chromium.launch({ channel: "msedge", headless: true }); }
    catch { return launch("chromium"); }
  }
  if (engine === "chromium") {
    const opts = { headless: true, args: ["--no-sandbox"] };
    if (process.env.CHROME_PATH) opts.executablePath = process.env.CHROME_PATH;
    return pw.chromium.launch(opts);
  }
  if (engine === "webkit") return pw.webkit.launch({ headless: true });
  return pw.firefox.launch({ headless: true });
}

function check(condition, message) {
  if (!condition) throw new Error(message);
}

async function layout(page) {
  return page.evaluate(() => {
    const issues = [];
    const vw = window.innerWidth;
    if (document.documentElement.scrollWidth > vw + 1) issues.push("desbordamiento horizontal " + document.documentElement.scrollWidth + ">" + vw);
    const root = document.querySelector("main");
    if (!root) return ["sin contenido principal"];
    const badges = [...root.querySelectorAll("[data-case-status]")];
    for (const el of [...badges, ...root.querySelectorAll("[data-status-filter], [data-testid^='dx-pending-']")]) {
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) issues.push("control o etiqueta invisible: " + el.textContent);
      if (r.left < -1 || r.right > vw + 1) issues.push("fuera de pantalla: " + el.textContent);
      if (el.scrollWidth > el.clientWidth + 2) issues.push("texto recortado: " + el.textContent);
    }
    const filters = [...root.querySelectorAll("[data-status-filter], [data-testid^='dx-pending-']")];
    for (let i = 0; i < filters.length; i++) for (let j = i + 1; j < filters.length; j++) {
      const a = filters[i].getBoundingClientRect(), b = filters[j].getBoundingClientRect();
      if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 2 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 2)
        issues.push("filtros traslapados");
    }
    for (const row of root.querySelectorAll(".ev")) {
      const badge = row.querySelector(":scope > [data-case-status]");
      if (!badge) continue;
      const b = badge.getBoundingClientRect();
      for (const other of row.children) {
        if (other === badge || getComputedStyle(other).display === "none") continue;
        const a = other.getBoundingClientRect();
        if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 2 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 2)
          issues.push("etiqueta de estado traslapada: " + badge.textContent);
      }
    }
    const text = root.innerText || "";
    if (/future_unknown_status|needs_review|no_action|waiting_external|waiting_internal|\[object Object\]/.test(text))
      issues.push("código técnico visible");
    return issues;
  });
}

async function run(browser, engine, d, lang) {
  const failures = [];
  let ctx;
  const shot = join(out, "casos-" + d.id + ".png");
  try {
    const mobile = engine === "chromium" && d.mobile;
    ctx = await browser.newContext({
      viewport: { width: d.w, height: d.h },
      ...(d.ua ? { userAgent: d.ua } : {}),
      hasTouch: Boolean(d.touch),
      isMobile: Boolean(mobile),
      locale: lang,
    });
    await ctx.addInitScript((value) => {
      try { window.localStorage.setItem("donexto-language", value); } catch {}
    }, lang);
    const page = await ctx.newPage();
    page.on("pageerror", (e) => failures.push("error de página: " + e.message));
    await page.route("**/*", (route) => {
      const u = route.request().url();
      if (u.startsWith(origin)) return route.continue();
      return route.abort();
    });
    const [scheduled, noAction, review, unknown] = LABELS[lang];
    const activate = async (loc) => { if (d.touch) await loc.tap(); else await loc.click(); };
    const assertLayout = async () => { failures.push(...await layout(page)); };

    await page.goto(origin + "/?lang=" + lang);
    await page.locator('[data-case-status="scheduled"]').waitFor({ timeout: 10000 });
    if (d.zoom) {
      await page.evaluate(() => {
        const els = [...document.querySelectorAll("body, body *")];
        const sizes = els.map((el) => parseFloat(getComputedStyle(el).fontSize));
        els.forEach((el, i) => el.style.setProperty("font-size", sizes[i] * 2 + "px", "important"));
      });
    }
    const expectBadge = async (status, label) => {
      const text = String(await page.locator('[data-case-status="' + status + '"]').first().textContent()).trim();
      check(text === label, "etiqueta " + status + ": " + text + " != " + label);
    };
    await expectBadge("scheduled", scheduled);
    await expectBadge("no_action", noAction);
    await expectBadge("needs_review", review);
    await expectBadge("unknown", unknown);
    check(await page.locator("[data-case-status]").count() === 13, "no se muestran todos los estados");
    await assertLayout();
    await page.locator('[data-case-status="scheduled"]').scrollIntoViewIfNeeded();
    await page.screenshot({ path: shot, fullPage: false });

    await page.addScriptTag({ path: axePath });
    const axe = await page.evaluate(async () => {
      const result = await window.axe.run(document.querySelector("main"), { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] } });
      return result.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.slice(0, 3).map((n) => n.target.join(" ")) }));
    });
    for (const v of axe) {
      if (v.impact === "serious" || v.impact === "critical") failures.push("axe " + v.id + " " + v.nodes.join(","));
    }

    const scheduledFilter = page.locator('[data-status-filter="scheduled"]');
    if (d.touch) {
      await scheduledFilter.tap();
    } else {
      await page.locator('[data-status-filter="open"]').focus();
      let reached = false;
      for (let i = 0; i < 12; i++) {
        await page.keyboard.press("Tab");
        if (await scheduledFilter.evaluate((el) => el === document.activeElement)) { reached = true; break; }
      }
      check(reached, "Tab no llega al filtro Programado");
      await page.keyboard.press("Enter");
    }
    check(await scheduledFilter.getAttribute("aria-pressed") === "true", "filtro sin aria-pressed");
    check(await page.locator("[data-case-status]").count() === 1, "el filtro Programado no deja un solo caso");
    await expectBadge("scheduled", scheduled);
    await assertLayout();

    const row = page.locator('[data-help-key="openCase"]');
    const accessible = await row.ariaSnapshot();
    check(accessible.includes(scheduled), "el lector de pantalla no anuncia Programado: " + accessible);
    if (d.touch) await row.tap();
    else { await row.focus(); await page.keyboard.press("Enter"); }
    await page.locator(".case-view").waitFor({ timeout: 5000 });
    await expectBadge("scheduled", scheduled);
    await page.locator(".case-top .back").click();

    await activate(page.locator('[data-status-filter="open"]'));
    const openStatuses = await page.locator("[data-case-status]").evaluateAll((els) => els.map((e) => e.getAttribute("data-case-status")));
    check(openStatuses.includes("scheduled") && openStatuses.includes("unknown") && !openStatuses.includes("no_action"), "filtro Abiertos incorrecto");
    await activate(page.locator('[data-status-filter="no_action"]'));
    check(await page.locator("[data-case-status]").count() === 1, "filtro Sin acción incorrecto");

    await page.goto(origin + "/?view=dashboard&lang=" + lang);
    await page.locator('[data-testid="dx-pending-scheduled"]').waitFor({ timeout: 10000 });
    await activate(page.locator('[data-testid="dx-pending-scheduled"]'));
    check(await page.locator('[data-testid="dx-row"]').count() === 1, "filtro Programado del tablero incorrecto");
    await expectBadge("scheduled", scheduled);
    await assertLayout();

    await page.goto(origin + "/?view=legacy&lang=" + lang);
    await page.locator('.case-status[data-case-status="scheduled"]').waitFor({ timeout: 10000 });
    await expectBadge("scheduled", scheduled);
    await expectBadge("unknown", unknown);
  } catch (e) {
    try {
      const pg = ctx && ctx.pages()[0];
      if (pg && process.env.DEVICE_DEBUG) {
        await pg.screenshot({ path: join(out, "debug-" + d.id + ".png"), fullPage: true });
        console.log("DEBUG", pg.url(), (await pg.locator("body").innerText()).slice(0, 2500), String(e.stack).split("\n").filter((l) => l.includes("cases-devices")).join(" | "));
      }
    } catch {}
    failures.push(String(e.message || e).split("\n")[0].slice(0, 400) + " @ " + ((String(e.stack || "").match(/cases-devices\.mjs:\d+/) || [""])[0]));
  } finally {
    if (ctx) await ctx.close().catch(() => {});
  }
  const unique = [...new Set(failures)];
  console.log((unique.length ? "FAIL " : "PASS ") + d.id + " " + lang + (unique.length ? " :: " + unique.join(" ; ") : ""));
  return { device: d.id, name: d.name, engine, viewport: d.w + "x" + d.h, lang, ok: unique.length === 0, failures: unique, shot: unique.length ? null : shot };
}

const results = [];
const launched = {};
try {
  for (const e of new Set(devices.map((d) => d.engine))) launched[e] = await launch(e);
  const jobs = [];
  devices.forEach((d, i) => {
    jobs.push({ d, lang: LANGS[i % LANGS.length] });
  });
  // En la corrida completa se prueban además los cinco idiomas en un teléfono.
  if (process.env.DEVICE_SUBSET !== "1" && !process.env.DEVICE_FILTER) {
    const phone = devices.find((d) => d.id === "iphone-se-vertical");
    if (phone) for (const lang of LANGS) {
      if (!jobs.some((j) => j.d === phone && j.lang === lang)) jobs.push({ d: phone, lang });
    }
  }
  let next = 0;
  await Promise.all(Array.from({ length: Number(process.env.DEVICE_CONCURRENCY || 4) }, async () => {
    while (next < jobs.length) {
      const { d, lang } = jobs[next++];
      const actual = d.engine === "edge" ? launched[d.engine].browserType().name() : d.engine;
      results.push(await run(launched[d.engine], actual, d, lang));
    }
  }));
} finally {
  for (const b of Object.values(launched)) await b.close();
  server.close();
}
results.sort((a, b) => (a.device + a.lang).localeCompare(b.device + b.lang));
writeFileSync(join(out, "resultados.json"), JSON.stringify(results, null, 2));
const failed = results.filter((r) => !r.ok).length;
console.log("CASE DEVICES devices=" + devices.length + " total=" + results.length + " failed=" + failed);
process.exit(failed ? 1 : 0);
