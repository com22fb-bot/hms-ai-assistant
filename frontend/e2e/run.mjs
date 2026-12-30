// E2E en navegador real (Chrome headless, viewport Android) contra una API simulada.
// Ejecutar: node e2e/run.mjs   (requiere el bundle: ver e2e/build.sh)
const { chromium } = await import(process.env.PLAYWRIGHT_CORE || "playwright-core");
const launchOptions = { headless: true, args: ["--no-sandbox"] };
if (process.env.CHROME_PATH) launchOptions.executablePath = process.env.CHROME_PATH;
import { createServer } from "node:http";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const dist = join(here, "dist");
const server = createServer((req, res) => {
  const file = req.url === "/" || req.url.startsWith("/?") ? "index.html" : req.url.slice(1).split("?")[0];
  try {
    const body = readFileSync(join(dist, file));
    res.writeHead(200, { "content-type": file.endsWith(".js") ? "text/javascript" : file.endsWith(".css") ? "text/css" : "text/html" });
    res.end(body);
  } catch {
    res.writeHead(404); res.end();
  }
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const base = "http://127.0.0.1:" + server.address().port;

const RAW_PAUSED = "watchdog_error_rate_exceeded: la descarga se pausó automáticamente (incidencias 6 de 50 mensajes, 12.0%). Lo ya descargado se conserva; puedes reanudarla para continuar.";
const pausedStatus = {
  status: "ok", guided_import_enabled: true, provider: "yahoo", email: "usuario@correo.example",
  needs_initial_import: true, initial_import_complete: false, phase: "failed", active: null,
  latest: { id: "663fbbb6", status: "paused" }, job_status: "paused", resumable: true,
  failure: { reason: "error_rate_exceeded", reconnect_required: false, resumable: true, message: RAW_PAUSED },
  last_error: "Pausamos la descarga para revisar unas fallas de conexión con tu correo. Lo ya descargado está a salvo.",
  progress: { expected: 19678, found: 1760, downloaded: 83, classified: 80, created_cases: 10, errors: 22, download_percent: 0, classification_percent: 0, categories: {} },
  message: "",
};
const runningStatus = {
  ...pausedStatus, phase: "downloading", job_status: "running", active: { id: "663fbbb6", status: "running" },
  failure: null, resumable: false,
  progress: { ...pausedStatus.progress, found: 3000, downloaded: 2900, expected: 19678, rate_per_min: 600, eta_seconds: 1600 },
};
const inventory = { email: "usuario@correo.example", eligible_messages: 19678, history_days: -1, period_start_local: "2020-01-01", period_end_local: "2026-12-30", breakdown: [], excluded: { drafts: 0, spam: 0, trash: 0 } };

const results = [];
function check(name, ok, detail = "") {
  results.push({ name, ok, detail });
  console.log((ok ? "PASS " : "FAIL ") + name + (detail ? " :: " + detail : ""));
}

const browser = await chromium.launch(launchOptions);

async function open(scenario) {
  const ctx = await browser.newContext({
    viewport: { width: 412, height: 900 }, isMobile: true, hasTouch: true, locale: "es-MX",
    userAgent: "Mozilla/5.0 (Linux; Android 14; SM-S918B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Mobile Safari/537.36 DonextoAndroid/1.0.2",
  });
  const page = await ctx.newPage();
  const calls = { start: 0, status: 0, bodies: [] };
  const state = { status: scenario.initial ?? pausedStatus };
  await page.route("**/api/hms/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", body: typeof body === "string" ? body : JSON.stringify(body) });
    if (url.pathname.endsWith("/import/status")) {
      calls.status += 1;
      return json(typeof state.status === "function" ? state.status() : state.status);
    }
    if (url.pathname.endsWith("/import/inventory")) return json(inventory);
    if (url.pathname.endsWith("/import/preview")) return json({ unavailable: true });
    if (url.pathname.endsWith("/import/start") && req.method() === "POST") {
      calls.start += 1;
      calls.bodies.push(req.postData());
      return scenario.start(route, json, state, calls);
    }
    return json({});
  });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(base + "/");
  return { ctx, page, calls, state, errors };
}

const RAW = /watchdog|error_rate_exceeded|[a-z]+_[a-z]+_[a-z]+/;

// 1. Pantalla exacta de la captura: pausada por el vigilante.
{
  const { ctx, page, calls, errors } = await open({
    start: async (route, json, state) => {
      await new Promise((r) => setTimeout(r, 1500));
      state.status = runningStatus;
      return json({ status: "ok", job: { id: "663fbbb6", status: "queued", resumed: true, reused: false } });
    },
  });
  await page.getByText("La descarga está en pausa.").waitFor({ timeout: 10000 });
  const body = await page.locator("body").innerText();
  check("pausada: no muestra código crudo", !RAW.test(body), body.match(RAW)?.[0] ?? "");
  check("pausada: texto amable", body.includes("Pausamos la descarga para revisar unas fallas de conexión con tu correo. Lo ya descargado está a salvo."));
  check("pausada: no muestra la revisión 'Bajar todo' junto al aviso", !body.includes("Cancelar por ahora") || (await page.getByRole("button", { name: /Bajar todo|Descargar todo/ }).count()) === 0);
  const resume = page.getByRole("button", { name: "Reanudar descarga" });
  check("pausada: botón 'Reanudar descarga'", (await resume.count()) === 1);
  await page.screenshot({ path: join(here, "dist", "paused.png") });
  // triple toque
  // Tres toques seguidos en el mismo instante (doble/triple toque real).
  await resume.evaluate((b) => { b.click(); b.click(); b.click(); });
  await page.waitForTimeout(300);
  const busy = await page.locator("body").innerText();
  check("reanudar: muestra 'Reanudando…' mientras espera", /Reanudando/.test(busy), busy.replace(/\s+/g, " ").slice(0, 300));
  await page.getByTestId("wizard-closed").waitFor({ timeout: 15000 });
  check("reanudar: exactamente un POST /start", calls.start === 1, "starts=" + calls.start);
  await page.getByTestId("import-status-panel").waitFor({ timeout: 10000 });
  const steps = await page.locator("[data-step]").count();
  check("panel Apple: sin lista de pasos", steps === 0, "pasos=" + steps);
  const panelText = await page.getByTestId("import-status-panel").innerText();
  check("panel Apple: una barra, conteo y una línea de estado", (await page.locator('[data-testid="import-status-panel"] [role="progressbar"]').count()) === 1 && / de /.test(panelText) && /Revisando tus correos|Preparando tus correos|Creando tus casos/.test(panelText), panelText.replace(/\s+/g, " ").slice(0, 200));
  check("panel Apple: sin textos técnicos ni listas", !/mensajes\/min|Sin señal|Casos creados|watchdog/.test(panelText));
  check("sin errores de página", errors.length === 0, errors.join(" | "));
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
  check("Android 412px: sin desbordamiento horizontal", !overflow);
  await page.screenshot({ path: join(here, "dist", "running.png") });
  await ctx.close();
}

// 2. Reanudar falla siempre con 500 y el trabajo sigue pausado: termina con mensaje amable, sin spinner infinito.
{
  const { ctx, page, calls } = await open({
    start: async (route, json) => json({ detail: { message: "internal_server_error" } }, 500),
  });
  const resume = page.getByRole("button", { name: "Reanudar descarga" });
  await resume.waitFor({ timeout: 10000 });
  await resume.click();
  await page.waitForFunction(() => !document.body.innerText.includes("Reanudando…"), null, { timeout: 150000 });
  const body = await page.locator("body").innerText();
  check("500 persistente: spinner termina", !body.includes("Reanudando…"));
  check("500 persistente: mensaje amable sin código", !RAW.test(body) && (await resume.count()) === 1, body.match(RAW)?.[0] ?? "");
  check("500 persistente: reintentos acotados", calls.start >= 1 && calls.start <= 4, "starts=" + calls.start);
  await ctx.close();
}

// 3. Backend viejo devuelve la pausada como reutilizada: no se declara iniciada.
{
  const { ctx, page, calls } = await open({
    start: async (route, json) => json({ status: "ok", job: { id: "663fbbb6", status: "paused", reused: true } }),
  });
  const resume = page.getByRole("button", { name: "Reanudar descarga" });
  await resume.waitFor({ timeout: 10000 });
  await resume.click();
  await page.waitForFunction(() => !document.body.innerText.includes("Reanudando…"), null, { timeout: 150000 });
  check("reutilizada pausada: el asistente sigue abierto con Reanudar", (await page.getByTestId("wizard-closed").count()) === 0 && (await resume.count()) === 1);
  check("reutilizada pausada: reintentó la reanudación", calls.start >= 2 && calls.start <= 4, "starts=" + calls.start);
  await ctx.close();
}

// 4. Sin conexión al abrir: no gira sin fin y ofrece volver a consultar.
{
  const ctx = await browser.newContext({ viewport: { width: 360, height: 740 }, isMobile: true, locale: "es-MX" });
  const page = await ctx.newPage();
  await page.route("**/api/hms/**", (route) => route.abort("internetdisconnected"));
  await page.goto(base + "/");
  await page.waitForFunction(() => !document.querySelector(".hms-logistics-loading"), null, { timeout: 60000 });
  const body = await page.locator("body").innerText();
  check("sin conexión: carga termina y hay siguiente paso", /Reintentar|Volver a consultar/.test(body), body.slice(0, 200));
  await ctx.close();
}

// 5. Estado desconocido: pantalla de respaldo con acción clara.
{
  const { ctx, page } = await open({ initial: { status: "ok", phase: "weird_phase", active: null }, start: async (r, json) => json({}) });
  await page.getByTestId("guided-import-fallback").waitFor({ timeout: 10000 });
  const body = await page.locator("body").innerText();
  check("estado desconocido: respaldo con 'Volver a consultar'", body.includes("Volver a consultar") && !body.includes("weird_phase"));
  await ctx.close();
}

await browser.close();
server.close();
const failed = results.filter((r) => !r.ok);
console.log("E2E total=" + results.length + " failed=" + failed.length);
process.exit(failed.length ? 1 : 0);
