// DON-105: capturas del panel de avance por estado y en temas claros.
import { createServer } from "node:http";
import { readFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const pw = await import("playwright-core");
const here = dirname(fileURLToPath(import.meta.url));
const dist = join(here, "dist");
const out = process.env.DEVICE_SHOTS || "/workspace/informes/don105_dispositivos";
mkdirSync(out, { recursive: true });
const server = createServer((req, res) => {
  const url = new URL(req.url, "http://localhost");
  const file = url.pathname === "/" ? "index.html" : url.pathname.slice(1);
  try {
    const body = readFileSync(join(dist, file === "harness.css" ? "devices.css" : file));
    res.writeHead(200, { "content-type": file.endsWith(".js") ? "text/javascript" : file.endsWith(".css") ? "text/css" : "text/html" });
    res.end(body);
  } catch { res.writeHead(404); res.end(); }
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const origin = "http://127.0.0.1:" + server.address().port;
const now = Date.now();
const iso = (ms) => new Date(ms).toISOString();
const base = {
  status: "ok", guided_import_enabled: true, provider: "yahoo", email: "usuario@correo.example",
  needs_initial_import: true, initial_import_complete: false, phase: "downloading", job_status: "running",
  active: { id: "j", status: "running", metadata: {} }, latest: { id: "j", status: "running" },
  heartbeat_at: iso(now - 4000), server_time: iso(now), failure: null, resumable: false,
  progress: { expected: 16969, found: 3000, processed: 3000, downloaded: 2900, classified: 2800, created_cases: 46 },
};
const resumedMeta = { resume_history: [{ messages_found: 1760, messages_inserted: 1700 }, { messages_found: 900, messages_inserted: 880 }] };
const states = {
  "preparando": { ...base, job_status: "queued", progress: { ...base.progress, expected: 16969, found: 0, processed: 0, downloaded: 0 } },
  "revisando": base,
  "reanudada-con-avance-previo": { ...base, active: { id: "j", status: "running", metadata: resumedMeta }, progress: { ...base.progress, expected: 14309, found: 120, processed: 120, downloaded: 110 } },
  "creando-casos": { ...base, phase: "classifying" },
  "proveedor-lento": { ...base, failure: { reason: "provider_throttled" } },
  "sin-senal-corta": { ...base, heartbeat_at: iso(now - 150000) },
  "sin-senal-larga": { ...base, heartbeat_at: iso(now - 11 * 60000) },
};
const devices = [
  { id: "iphone-vertical", engine: "webkit", w: 430, h: 932, mobile: true },
  { id: "android-vertical", engine: "chromium", w: 412, h: 915, mobile: true },
  { id: "windows", engine: "chromium", w: 1366, h: 768 },
];
const themes = ["nucleo", "nucleo-claro", "day"];
let pass = 0, fail = 0;
for (const d of devices) {
  const browser = await pw[d.engine].launch({ headless: true, ...(d.engine === "chromium" ? { args: ["--no-sandbox"] } : {}) });
  for (const [name, status] of Object.entries(states)) {
    for (const theme of themes) {
      if (theme !== "nucleo" && name !== "revisando" && name !== "reanudada-con-avance-previo") continue;
      const ctx = await browser.newContext({ viewport: { width: d.w, height: d.h }, locale: "es-MX", isMobile: Boolean(d.mobile), hasTouch: Boolean(d.mobile) });
      const page = await ctx.newPage();
      await page.route("**/api/hms/**", (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(status) }));
      await page.goto(origin + "/?devices=1&panel=1");
      const panel = page.getByTestId("import-status-panel");
      await panel.waitFor();
      await page.evaluate((t) => document.querySelectorAll(".nx").forEach((el) => el.setAttribute("data-theme", t)), theme);
      await page.waitForTimeout(400);
      const text = (await panel.innerText()).replace(/\s+/g, " ");
      const issues = [];
      const expect = {
        "preparando": /Preparando tus correos/,
        "revisando": /3,000 de 16,969.*Revisando tus correos/,
        "reanudada-con-avance-previo": /2,780 de 16,969/,
        "creando-casos": /Creando tus casos/,
        "proveedor-lento": /Yahoo va lento; seguimos en un momento/,
        "sin-senal-corta": /Revisando tus correos/,
        "sin-senal-larga": /Tardando más de lo normal; ya lo estamos revisando/,
      }[name];
      if (!expect.test(text)) issues.push("texto inesperado");
      if (/Sin señal|mensajes\/min|Casos creados|(^|\s)0 de /.test(text)) issues.push("texto técnico o 0 de N");
      if (name === "preparando" && (await panel.locator(".dx-apple-track.is-indeterminate").count()) !== 1) issues.push("sin barra indeterminada");
      if (name === "sin-senal-corta" && (await panel.locator('[role="alert"]').count()) !== 0) issues.push("aviso de falla visible");
      const shot = join(out, "estado-" + name + "__" + d.id + "__" + theme + ".png");
      await page.screenshot({ path: shot });
      if (issues.length) { fail++; console.log("FAIL", name, d.id, theme, issues.join("; "), text); } else { pass++; console.log("PASS", name, d.id, theme, "::", text); }
      await ctx.close();
    }
  }
  await browser.close();
}
server.close();
console.log("STATES pass=" + pass + " fail=" + fail);
process.exit(fail ? 1 : 0);
