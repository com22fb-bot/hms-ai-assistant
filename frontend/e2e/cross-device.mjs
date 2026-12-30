// Dos dispositivos independientes de la misma cuenta y un equipo lento.
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const pw = await import(process.env.PLAYWRIGHT_CORE || "playwright-core");
const here = dirname(fileURLToPath(import.meta.url));
const dist = join(here, "dist");
const server = createServer((req, res) => {
  const url = new URL(req.url, "http://localhost");
  const file = url.pathname === "/" ? "index.html" : url.pathname.slice(1);
  try {
    const body = readFileSync(join(dist, file === "harness.css" ? "devices.css" : file));
    res.writeHead(200, { "content-type": file.endsWith(".js") ? "text/javascript" : file.endsWith(".css") ? "text/css" : "text/html" });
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
  failure: { reason: "error_rate_exceeded", reconnect_required: false, resumable: true, message: "x" },
  progress: { expected: 100, found: 40, processed: 40, downloaded: 40, classified: 0, created_cases: 0, without_case: 0, errors: 0, download_percent: 40, categories: {} },
};
const running = { ...paused, phase: "downloading", job_status: "running", active: { id: "j", status: "running" }, failure: null, resumable: false };
const cancelled = { ...paused, phase: "initial_review", job_status: "cancelled", resumable: false, failure: null, latest: { id: "j", status: "cancelled" } };

let state = paused;
let starts = 0;
let delayMs = 0;
const browser = await pw.chromium.launch({ headless: true, args: ["--no-sandbox"], ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}) });
let passed = 0;

async function device(context, panel = false) {
  const ctx = context || await browser.newContext({ viewport: { width: 412, height: 915 }, locale: "es-MX" });
  const page = await ctx.newPage();
  page.setDefaultTimeout(15000);
  await page.route("**/api/hms/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    const json = (body) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
    if (delayMs) await new Promise((r) => setTimeout(r, delayMs));
    if (path.endsWith("/import/status")) return json(state);
    if (path.endsWith("/import/start")) {
      starts += 1;
      state = running;
      return json({ status: "ok", job: { id: "j", status: "queued", resumed: true } });
    }
    if (path.endsWith("/import/cancel")) {
      state = cancelled;
      return json({ status: "ok", cancelled_jobs: ["j"] });
    }
    if (path.endsWith("/import/inventory")) return json({ unavailable: true });
    if (path.endsWith("/import/preview")) return json({ unavailable: true });
    return json({});
  });
  return { ctx, page, url: origin + "/?devices=1" + (panel ? "&panel=1" : "") };
}
function ok(name) { passed += 1; console.log("PASS " + name); }

try {
  const a = await device();
  const b = await device();
  await a.page.clock.install();
  await a.page.goto(a.url);
  await b.page.goto(b.url);
  await a.page.getByRole("button", { name: "Reanudar descarga" }).waitFor();
  await b.page.getByRole("button", { name: "Reanudar descarga" }).waitFor();
  ok("dos dispositivos muestran la misma descarga pausada");

  const tab = await device(b.ctx, true);
  const initialTabStatus = tab.page.waitForResponse((res) => new URL(res.url()).pathname.endsWith("/import/status"));
  await tab.page.goto(tab.url);
  await initialTabStatus;
  await tab.page.waitForTimeout(100);

  await b.page.getByRole("button", { name: "Reanudar descarga" }).click();
  await b.page.getByTestId("wizard-closed").waitFor();
  assert.equal(starts, 1);

  await tab.page.getByTestId("import-status-panel").waitFor({ timeout: 4000 });
  ok("otra pestaña del mismo navegador refleja la reanudación al instante");

  await a.page.clock.runFor(5100);
  await a.page.locator('.hms-import-modal [data-testid="import-installer-count"]').waitFor();
  assert.match(await a.page.locator('.hms-import-modal [data-testid="import-installer-count"]').innerText(), /40/);
  assert.equal(await a.page.getByRole("button", { name: "Reanudar descarga" }).count(), 0);
  ok("el otro dispositivo muestra el avance sin volver a enviar una solicitud");

  state = { ...running, progress: { ...running.progress, found: 70, processed: 70, downloaded: 70, download_percent: 70 } };
  await a.page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await a.page.waitForFunction(() => document.querySelector('.hms-import-modal [data-testid="import-installer-count"]')?.textContent?.includes("70"));
  ok("al volver a la ventana se lee el avance actual del servidor");

  state = paused;
  await a.page.clock.runFor(5100);
  await a.page.getByRole("button", { name: "Reanudar descarga" }).waitFor();
  ok("una pausa en el servidor se refleja en el otro dispositivo");

  state = cancelled;
  await a.page.clock.runFor(5100);
  await a.page.getByRole("button", { name: "Reanudar descarga" }).waitFor({ state: "hidden" });
  assert.equal(starts, 1);
  ok("una detención en el servidor se refleja sin solicitudes duplicadas");

  const text = await a.page.locator("body").innerText();
  assert.doesNotMatch(text, /watchdog_error_rate_exceeded|provider_throttled/);

  await a.ctx.close(); await b.ctx.close();

  // Equipo de gama baja: CPU 4 veces más lenta y conexión demorada.
  state = paused;
  delayMs = 1500;
  const slow = await device();
  const cdp = await slow.ctx.newCDPSession(slow.page);
  await cdp.send("Emulation.setCPUThrottlingRate", { rate: 4 });
  await cdp.send("Network.enable");
  await cdp.send("Network.emulateNetworkConditions", {
    offline: false, latency: 400, downloadThroughput: 500 * 1024 / 8, uploadThroughput: 500 * 1024 / 8,
  });
  await slow.page.goto(slow.url, { waitUntil: "domcontentloaded", timeout: 60000 });
  const resume = slow.page.getByRole("button", { name: "Reanudar descarga" });
  await resume.waitFor({ timeout: 60000 });
  const before = starts;
  await resume.click();
  await slow.page.getByTestId("wizard-closed").waitFor({ timeout: 30000 });
  assert.equal(starts, before + 1);
  ok("equipo lento: CPU 4x y red lenta; Reanudar envía una sola solicitud y termina");
  await slow.ctx.close();
  console.log("CROSS-DEVICE total=" + passed + " failed=0");
} catch (error) {
  console.error(error);
  process.exitCode = 1;
} finally {
  await browser.close();
  server.close();
}
