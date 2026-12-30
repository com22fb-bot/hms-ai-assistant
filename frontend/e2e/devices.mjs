// Matriz de dispositivos y motores para el asistente y el panel de descarga.
// Completa: sh e2e/build.sh && DEVICE_SHOTS=/workspace/informes/don102_dispositivos node e2e/devices.mjs
// CI (subconjunto representativo): DEVICE_SUBSET=1 node e2e/devices.mjs
import { createServer } from "node:http";
import { readFileSync, mkdirSync, writeFileSync, existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const pw = await import(process.env.PLAYWRIGHT_CORE || "playwright-core");
const here = dirname(fileURLToPath(import.meta.url));
const require = createRequire(join(here, "devices.mjs"));
let axePath = process.env.AXE_CORE_PATH;
if (!axePath) {
  try { axePath = require.resolve("../node_modules/axe-core/axe.min.js"); }
  catch { axePath = require.resolve("axe-core/axe.min.js"); }
}
const dist = join(here, "dist");
const out = resolve(process.env.DEVICE_SHOTS || join(dist, "devices"));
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

const SAFE_RE = /env\(\s*safe-area-inset-(top|bottom|left|right)\s*(?:,[^()]*(?:\([^()]*\))?[^()]*)?\)/g;

const server = createServer((req, res) => {
  const url = new URL(req.url, "http://localhost");
  let file = url.pathname === "/" ? "index.html" : url.pathname.slice(1);
  try {
    let path = join(dist, file);
    if (file === "hms-import-robot.png") path = join(here, "..", "public", file);
    const referer = new URL(req.headers.referer || req.url, "http://localhost");
    const deviceId = referer.searchParams.get("device");
    const d = devices.find((x) => x.id === deviceId);
    if (file === "harness.css") path = join(dist, "devices.css");
    let body = readFileSync(path);
    if (file.endsWith(".css") && d?.safe) {
      const values = { top: d.safe.top, bottom: d.safe.bottom, left: d.safe.side, right: d.safe.side };
      // Los navegadores de escritorio devuelven 0 en env(): se sustituye por los valores del iPhone/iPad.
      body = Buffer.from(body.toString().replace(SAFE_RE, (_, side) => values[side] + "px"));
    }
    res.writeHead(200, { "content-type": file.endsWith(".js") ? "text/javascript" : file.endsWith(".css") ? "text/css" : file.endsWith(".png") ? "image/png" : "text/html" });
    res.end(body);
  } catch {
    res.writeHead(404); res.end();
  }
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const origin = "http://127.0.0.1:" + server.address().port;

const paused = {
  status: "ok", guided_import_enabled: true, provider: "yahoo", email: "usuario@correo.example",
  needs_initial_import: true, initial_import_complete: false, phase: "failed", active: null,
  latest: { id: "j", status: "paused" }, job_status: "paused", resumable: true,
  failure: { reason: "error_rate_exceeded", reconnect_required: false, resumable: true, message: "watchdog_error_rate_exceeded: la descarga se pausó automáticamente (incidencias 6 de 50 mensajes, 12.0%)." },
  last_error: "watchdog_error_rate_exceeded: detalle técnico",
  progress: { expected: 19678, found: 1760, processed: 1760, downloaded: 83, classified: 80, created_cases: 10, without_case: 3, errors: 2, download_percent: 8, classification_percent: 90, categories: {}, rate_per_min: 600 },
  message: "",
};
const running = {
  ...paused, phase: "downloading", job_status: "running", active: { id: "j", status: "running" }, failure: null, resumable: false, last_error: null,
  progress: { ...paused.progress, found: 3000, processed: 3000, downloaded: 2900 },
};
const provider = {
  ...paused, failure: { reason: "provider_throttled", reconnect_required: false, resumable: true, message: "provider_throttled: detalle técnico" },
  last_error: "provider_throttled: detalle técnico",
};
const completed = {
  ...paused, needs_initial_import: false, initial_import_complete: true, phase: "ready", job_status: "completed",
  progress: { ...paused.progress, found: 19678, processed: 19678, downloaded: 19678, classified: 19678 },
  latest: { id: "j", status: "completed" }, failure: null, resumable: false, last_error: null,
};

const resumed = {
  ...running,
  active: { id: "j", status: "running", metadata: { resume_history: [{ messages_found: 1760, messages_inserted: 1700 }] } },
  progress: { ...running.progress, expected: 14309, found: 120, processed: 120, downloaded: 110, total: 16969, processed_total: 2780, stored: 2660 },
};
const preparing = {
  ...running, job_status: "queued", download_phase: "listing",
  active: { id: "j", status: "queued" },
  progress: { ...running.progress, expected: 0, found: 0, processed: 0, downloaded: 0, total: 0, processed_total: 0 },
};
const creating = { ...running, phase: "classifying" };

const STATES = ["pausada", "descargando", "asistente", "asistente-preparando", "asistente-reanudada", "asistente-casos", "pausada-proveedor", "error", "terminada"];

async function launch(engine) {
  if (engine === "edge") {
    try {
      const b = await pw.chromium.launch({ channel: "msedge", headless: true });
      return { b, actual: "msedge" };
    } catch {
      const x = await launch("chromium");
      return { b: x.b, actual: "chromium (Edge no disponible)" };
    }
  }
  if (engine === "chromium") {
    const opts = { headless: true, args: ["--no-sandbox"] };
    if (process.env.CHROME_PATH) opts.executablePath = process.env.CHROME_PATH;
    return { b: await pw.chromium.launch(opts), actual: "chromium" };
  }
  if (engine === "webkit") return { b: await pw.webkit.launch({ headless: true }), actual: "webkit" };
  return { b: await pw.firefox.launch({ headless: true }), actual: "firefox" };
}

function measure(safe) {
  const issues = [];
  const root = document.querySelector(".hms-import-modal") || document.querySelector(".hms-import-status-panel");
  if (!root) return ["no se encontró la ventana de descarga"];
  const vw = window.innerWidth, vh = window.innerHeight;
  const visible = (el) => {
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    return cs.display !== "none" && cs.visibility !== "hidden" && Number(cs.opacity) > 0 && r.width > 0 && r.height > 0;
  };
  const label = (el) => {
    const text = (el.getAttribute("aria-label") || el.textContent || "").replace(/\s+/g, " ").trim().slice(0, 45);
    return (el.getAttribute("data-testid") || el.getAttribute("data-step") || String(el.className?.baseVal ?? el.className ?? "").split(" ")[0] || el.tagName.toLowerCase()) + (text ? " «" + text + "»" : "");
  };
  const overlap = (a, b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 2 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 2;

  if (document.documentElement.scrollWidth > vw + 1) issues.push("desbordamiento horizontal de la página " + document.documentElement.scrollWidth + ">" + vw);
  if (root.scrollWidth > root.clientWidth + 1) issues.push("desbordamiento horizontal de la ventana " + root.scrollWidth + ">" + root.clientWidth);
  const rr = root.getBoundingClientRect();
  // En pantallas angostas el asistente ocupa toda la pantalla y se desplaza junto con su fondo.
  const pageScroll = root.classList.contains("hms-import-modal") && getComputedStyle(root).overflowY === "visible";
  if (rr.left < -1 || rr.right > vw + 1 || (!pageScroll && (rr.top < -1 || rr.bottom > vh + 1))) {
    issues.push("ventana fuera de la pantalla " + [rr.left, rr.top, rr.right, rr.bottom].map(Math.round).join(","));
  }

  const buttons = [...root.querySelectorAll("button")].filter(visible);
  for (const b of buttons) {
    const r = b.getBoundingClientRect();
    if (r.width < 43.5 || r.height < 43.5) issues.push("área táctil " + Math.round(r.width) + "×" + Math.round(r.height) + " " + label(b));
    if (b.scrollHeight > b.clientHeight + 2 || b.scrollWidth > b.clientWidth + 2) issues.push("texto recortado en botón " + label(b));
  }

  const items = [...root.querySelectorAll("button, h2, .dx-installer-step, .dx-installer-notice, .dx-installer-note, .hms-import-ready > p, .hms-import-status-head > strong, .hms-ready-stats article, .dx-apple-progress > *")].filter(visible);
  for (const el of items) {
    const r = el.getBoundingClientRect();
    if (r.left < rr.left - 1 || r.right > rr.right + 1) issues.push("elemento fuera de la ventana " + label(el));
  }
  for (let i = 0; i < items.length; i++) {
    for (let j = i + 1; j < items.length; j++) {
      const a = items[i], b = items[j];
      if (a.contains(b) || b.contains(a)) continue;
      if (overlap(a.getBoundingClientRect(), b.getBoundingClientRect())) issues.push("traslape " + label(a) + " / " + label(b));
    }
  }

  for (const el of root.querySelectorAll("h2, p, strong, small, span, li, button")) {
    if (!visible(el)) continue;
    const cs = getComputedStyle(el);
    const own = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
    if (!own) continue;
    if ((cs.overflowX === "hidden" || cs.overflowX === "clip" || cs.textOverflow === "ellipsis") && el.scrollWidth > el.clientWidth + 2) issues.push("texto recortado " + label(el));
    if ((cs.overflowY === "hidden" || cs.overflowY === "clip") && el.scrollHeight > el.clientHeight + 2) issues.push("texto recortado vertical " + label(el));
    const range = document.createRange();
    range.selectNodeContents(el);
    for (const rect of range.getClientRects()) {
      if (rect.width > 0 && (rect.left < rr.left - 1 || rect.right > rr.right + 1)) {
        issues.push("texto fuera de la ventana " + label(el));
        break;
      }
    }
  }

  if (root.classList.contains("hms-import-status-panel")) {
    for (const menu of document.querySelectorAll('[data-testid="e2e-sidebar"], [data-testid="e2e-tabbar"]')) {
      if (visible(menu) && overlap(rr, menu.getBoundingClientRect())) {
      const m = menu.getBoundingClientRect();
      issues.push("el panel tapa el menú " + menu.getAttribute("data-testid") + " panel=" + [rr.left, rr.top, rr.right, rr.bottom].map(Math.round) + " menú=" + [m.left, m.top, m.right, m.bottom].map(Math.round));
    }
    }
  } else {
    // Modal: tapa la página, pero el cierre debe quedar arriba y poder tocarse.
    const close = root.querySelector(".hms-import-close");
    if (close) {
      const r = close.getBoundingClientRect();
      const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      if (!hit || !(hit === close || close.contains(hit))) issues.push("la X de cierre queda tapada");
    }
  }

  if (safe) {
    if (!pageScroll) {
      if (rr.top < safe.top - 1 || rr.bottom > vh - safe.bottom + 1 || rr.left < safe.side - 1 || rr.right > vw - safe.side + 1) {
        issues.push("ventana dentro de zona no segura " + [rr.left, rr.top, rr.right, rr.bottom].map(Math.round).join(",") + " seguro=" + JSON.stringify(safe));
      }
    }
    // En móvil a pantalla completa el fondo llega a los bordes, pero el contenido debe quedar en la zona segura.
    const fullscreenControls = [...root.querySelectorAll("button, h2, .hms-import-ready > p, .dx-installer-step, .dx-apple-progress > *")].filter(visible);
    for (const el of fullscreenControls) {
      const r = el.getBoundingClientRect();
      if (r.left < safe.side - 1 || r.right > vw - safe.side + 1) issues.push("contenido bajo zona lateral " + label(el));
      if (el === fullscreenControls[0] || el.classList.contains("hms-import-close")) {
        if (r.top < safe.top - 1) issues.push("contenido bajo la zona superior " + label(el));
      }
    }
    const cs = getComputedStyle(root);
    if (pageScroll && parseFloat(cs.paddingBottom) < safe.bottom) issues.push("sin margen para la zona inferior");
    if (pageScroll && parseFloat(cs.paddingTop) < safe.top) issues.push("sin margen para la zona superior");
  }

  // La ilustración superior es un pseudo-elemento: la X no debe quedar encima de ella.
  const ready = root.querySelector(".hms-import-ready");
  const closeBtn = root.querySelector(".hms-import-close");
  if (ready && closeBtn) {
    const c = closeBtn.getBoundingClientRect();
    const r0 = ready.getBoundingClientRect();
    if (ready.classList.contains("dx-apple-wizard")) {
      for (const child of ready.children) {
        const cr = child.getBoundingClientRect();
        const overlapX = Math.min(c.right, cr.right) - Math.max(c.left, cr.left);
        const overlapY = Math.min(c.bottom, cr.bottom) - Math.max(c.top, cr.top);
        // El contenido está centrado; para el texto se mide la línea real, no todo el ancho del bloque.
        let hit = overlapX > 1 && overlapY > 1;
        if (hit && (child.tagName === "H2" || child.tagName === "P")) {
          const range = document.createRange();
          range.selectNodeContents(child);
          hit = [...range.getClientRects()].some((t) => Math.min(c.right, t.right) - Math.max(c.left, t.left) > 1 && Math.min(c.bottom, t.bottom) - Math.max(c.top, t.top) > 1);
        } else if (hit && child.classList.contains("dx-apple-progress")) {
          hit = [...child.children].some((el) => {
            let rects = [el.getBoundingClientRect()];
            if (el.tagName === "P") { const range = document.createRange(); range.selectNodeContents(el); rects = [...range.getClientRects()]; }
            return rects.some((t) => Math.min(c.right, t.right) - Math.max(c.left, t.left) > 1 && Math.min(c.bottom, t.bottom) - Math.max(c.top, t.top) > 1);
          });
        }
        if (hit) issues.push("la X de cierre se encima al contenido");
      }
      const m = root.getBoundingClientRect();
      const bar = root.querySelector(".dx-apple-track");
      if (bar) {
        const br = bar.getBoundingClientRect();
        if (br.left - m.left < 24 || m.right - br.right < 24) issues.push("la barra está demasiado cerca del borde");
      }
    } else if (c.bottom > r0.top + 2) issues.push("la X de cierre se encima a la ilustración");
  }

  const text = root.innerText || "";
  const raw = text.match(/watchdog|error_rate_exceeded|provider_throttled|weird_phase|\[object Object\]|[a-z]+_[a-z]+/);
  if (raw) issues.push("código crudo " + raw[0]);
  return [...new Set(issues)];
}

async function applyZoom(page) {
  await page.evaluate(() => {
    const els = [...document.querySelectorAll("body, body *")];
    const sizes = els.map((el) => parseFloat(getComputedStyle(el).fontSize));
    els.forEach((el, i) => {
      if (el.dataset.e2eZoom) return;
      el.style.setProperty("font-size", sizes[i] * 2 + "px", "important");
      el.dataset.e2eZoom = "1";
    });
  });
}

const results = [];

async function runState(browser, engineName, d, stateName) {
  const failures = [];
  let ctx;
  const shot = join(out, d.id + "__" + stateName + ".png");
  try {
    const opts = {
      viewport: { width: d.w, height: d.h },
      locale: "es-MX",
      hasTouch: Boolean(d.touch),
      reducedMotion: "no-preference",
    };
    if (d.ua) opts.userAgent = d.ua;
    if (d.mobile && (d.engine === "chromium" || d.engine === "edge")) opts.isMobile = true;
    if (d.touch && d.engine === "webkit") opts.isMobile = true;
    ctx = await browser.newContext(opts);
    const page = await ctx.newPage();
    page.setDefaultTimeout(12000);
    const pageErrors = [];
    page.on("pageerror", (e) => pageErrors.push(e.message));
    let status = { pausada: paused, descargando: running, asistente: running, "asistente-preparando": preparing, "asistente-reanudada": resumed, "asistente-casos": creating, "pausada-proveedor": provider, error: paused, terminada: completed }[stateName];
    let posts = 0;
    await page.route("**/api/hms/**", async (route) => {
      const req = route.request();
      const path = new URL(req.url()).pathname;
      const json = (body, code = 200) => route.fulfill({ status: code, contentType: "application/json", body: JSON.stringify(body) });
      if (path.endsWith("/import/status")) {
        if (stateName === "error") return json({ detail: "internal_server_error" }, 400);
        return json(status);
      }
      if (path.endsWith("/import/start")) {
        posts += 1;
        await new Promise((r) => setTimeout(r, 500));
        status = running;
        return json({ status: "ok", job: { id: "j", status: "queued", resumed: true } });
      }
      if (path.endsWith("/import/inventory")) return json({ unavailable: true });
      if (path.endsWith("/import/preview")) return json({ unavailable: true });
      return json({});
    });
    if (stateName === "descargando") {
      await page.clock.install();
    }
    const query = "?devices=1&device=" + encodeURIComponent(d.id) + (stateName === "descargando" ? "&panel=1" : "");
    await page.goto(origin + "/" + query);

    if (stateName === "pausada" || stateName === "pausada-proveedor") {
      await page.getByRole("button", { name: "Reanudar descarga" }).waitFor();
      const body = await page.locator(".hms-import-modal").innerText();
      if (stateName === "pausada-proveedor" && !body.includes("Yahoo nos pidió ir más despacio")) failures.push("falta texto de pausa del proveedor");
    } else if (stateName === "descargando") {
      // DON-105: panel estilo Apple: una barra, un conteo y una sola línea de estado.
      await page.getByTestId("import-status-panel").waitFor();
      const panel = page.getByTestId("import-status-panel");
      if ((await panel.locator("[data-step]").count()) !== 0) failures.push("el panel todavía muestra la lista de pasos");
      if ((await panel.locator('[role="progressbar"]').count()) !== 1) failures.push("se esperaba una sola barra de progreso");
      const panelText = await panel.innerText();
      if (!/3[,.]?000 de 19[,.]?678/.test(panelText)) failures.push("conteo ausente: " + panelText.replace(/\s+/g, " ").slice(0, 120));
      if (!panelText.includes("Revisando tus correos")) failures.push("falta la línea de estado «Revisando tus correos…»");
      if (/mensajes\/min|Sin señal|Casos creados|watchdog/.test(panelText)) failures.push("el panel muestra datos técnicos o listas");
      if ((await page.locator(".hms-import-backdrop").count()) !== 0) failures.push("hay dos superficies de avance a la vez");
      if ((await panel.getByRole("button", { name: "Pausar" }).count()) !== 1) failures.push("falta el botón discreto «Pausar»");
    } else if (stateName.startsWith("asistente")) {
      await page.getByTestId("guided-import-progress").waitFor();
      const modal = page.locator(".hms-import-modal");
      const text = (await modal.innerText()).replace(/\s+/g, " ");
      const want = {
        asistente: /3,000 de 19,678.*Revisando tus correos…/,
        "asistente-preparando": /Preparando tus correos…/,
        "asistente-reanudada": /2,780 de 16,969.*Revisando tus correos…/,
        "asistente-casos": /3,000 de 19,678.*Creando tus casos…/,
      }[stateName];
      if (!want.test(text)) failures.push("avance inesperado del asistente: " + text.slice(0, 160));
      if ((await modal.locator('[role="progressbar"]').count()) !== 1) failures.push("el asistente no tiene una sola barra de progreso");
      if ((await modal.locator("[data-step], .dx-installer, .hms-live-categories, [role=alert]").count()) !== 0) failures.push("el asistente muestra listas o alertas");
      if (/mensajes\/min|Sin señal|incidencias|Conectando de forma segura|(^|\s)0 de /.test(text)) failures.push("el asistente muestra datos técnicos o 0 de N");
      if (stateName === "asistente-preparando" && (await modal.locator('[role="progressbar"].is-indeterminate').count()) !== 1) failures.push("falta la barra indeterminada");
      await page.waitForTimeout(100);
      if ((await page.getByTestId("import-status-panel").count()) !== 0 || (await page.getByTestId("import-status-minimized").count()) !== 0) failures.push("hay dos superficies de avance a la vez");
    } else if (stateName === "error") {
      await page.getByTestId("guided-import-fallback").waitFor();
    } else {
      const t = await page.locator(".hms-import-ready").waitFor().then(() => page.locator(".hms-import-ready").innerText());
      if (!t || !t.includes("Tu primera descarga ya está completa.") || (await page.locator('.hms-import-ready [role="progressbar"][aria-valuenow="100"]').count()) !== 1) failures.push("no se muestra la descarga terminada");
      if (await page.locator(".hms-ready-stats").count()) failures.push("la descarga terminada muestra varias estadísticas");
    }
    await page.waitForTimeout(150);
    if (d.zoom) await applyZoom(page);

    failures.push(...await page.evaluate(measure, d.safe || null));
    await page.screenshot({ path: shot });

    // Accesibilidad automática (axe-core) dentro de la ventana activa.
    await page.addScriptTag({ path: axePath });
    const a11y = await page.evaluate(async () => {
      const root = document.querySelector(".hms-import-backdrop") || document.querySelector(".hms-import-status-panel");
      const res = await window.axe.run(root, {
        runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"] },
        resultTypes: ["violations"],
      });
      const problems = [];
      const isWizard = root.classList.contains("hms-import-backdrop");
      if (isWizard) {
        if (root.getAttribute("role") !== "dialog" || root.getAttribute("aria-modal") !== "true") problems.push("el asistente no es un diálogo modal");
        const id = root.getAttribute("aria-labelledby");
        if (!id || !document.getElementById(id)?.textContent?.trim()) problems.push("el diálogo no tiene título accesible");
        if (root.querySelectorAll('[id="hms-import-title"]').length !== 1) problems.push("título del diálogo ausente o duplicado");
      } else if (!root.matches("section, [role=region]")) {
        problems.push("el panel de avance no es una región");
      }
      for (const b of root.querySelectorAll("button")) {
        const name = (b.getAttribute("aria-label") || b.textContent || "").trim();
        if (!name) problems.push("botón sin nombre accesible");
        if (b.tabIndex > 0) problems.push("tabindex positivo altera el orden de lectura");
      }
      if (root.classList.contains("hms-import-status-panel") || root.querySelector(".dx-apple-progress")) {
        const live = root.classList.contains("hms-import-status-panel") ? root : (root.querySelector('[data-testid="guided-import-progress"]') || root.querySelector(".dx-apple-wizard"));
        const needsLive = root.classList.contains("hms-import-status-panel") || root.querySelector('[data-testid="guided-import-progress"]');
        if (needsLive && live?.getAttribute("aria-live") !== "polite") problems.push("el panel de avance no anuncia cambios con aria-live");
        const bar = root.querySelector('[role="progressbar"]');
        if (!bar || !bar.getAttribute("aria-label")) problems.push("la barra de progreso no tiene rol o nombre");
        else if (!bar.hasAttribute("aria-valuenow") && !bar.classList.contains("is-indeterminate")) problems.push("la barra de progreso no expone su valor");
      }
      const list = root.querySelector(".dx-installer-steps");
      if (list) {
        if (list.tagName !== "OL" || !list.getAttribute("aria-label")) problems.push("la lista de pasos no tiene rol o nombre");
        const current = list.querySelectorAll('[aria-current="step"]');
        if (current.length !== 1) problems.push("el lector de pantalla no distingue un único paso actual");
        if (!root.querySelector('[data-testid="import-installer-notice"][aria-live="polite"]')) problems.push("los avisos no se anuncian con aria-live");
      }
      return {
        problems,
        violations: res.violations.map((v) => ({
          id: v.id, impact: v.impact,
          nodes: v.nodes.slice(0, 4).map((n) => n.target.join(" ") + " " + (n.any?.[0]?.message || "").replace(/\s+/g, " ").slice(0, 150)),
        })),
      };
    });
    failures.push(...a11y.problems);
    for (const v of a11y.violations) failures.push("axe " + v.id + " (" + v.impact + "): " + v.nodes.join(" | "));

    // Teclado: Tab y Shift+Tab recorren los controles en orden; en escritorio también foco y cursor.
    const desktop = !d.touch;
    const rootSelector = stateName === "descargando" ? ".hms-import-status-panel" : ".hms-import-backdrop";
    const expected = await page.evaluate((sel) => {
      const root = document.querySelector(sel);
      return [...root.querySelectorAll("button, a[href], input, select, textarea")]
        .filter((el) => !el.disabled && el.getClientRects().length && getComputedStyle(el).visibility !== "hidden")
        .map((el, i) => { el.dataset.e2eFocus = String(i); return el.getAttribute("aria-label") || el.textContent.trim(); });
    }, rootSelector);
    if (expected.length) {
      await page.locator(rootSelector + ' [data-e2e-focus="0"]').focus();
      const active = () => page.evaluate(() => document.activeElement?.getAttribute("data-e2e-focus") ?? null);
      for (let i = 1; i < expected.length; i++) {
        await page.keyboard.press("Tab");
        // Safari/WebKit puede requerir Alt+Tab para botones; se comprueba en escritorio con Tab normal.
        if ((await active()) !== String(i)) {
          if (d.engine === "webkit" && !desktop) break;
          failures.push("Tab no avanzó a " + expected[i]);
          await page.locator(rootSelector + ' [data-e2e-focus="' + i + '"]').focus();
        }
      }
      if (desktop) {
        const ring = async () => page.evaluate(() => {
          const el = document.activeElement;
          if (!el || el === document.body) return false;
          const cs = getComputedStyle(el);
          return cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) >= 2;
        });
        if (!(await ring())) {
          await page.keyboard.press("Shift+Tab");
          await page.keyboard.press("Tab");
        }
        if (!(await ring())) failures.push("foco de teclado sin contorno visible");
        if (expected.length > 1) {
          await page.locator(rootSelector + ' [data-e2e-focus="1"]').focus();
          await page.keyboard.press("Shift+Tab");
          if ((await active()) !== "0") failures.push("Shift+Tab no regresó al control anterior");
        }
        const hoverTarget = page.locator(rootSelector + ' [data-e2e-focus="' + (expected.length - 1) + '"]');
        await page.mouse.move(0, 0);
        const style = () => hoverTarget.evaluate((el) => {
          const cs = getComputedStyle(el);
          return [cs.backgroundColor, cs.color, cs.textDecorationLine, cs.outlineStyle, cs.borderColor, cs.filter, cs.boxShadow].join("|");
        });
        await hoverTarget.evaluate((el) => el.blur());
        const before = await style();
        await hoverTarget.hover();
        await page.waitForTimeout(80);
        const after = await style();
        if (before === after) failures.push("el control no muestra estado al pasar el cursor");
        await page.mouse.move(0, 0);
      }
    }

    // Texto al 200 % en todos los dispositivos, después de la captura normal.
    if (!d.zoom && process.env.DEVICE_TEXT_ZOOM !== "0") {
      await page.evaluate(() => { window.scrollTo(0, 0); document.querySelectorAll(".hms-import-modal, .hms-import-backdrop, .hms-import-status-panel").forEach((el) => { el.scrollTop = 0; }); });
      await applyZoom(page);
      const zoomIssues = await page.evaluate(measure, d.safe || null);
      for (const issue of zoomIssues) failures.push("texto 200%: " + issue);
    }

    if (stateName !== "descargando") {
      const spinning = await page.locator(".hms-import-modal .app-spin").count();
      if (spinning) failures.push("quedó un indicador girando");
    }

    if (stateName === "descargando" || stateName === "pausada") {
      // Con movimiento reducido ninguna animación del asistente debe seguir girando.
      await page.emulateMedia({ reducedMotion: "reduce" });
      const moving = await page.evaluate(() => [...document.querySelectorAll(".hms-import-modal .app-spin, .hms-import-status-panel .app-spin, .hms-import-modal *, .hms-import-status-panel *")]
        .filter((el) => {
          const cs = getComputedStyle(el);
          return cs.animationName !== "none" && parseFloat(cs.animationDuration) > 0.01 && cs.animationIterationCount === "infinite";
        }).length);
      if (moving) failures.push("movimiento reducido ignorado: " + moving + " animaciones");
      await page.emulateMedia({ reducedMotion: "no-preference" });
    }

    // Comprobar que el último botón se alcanza desplazando la ventana.
    if (stateName !== "descargando") {
      const last = page.locator(".hms-import-modal .hms-import-actions button").last();
      if (await last.count()) {
        await last.scrollIntoViewIfNeeded();
        const reachable = await last.evaluate((el) => {
          const r = el.getBoundingClientRect();
          const hit = document.elementFromPoint(r.left + r.width / 2, r.top + Math.min(r.height / 2, 20));
          return r.top >= -1 && r.bottom <= innerHeight + 1 && hit && (hit === el || el.contains(hit));
        });
        if (!reachable) failures.push("no se puede alcanzar el botón principal");
      }
    }

    if (stateName === "pausada" || stateName === "pausada-proveedor") {
      if (!d.touch && stateName === "pausada") {
        await page.getByRole("button", { name: "Reanudar descarga" }).focus();
        await page.keyboard.press("Enter");
      } else {
        await page.getByRole("button", { name: "Reanudar descarga" }).click();
      }
      await page.getByTestId("wizard-closed").waitFor();
      if (posts !== 1) failures.push("Reanudar envió " + posts + " solicitudes");
    }
    if (!d.touch && (stateName === "error" || stateName === "terminada")) {
      await page.keyboard.press("Escape");
      try {
        await page.getByTestId("wizard-closed").waitFor({ timeout: 3000 });
      } catch {
        failures.push("Escape no cerró el asistente");
      }
    }
    if (pageErrors.length) failures.push("error de página: " + pageErrors.join(" | ").slice(0, 200));
  } catch (e) {
    failures.push("excepción: " + String(e.message || e).split("\n")[0].slice(0, 250));
  } finally {
    if (ctx) await ctx.close().catch(() => {});
  }
  const unique = [...new Set(failures)];
  results.push({ device: d.id, name: d.name, engine: engineName, viewport: d.w + "x" + d.h, state: stateName, ok: unique.length === 0, failures: unique, shot: existsSync(shot) ? shot : null });
  console.log((unique.length ? "FAIL " : "PASS ") + d.id + " " + stateName + (unique.length ? " :: " + unique.join(" ; ") : ""));
}

const engines = [...new Set(devices.map((d) => d.engine))];
const launched = {};
for (const e of engines) launched[e] = await launch(e);

const jobs = [];
for (const d of devices) for (const s of STATES) jobs.push({ d, s });
let next = 0;
const concurrency = Number(process.env.DEVICE_CONCURRENCY || 4);
await Promise.all(Array.from({ length: concurrency }, async () => {
  while (next < jobs.length) {
    const { d, s } = jobs[next++];
    const l = launched[d.engine];
    await runState(l.b, l.actual, d, s);
  }
}));
for (const l of Object.values(launched)) await l.b.close();
server.close();

results.sort((a, b) => a.device.localeCompare(b.device) || STATES.indexOf(a.state) - STATES.indexOf(b.state));
writeFileSync(join(out, "resultados.json"), JSON.stringify(results, null, 2));
const failed = results.filter((r) => !r.ok).length;
console.log("DEVICES devices=" + devices.length + " total=" + results.length + " failed=" + failed);
process.exit(failed ? 1 : 0);
