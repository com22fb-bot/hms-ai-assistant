// Pantalla Hoy real con casos largos, avisos flotantes y descarga minimizada.
// sh e2e/build.sh && DEVICE_SHOTS=/workspace/informes/don105_dispositivos/flotantes node e2e/floating-devices.mjs
import { createServer } from "node:http";
import { readFileSync, mkdirSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const pw = await import(process.env.PLAYWRIGHT_CORE || "playwright-core");
const here = dirname(fileURLToPath(import.meta.url));
const dist = join(here, "dist");
const out = resolve(process.env.DEVICE_SHOTS || join(dist, "floating-devices"));
mkdirSync(out, { recursive: true });

// Misma matriz de dispositivos que la prueba de descarga.
const source = readFileSync(join(here, "devices.mjs"), "utf8");
const start = source.indexOf("const UA = {");
const end = source.indexOf('if (process.env.DEVICE_SUBSET === "1")');
if (start < 0 || end < 0) throw new Error("No se encontró la matriz de dispositivos");
let devices = new Function(source.slice(start, end) + "; return devices;")();
if (process.env.DEVICE_SUBSET === "1") devices = devices.filter((d) => d.ci);
if (process.env.DEVICE_FILTER) devices = devices.filter((d) => new RegExp(process.env.DEVICE_FILTER).test(d.id));

const server = createServer((req, res) => {
  const url = new URL(req.url, "http://localhost");
  try {
    if (url.pathname === "/") {
      res.setHeader("content-type", "text/html; charset=utf-8");
      res.end('<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><link rel="stylesheet" href="/floating.css"></head><body style="margin:0"><div id="root"></div><script src="/floating.js"><\/script></body></html>');
      return;
    }
    if (url.pathname === "/offline") {
      res.setHeader("content-type", "text/html; charset=utf-8");
      res.end(readFileSync(join(here, "..", "public", "offline.html")));
      return;
    }
    const name = url.pathname.slice(1);
    const data = readFileSync(join(dist, name));
    res.setHeader("content-type", name.endsWith(".js") ? "text/javascript" : name.endsWith(".css") ? "text/css" : "application/octet-stream");
    res.end(data);
  } catch {
    res.statusCode = 404;
    res.end("");
  }
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const origin = "http://127.0.0.1:" + server.address().port;

const now = Date.now();
const iso = (offset = 0) => new Date(now + offset).toISOString();
const cases = Array.from({ length: 20 }, (_, i) => {
  const title = i === 0
    ? "Angelica Hernandez Belmont te escribió sobre un trámite: «Oficio Circular No. 270.000.00/026/2026»."
    : i === 19
      ? "Último caso: entrega del informe mensual de actividades y documentación del Centro de Rehabilitación e Inclusión."
      : "Entrega – Trámite " + (i + 1) + ": la Secretaría te escribió sobre el informe de actividades y los documentos pendientes de revisión del área " + "ABCDEFGHIJKLMNOPQRST"[i] + ".";
  return {
    id: "00000000-0000-0000-0000-" + String(i + 1).padStart(12, "0"),
    title, case_type: "general", status: "new", priority: i < 3 ? "high" : "normal",
    risk_score: 10, summary: title, requested_action: null,
    requester_name: i === 0 ? "Angelica Hernandez Belmont" : "Secretaría de Salud del Estado " + (i + 1),
    requester_email: "tramites@area" + String.fromCharCode(97 + i) + ".test",
    last_activity_at: iso(-i * 60000), due_at: iso(0), event_at: null, source_count: 1,
    insight: { kind: "unknown", area: "government", main_idea: { es: title } },
  };
});

const newThread = (n = 1) => ({
  latest_message_id: "nuevo-" + n,
  subject: n === 1
    ? "CUPO CASI LLENO - 14a CERTIFICACIÓN INTERNACIONAL EN INTEGRACIÓN SENSORIAL AYRES® 2027"
    : "Segundo aviso sobre la reunión extraordinaria del comité de certificación",
  summary: "Información de la certificación.",
  sender: n === 1
    ? '"Integración Sensorial <integracionsensorialmx@hotmail.com>"'
    : "María Fernanda López <maria@example.test>",
  latest_received_at: iso(1000 + n),
  triage_category: null,
  insight: {
    kind: "unknown", area: "other",
    main_idea: {
      es: n === 1
        ? "Un remitente te escribió sobre «CUPO CASI LLENO - 14a CERTIFICACIÓN INTERNACIONAL EN INTEGRACIÓN SENSORIAL AYRES® 2027»."
        : "Un remitente te escribió sobre «Segundo aviso sobre la reunión extraordinaria del comité de certificación».",
    },
  },
});

const download = {
  status: "ok", guided_import_enabled: true, provider: "yahoo", email: "usuario@correo.example",
  needs_initial_import: true, initial_import_complete: false, phase: "downloading", job_status: "running",
  download_phase: "running",
  active: { id: "j", status: "running", metadata: {} }, latest: { id: "j", status: "running" },
  failure: null, resumable: false, last_error: null, message: "",
  progress: { expected: 10000, total: 10000, processed_total: 1400, stored: 1400, found: 1400, processed: 1400, downloaded: 1400, classified: 1000, created_cases: 20, categories: {} },
};

const browsers = new Map();
async function launch(engine) {
  if (!browsers.has(engine)) {
    browsers.set(engine, (async () => {
      if (engine === "edge") {
        try { return { browser: await pw.chromium.launch({ channel: "msedge", headless: true }), name: "edge" }; }
        catch { return { browser: await pw.chromium.launch({ headless: true }), name: "chromium (Edge no disponible)" }; }
      }
      return { browser: await pw[engine].launch({ headless: true }), name: engine };
    })());
  }
  return browsers.get(engine);
}

async function measure(page, d) {
  return page.evaluate((d) => {
    const issues = [];
    const visible = (el) => {
      if (!el) return false;
      const cs = getComputedStyle(el);
      const r = el.getBoundingClientRect();
      return cs.display !== "none" && cs.visibility !== "hidden" && Number(cs.opacity) > 0 && r.width > 0 && r.height > 0;
    };
    const name = (el) => el.getAttribute("data-testid") || el.className.toString().split(" ").slice(0, 2).join(".");
    const overlap = (a, b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 &&
      Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1;
    const noticeSelector = ".nx .flash, .nx .caption-bar, .nx .sync-toast, .nx-external-notice, .dx-passkey-prompt, .nx .pwa-banner, .nx .preview-pill";
    const notices = [...document.querySelectorAll(noticeSelector)].filter(visible);
    const downloads = [...document.querySelectorAll(".hms-import-pill-group, .hms-import-status-panel:not(.is-minimized)")].filter(visible);
    const assistants = [...document.querySelectorAll(".nx .bot-dock, .nx .nexto-restore")].filter(visible);
    const nav = [...document.querySelectorAll(".nx .tabbar")].find(visible);
    const safe = d.safe || { top: 0, bottom: 0, side: 0 };
    if (notices.length > 1) issues.push("más de un aviso visible: " + notices.map(name).join(", "));
    const floating = [...notices, ...downloads, ...assistants];
    for (const el of floating) {
      const r = el.getBoundingClientRect();
      if (r.left < safe.side - 1 || r.right > innerWidth - safe.side + 1 || r.top < safe.top - 1 || r.bottom > innerHeight - safe.bottom + 1) {
        issues.push(name(el) + " fuera de la zona segura " + [r.left, r.top, r.right, r.bottom].map(Math.round).join(","));
      }
      if (nav && overlap(r, nav.getBoundingClientRect())) issues.push(name(el) + " tapa la navegación inferior");
    }
    for (let i = 0; i < floating.length; i++) {
      for (let j = i + 1; j < floating.length; j++) {
        if (overlap(floating[i].getBoundingClientRect(), floating[j].getBoundingClientRect())) {
          issues.push("traslape " + name(floating[i]) + " / " + name(floating[j]));
        }
      }
    }
    for (const el of notices) {
      const r = el.getBoundingClientRect();
      if (r.width < Math.min(300, innerWidth - 2 * safe.side - 24) - 1 && innerWidth <= 960) {
        issues.push("aviso demasiado estrecho: " + name(el) + " " + Math.round(r.width));
      }
      if (innerWidth <= 960 && r.width < innerWidth - 2 * safe.side - 26) {
        issues.push("el aviso no ocupa el ancho disponible: " + Math.round(r.width));
      }
      const close = [...el.querySelectorAll("button")].find((b) => b.matches(".dx-notice-close, [data-dx-close], .x"));
      if (!close || !visible(close)) issues.push("aviso sin botón de cerrar: " + name(el));
      else {
        const c = close.getBoundingClientRect();
        if (c.width < 43.5 || c.height < 43.5) issues.push("cerrar demasiado pequeño: " + name(el) + " " + Math.round(c.width) + "x" + Math.round(c.height));
        if (!(close.getAttribute("aria-label") || close.textContent || "").trim()) issues.push("cerrar sin nombre accesible");
      }
      const texts = el.querySelectorAll(":scope > span:not(.pwa-banner-ic), .dx-apple-sync-body > span");
      for (const t of texts) {
        const cs = getComputedStyle(t);
        const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.3;
        if (t.getBoundingClientRect().height > lh * 2 + 3) issues.push("aviso de más de dos líneas: " + name(el));
      }
    }
    for (const pill of document.querySelectorAll(".hms-import-pill-group")) {
      if (!visible(pill)) continue;
      const buttons = [...pill.querySelectorAll("button")];
      if (buttons.length !== 2) issues.push("la cápsula debe conservar abrir y cerrar");
      else {
        const a = buttons[0].getBoundingClientRect(), b = buttons[1].getBoundingClientRect();
        if (Math.abs(a.right - b.left) > 1.5) issues.push("el cierre está separado de la cápsula");
        for (const button of buttons) {
          const r = button.getBoundingClientRect();
          if (r.width < 43.5 || r.height < 43.5) issues.push("botón pequeño en la cápsula");
        }
      }
    }
    if (document.documentElement.scrollWidth > innerWidth + 1) issues.push("desbordamiento horizontal");
    return [...new Set(issues)];
  }, d);
}

async function bottomCheck(page) {
  await page.evaluate(() => {
    const main = document.querySelector(".nx .main");
    if (main) main.scrollTop = main.scrollHeight;
  });
  await page.waitForTimeout(120);
  return page.evaluate(() => {
    const main = document.querySelector(".nx .main");
    if (!main) return ["no existe el contenido principal"];
    const floating = [...document.querySelectorAll('.hms-import-pill-group, .hms-import-status-panel:not(.is-minimized), [data-dx-floating="active"]')]
      .filter((el) => getComputedStyle(el).display !== "none");
    if (!floating.length) return [];
    const top = Math.min(...floating.map((el) => el.getBoundingClientRect().top));
    const children = [...main.children].filter((el) => el.getBoundingClientRect().height > 0 && getComputedStyle(el).position !== "fixed");
    const last = children[children.length - 1];
    if (!last) return ["contenido principal vacío"];
    const bottom = last.getBoundingClientRect().bottom;
    return bottom > top + 1 ? ["el final del contenido queda oculto: " + Math.round(bottom) + " > " + Math.round(top)] : [];
  });
}

const results = [];

async function run(d, scenario) {
  const { browser, name: engine } = await launch(d.engine);
  const opts = {
    viewport: { width: d.w, height: d.h },
    locale: "es-MX",
    hasTouch: Boolean(d.touch),
    reducedMotion: "reduce",
    colorScheme: "dark",
  };
  if (d.ua) opts.userAgent = d.ua;
  if (d.mobile || (d.touch && d.engine === "webkit")) opts.isMobile = true;
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage();
  page.setDefaultTimeout(8000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const threads = [];
  let currentStep = scenario;
  const scenarioResults = [];

  try {
    const installKey = "donexto.pwa.install.dismissed.v1";
    await page.addInitScript(({ scenario, installKey }) => {
      const prefs = {
        theme: "nucleo", visualAlerts: true, flash: true, captions: false, soundEnabled: false, vibrate: false,
        readAloud: false, guide: scenario === "nexto", guideOptIn: scenario === "nexto",
        pushOnboardingCompletedAt: new Date().toISOString(), top10SeenAt: new Date().toISOString(),
        alertRules: [{ id: "all", enabled: true, kind: "subject", value: "" }],
      };
      // La regla debe tener un valor; se ajusta abajo para cualquier asunto de prueba.
      prefs.alertRules = [
        { id: "a", enabled: true, kind: "subject", value: "CUPO CASI LLENO" },
        { id: "b", enabled: true, kind: "subject", value: "Segundo aviso" },
      ];
      // Los avisos visuales requieren sonido habilitado en la app; se usa volumen mínimo.
      prefs.soundEnabled = true;
      prefs.volume = 0;
      localStorage.setItem("donexto.nucleo.v1:e2e-floating", JSON.stringify(prefs));
      if (scenario !== "instalacion") localStorage.setItem(installKey, String(Date.now()));
      if (scenario !== "ampliada") sessionStorage.setItem("donexto.importPanel.minimized", "1");
      else sessionStorage.removeItem("donexto.importPanel.minimized");
    }, { scenario, installKey });

    await ctx.route("**/*", async (route) => {
      const req = route.request();
      const url = new URL(req.url());
      const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
      if (url.pathname.startsWith("/api/") || url.pathname.endsWith("/auth/login/features") || url.pathname.endsWith("/identity/passkey/status")) {
        const p = url.pathname;
        if (p.endsWith("/auth/login/features")) return json({ persistent_installed: true, passkey: true });
        if (p.endsWith("/import/status")) return json(download);
        if (p.endsWith("/import/inventory") || p.endsWith("/import/preview")) return json({ unavailable: true });
        if (p === "/api/hms/cases") return json({ cases, total: cases.length });
        if (p === "/api/hms/messages/threads") return json({ conversations: threads, total: threads.length });
        if (p === "/api/hms/preferences") return json({ preferences: null });
        if (p.endsWith("/identity/passkey/status")) return json({ enabled: true, has_passkey: false });
        if (p === "/api/hms/cases/agenda" || p.includes("agenda")) return json({ events: [], items: [], agenda: [] });
        return json({});
      }
      if (url.origin === origin) return route.continue();
      return route.abort();
    });

    await page.goto(origin + "/");
    await page.locator(".nx .main").waitFor();
    await page.getByText("Angelica Hernandez Belmont te escribió", { exact: false }).first().waitFor();

    if (d.safe) {
      await page.addStyleTag({ content: ".dx-safe-probe{padding:" + d.safe.top + "px " + d.safe.side + "px " + d.safe.bottom + "px " + d.safe.side + "px !important}" });
      await page.evaluate(() => window.dispatchEvent(new Event("resize")));
    }

    const settle = async () => { await page.waitForTimeout(180); };
    const capture = async (state, extra = []) => {
      currentStep = state;
      await settle();
      const failures = [...await measure(page, d), ...extra];
      const shot = join(out, d.id + "__" + state + ".png");
      await page.screenshot({ path: shot });
      scenarioResults.push({ device: d.id, name: d.name, viewport: d.w + "×" + d.h, engine, state, ok: failures.length === 0, failures, shot });
    };
    const call = (fn, arg) => page.evaluate(({ fn, arg }) => window.floatingTest[fn](arg), { fn, arg });
    const closeActive = async () => {
      const active = page.locator('[data-dx-floating="active"]');
      if (await active.count()) {
        await active.locator(".dx-notice-close, [data-dx-close], button.x").first().click();
        await settle();
      }
    };

    if (scenario === "ampliada") {
      await page.locator(".hms-import-status-panel:not(.is-minimized)").waitFor();
      await call("notice", "No pudimos traer correo nuevo por ahora. Tu información anterior está a salvo y puedes volver a intentarlo en unos minutos.");
      await page.locator('[data-dx-floating="active"]').waitFor();
      await capture("ampliada");
      const bottom = await bottomCheck(page);
      const last = scenarioResults[scenarioResults.length - 1];
      if (bottom.length) { last.failures.push(...bottom); last.ok = false; }
    } else if (scenario === "instalacion") {
      await page.getByTestId("import-status-minimized").waitFor();
      if (/Chrome|Edg/.test(d.ua || "")) {
        await page.evaluate(() => {
          const event = new Event("beforeinstallprompt", { cancelable: true });
          Object.assign(event, { prompt: async () => {}, userChoice: Promise.resolve({ outcome: "dismissed" }) });
          window.dispatchEvent(event);
        });
      }
      await page.getByTestId("pwa-install-banner").waitFor();
      await capture("instalacion", await bottomCheck(page));
    } else if (scenario === "nexto") {
      await page.getByTestId("import-status-minimized").waitFor();
      await page.locator(".nx .bot-dock").waitFor();
      await page.evaluate(() => {
        const data = { type: "donexto-alert", title: "María Fernanda López te escribió sobre «Reunión extraordinaria del comité de certificación»." };
        navigator.serviceWorker.dispatchEvent(new MessageEvent("message", { data }));
      });
      await page.locator('.flash[data-dx-floating="active"]').waitFor();
      await capture("nexto", await bottomCheck(page));
    } else if (scenario === "otros") {
      await page.getByTestId("import-status-minimized").waitFor();
      await call("reauth", true);
      await page.locator('.nx-reauth[data-dx-floating="active"]').waitFor();
      await capture("reconectar");
      await closeActive();

      await call("sync", { phase: "error", reason: "auth" });
      await page.locator('[data-testid="mail-sync-toast"][data-dx-floating="active"]').waitFor();
      await capture("sincronizacion");
      await closeActive();

      // Cápsula minimizada del asistente.
      await page.getByTestId("import-status-minimized-close").click();
      await call("wizard", true);
      await page.getByTestId("guided-import-minimized").waitFor();
      await call("notice", "Tu correo está conectado. Donexto seguirá revisando los mensajes nuevos automáticamente.");
      await page.locator('.nx-external-notice[data-dx-floating="active"]').waitFor();
      await capture("asistente-minimizado", await bottomCheck(page));

      await closeActive();
      await page.evaluate(() => {
        window.PublicKeyCredential = window.PublicKeyCredential || function PublicKeyCredential() {};
        if (!navigator.credentials) Object.defineProperty(navigator, "credentials", { configurable: true, value: { create() {}, get() {} } });
        window.floatingTest.passkey(true);
      });
      await page.locator('.dx-passkey-prompt[data-dx-floating="active"]').waitFor();
      await page.evaluate(() => { document.querySelector(".nx .main").scrollTop = 0; });
      await capture("passkey", await bottomCheck(page));

      await page.goto(origin + "/offline");
      currentStep = "sin-conexion";
      const offlineIssues = await page.evaluate(() => {
        const issues = [];
        const main = document.querySelector("main");
        if (!main) return ["falta la página sin conexión"];
        const r = main.getBoundingClientRect();
        if (document.documentElement.scrollWidth > innerWidth + 1) issues.push("sin conexión: desbordamiento horizontal");
        if (r.left < 0 || r.right > innerWidth + 1) issues.push("sin conexión: contenido fuera de pantalla");
        return issues;
      });
      const offlineShot = join(out, d.id + "__sin-conexion.png");
      await page.screenshot({ path: offlineShot });
      scenarioResults.push({ device: d.id, name: d.name, viewport: d.w + "×" + d.h, engine, state: "sin-conexion", ok: !offlineIssues.length, failures: offlineIssues, shot: offlineShot });
    } else {
      await page.getByTestId("import-status-minimized").waitFor();
      threads.push(newThread(1));
      await page.evaluate(() => window.dispatchEvent(new Event("hms:data-changed")));
      await page.locator('.flash[data-dx-floating="active"]').waitFor();
      const text = await page.locator('.flash[data-dx-floating="active"]').innerText();
      const initial = [];
      if (!text.includes("Integración Sensorial")) initial.push("no muestra el remitente conocido: " + text);
      if (text.includes("Un remitente")) initial.push("muestra «Un remitente»");

      // Otros avisos simultáneos: deben esperar su turno.
      await call("notice", "Aviso de conexión en espera: tu correo sigue conectado.");
      await page.locator('.nx-external-notice[data-dx-floating="queued"]').waitFor({ state: "attached" });
      await call("sync", { phase: "done", inserted: 3 });
      await page.locator('[data-testid="mail-sync-toast"][data-dx-floating="queued"]').waitFor({ state: "attached" });
      const count = await page.locator(".nx .main").getByRole("button", { name: "Hecho", exact: true }).count();
      if (count < 10) initial.push("la pantalla Hoy no muestra una lista realista de casos: " + count);
      if (d.zoom) await zoom(page);
      await capture("aviso", initial);

      await capture("final", await bottomCheck(page));

      await closeActive();
      const second = await page.locator('[data-dx-floating="active"]').getAttribute("class").catch(() => "");
      const queueIssues = [];
      if (!second || !second.includes("nx-external-notice")) queueIssues.push("no apareció el segundo aviso en orden: " + second);
      await capture("siguiente", queueIssues);
      await closeActive();
      const third = page.getByTestId("mail-sync-toast");
      if (!(await third.isVisible())) {
        const last = scenarioResults[scenarioResults.length - 1];
        last.ok = false; last.failures.push("no apareció el tercer aviso");
      }
      await closeActive();

      // Teclado: el foco recorre abrir y cerrar dentro de la misma cápsula.
      const pill = page.getByTestId("import-status-minimized");
      await pill.focus();
      await page.keyboard.press("Enter");
      await page.getByTestId("import-status-panel").waitFor();
      await page.getByTestId("import-status-minimize").click();
      await pill.focus();
      await page.keyboard.press("Tab");
      let focused = await page.evaluate(() => document.activeElement?.getAttribute("data-testid"));
      if (focused !== "import-status-minimized-close") {
        // Safari puede omitir botones con Tab; Option+Tab los incluye.
        await pill.focus();
        await page.keyboard.press("Alt+Tab");
        focused = await page.evaluate(() => document.activeElement?.getAttribute("data-testid"));
      }
      if (d.engine !== "webkit" && focused !== "import-status-minimized-close") {
        const last = scenarioResults[scenarioResults.length - 1];
        last.ok = false; last.failures.push("Tab no llega al cierre de la cápsula: " + focused);
      }
    }
  } catch (error) {
    const shot = join(out, d.id + "__" + currentStep + "-error.png");
    await page.screenshot({ path: shot }).catch(() => {});
    scenarioResults.push({
      device: d.id, name: d.name, viewport: d.w + "×" + d.h, engine, state: currentStep, ok: false,
      failures: [String(error.message || error).split("\n").slice(0, 3).join(" ")], shot,
    });
  }
  if (errors.length) {
    if (!scenarioResults.length) scenarioResults.push({ device: d.id, name: d.name, viewport: d.w + "×" + d.h, engine, state: scenario, ok: false, failures: [], shot: "" });
    const last = scenarioResults[scenarioResults.length - 1];
    last.ok = false;
    last.failures.push("errores de página: " + [...new Set(errors)].join(" | "));
  }
  for (const r of scenarioResults) console.log((r.ok ? "PASS " : "FAIL ") + r.device + " " + r.state + (r.failures.length ? " :: " + r.failures.join(" ; ") : ""));
  results.push(...scenarioResults);
  await ctx.close();
}

async function zoom(page) {
  await page.evaluate(() => {
    const els = [...document.querySelectorAll("body *")];
    const sizes = els.map((el) => parseFloat(getComputedStyle(el).fontSize));
    els.forEach((el, i) => el.style.setProperty("font-size", sizes[i] * 2 + "px", "important"));
    window.dispatchEvent(new Event("resize"));
  });
  await page.waitForTimeout(200);
}

async function autoDismiss() {
  const d = { id: "cierre-automatico", name: "Cierre automático", engine: "chromium", w: 390, h: 844 };
  const { browser } = await launch("chromium");
  const ctx = await browser.newContext({ viewport: { width: d.w, height: d.h }, locale: "es-MX" });
  const page = await ctx.newPage();
  const failures = [];
  try {
    await ctx.route("**/*", async (route) => {
      const url = new URL(route.request().url());
      if (url.pathname.startsWith("/api/")) {
        let body = {};
        if (url.pathname.endsWith("/import/status")) body = download;
        if (url.pathname === "/api/hms/preferences") body = { preferences: null };
        if (url.pathname === "/api/hms/cases") body = { cases, total: cases.length };
        if (url.pathname === "/api/hms/messages/threads") body = { conversations: [], total: 0 };
        if (url.pathname.endsWith("/import/inventory") || url.pathname.endsWith("/import/preview")) body = { unavailable: true };
        if (url.pathname.includes("agenda")) body = { events: [], items: [], agenda: [] };
        return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
      }
      if (url.origin === origin) return route.continue();
      return route.abort();
    });
    await page.addInitScript(() => {
      localStorage.setItem("donexto.nucleo.v1:e2e-floating", JSON.stringify({
        pushOnboardingCompletedAt: new Date().toISOString(), top10SeenAt: new Date().toISOString(),
      }));
      localStorage.setItem("donexto.pwa.install.dismissed.v1", String(Date.now()));
      sessionStorage.setItem("donexto.importPanel.minimized", "1");
    });
    await page.goto(origin + "/");
    await page.locator(".nx .main").waitFor();
    await page.waitForFunction(() => Boolean(window.floatingTest));
    await page.mouse.move(1, 1);
    await page.evaluate(() => {
      window.floatingTest.notice("Primer aviso que se cierra solo.");
      window.floatingTest.sync({ phase: "done", inserted: 2, createdCases: 0 });
    });
    await page.locator('[data-dx-floating="active"]').first().waitFor();
    await page.waitForTimeout(200);
    const first = await page.locator('[data-dx-floating="active"]').innerText();
    const firstClass = await page.locator('[data-dx-floating="active"]').getAttribute("class");
    await page.waitForTimeout(7000);
    const second = page.locator('[data-dx-floating="active"]');
    const secondClass = await second.count() ? await second.getAttribute("class") : null;
    if (!secondClass || secondClass === firstClass) failures.push("el segundo aviso no apareció después del cierre automático del primero: " + first);
    else {
      await page.waitForTimeout(7000);
      if (await page.locator('[data-dx-floating="active"]').count()) failures.push("el segundo aviso no se cerró solo");
    }
  } catch (e) {
    failures.push(String(e.message || e));

  }
  const result = { device: d.id, name: d.name, viewport: d.w + "×" + d.h, engine: "chromium", state: "cierre-automatico", ok: !failures.length, failures, shot: "" };
  results.push(result);
  console.log((result.ok ? "PASS " : "FAIL ") + d.id + (failures.length ? " :: " + failures.join(" ; ") : ""));
  await ctx.close();
}

const scenarios = process.env.FLOATING_SCENARIOS ? process.env.FLOATING_SCENARIOS.split(",") : ["principal", "nexto", "instalacion", "otros", "ampliada"];
const jobs = [];
for (const d of devices) for (const scenario of scenarios) jobs.push({ d, scenario });
let index = 0;
const concurrency = Number(process.env.DEVICE_CONCURRENCY || 4);
const auto = process.env.FLOATING_SKIP_AUTO === "1" ? Promise.resolve() : autoDismiss();
await Promise.all(Array.from({ length: concurrency }, async () => {
  while (index < jobs.length) {
    const job = jobs[index++];
    await run(job.d, job.scenario);
  }
}));
await auto;
for (const p of browsers.values()) await (await p).browser.close();
server.close();
writeFileSync(join(out, "resultados.json"), JSON.stringify(results, null, 2));
const failed = results.filter((r) => !r.ok).length;
console.log("FLOATING devices=" + devices.length + " total=" + results.length + " failed=" + failed);
process.exit(failed ? 1 : 0);
