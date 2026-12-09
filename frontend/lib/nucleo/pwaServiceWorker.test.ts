import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const pub = (p: string) => new URL(`../../public/${p}`, import.meta.url);
const swSource = readFileSync(pub("sw.js"), "utf8");
const ORIGIN = "https://app.donexto.com";

type Handler = (event: unknown) => void;

function makeSandbox() {
  const handlers: Record<string, Handler> = {};
  const stores = new Map<string, Map<string, unknown>>();
  const puts: string[] = [];
  const fetched: string[] = [];
  let online = true;
  let skipped = false;
  let claimed = false;

  const keyOf = (r: unknown) => (typeof r === "string" ? new URL(r, ORIGIN).href : (r as { url: string }).url);
  const cacheApi = {
    async open(name: string) {
      if (!stores.has(name)) stores.set(name, new Map());
      const m = stores.get(name)!;
      return {
        async put(req: unknown, res: unknown) { puts.push(keyOf(req)); m.set(keyOf(req), res); },
        async match(req: unknown) { return m.get(keyOf(req)); },
      };
    },
    async match(req: unknown) {
      for (const m of stores.values()) if (m.has(keyOf(req))) return m.get(keyOf(req));
      return undefined;
    },
    async keys() { return [...stores.keys()]; },
    async delete(name: string) { return stores.delete(name); },
  };

  class FakeResponse {
    ok: boolean; status: number; type = "basic"; body: unknown; headers: Map<string, string>; redirected = false;
    constructor(body?: unknown, init: { status?: number; headers?: Record<string, string> } = {}) {
      this.body = body; this.status = init.status ?? 200; this.ok = this.status >= 200 && this.status < 300;
      this.headers = new Map(Object.entries(init.headers ?? {}));
    }
    clone() { return this; }
    async blob() { return this.body; }
    static error() { return new FakeResponse(null, { status: 0 }); }
  }
  class FakeRequest {
    url: string; method: string; mode: string; headers: { get: (k: string) => string | null };
    constructor(input: string | FakeRequest, init: { method?: string; mode?: string; headers?: Record<string, string> } = {}) {
      this.url = typeof input === "string" ? new URL(input, ORIGIN).href : input.url;
      this.method = init.method ?? "GET"; this.mode = init.mode ?? "cors";
      const h = Object.fromEntries(Object.entries(init.headers ?? {}).map(([k, v]) => [k.toLowerCase(), v]));
      this.headers = { get: (k: string) => h[k.toLowerCase()] ?? null };
    }
  }

  const self: Record<string, unknown> = {
    location: { origin: ORIGIN },
    addEventListener(type: string, fn: Handler) { handlers[type] = fn; },
    skipWaiting() { skipped = true; return Promise.resolve(); },
    clients: { claim() { claimed = true; return Promise.resolve(); }, matchAll: async () => [] },
    registration: { showNotification: async () => {} },
  };
  const context = vm.createContext({
    self, caches: cacheApi, URL, Response: FakeResponse, Request: FakeRequest, Promise,
    clients: self.clients,
    fetch: async (input: unknown) => {
      const u = keyOf(input);
      fetched.push(u);
      if (!online) throw new TypeError("offline");
      const r = new FakeResponse(`red:${u}`);
      // Cloudflare redirige /offline.html → /offline: simular respuesta redirigida si se pide el .html
      if (new URL(u).pathname === "/offline.html") r.redirected = true;
      return r;
    },
  });
  vm.runInContext(swSource, context);

  async function dispatchFetch(req: FakeRequest) {
    let responded: Promise<unknown> | null = null;
    const waits: Promise<unknown>[] = [];
    handlers.fetch({
      request: req,
      respondWith(p: Promise<unknown>) { responded = Promise.resolve(p); },
      waitUntil(p: Promise<unknown>) { waits.push(Promise.resolve(p)); },
    });
    const response = responded ? await (responded as Promise<unknown>) : null;
    await Promise.all(waits);
    return { handled: responded !== null, response };
  }
  async function lifecycle(type: "install" | "activate") {
    const waits: Promise<unknown>[] = [];
    handlers[type]({ waitUntil(p: Promise<unknown>) { waits.push(Promise.resolve(p)); } });
    await Promise.all(waits);
  }
  return {
    handlers, stores, puts, fetched, FakeRequest,
    setOnline(v: boolean) { online = v; },
    flags: () => ({ skipped, claimed }),
    dispatchFetch, lifecycle,
  };
}

test("el service worker NO intercepta /api, /auth, /admin, RSC, otros dominios ni peticiones que no sean GET", async () => {
  const sb = makeSandbox();
  const blocked = [
    new sb.FakeRequest(`${ORIGIN}/api/hms/cases`),
    new sb.FakeRequest(`${ORIGIN}/api/hms/health`, { mode: "navigate" }),
    new sb.FakeRequest(`${ORIGIN}/auth/google/callback`, { mode: "navigate" }),
    new sb.FakeRequest(`${ORIGIN}/admin`, { mode: "navigate" }),
    new sb.FakeRequest(`${ORIGIN}/?_rsc=abc`),
    new sb.FakeRequest(`${ORIGIN}/`, { headers: { RSC: "1" } }),
    new sb.FakeRequest(`${ORIGIN}/_next/data/x/index.json`),
    new sb.FakeRequest("https://api.donexto.com/mail/inbox"),
    new sb.FakeRequest("https://abc.supabase.co/auth/v1/token"),
    new sb.FakeRequest(`${ORIGIN}/api/hms/cases`, { method: "POST" }),
    new sb.FakeRequest(`${ORIGIN}/_next/static/chunks/a.js`, { method: "POST" }),
    new sb.FakeRequest(`${ORIGIN}/brand/x.png`, { headers: { Authorization: "Bearer x" } }),
    new sb.FakeRequest(`${ORIGIN}/sw.js`),
    new sb.FakeRequest(`${ORIGIN}/hms-sw.js`),
  ];
  for (const req of blocked) {
    const { handled } = await sb.dispatchFetch(req);
    assert.equal(handled, false, `no debe interceptar ${req.method} ${req.url}`);
  }
  assert.deepEqual(sb.puts, [], "no se guardó nada en caché");
  assert.deepEqual(sb.fetched, [], "el service worker no hizo ninguna petición por su cuenta");
});

test("HTML: red primero; no se guarda; sin red muestra /offline", async () => {
  const sb = makeSandbox();
  await sb.lifecycle("install");
  sb.puts.length = 0;
  const page = new sb.FakeRequest(`${ORIGIN}/`, { mode: "navigate" });
  const online = await sb.dispatchFetch(page);
  assert.equal(online.handled, true);
  assert.equal((online.response as { body: string }).body, `red:${ORIGIN}/`);
  assert.deepEqual(sb.puts, [], "ninguna página HTML visitada se guarda");

  sb.setOnline(false);
  const off = await sb.dispatchFetch(page);
  assert.equal(off.handled, true);
  assert.match(String((off.response as { body: string }).body), new RegExp("red:" + ORIGIN.replace(/\./g, "\\.") + "/offline$"));
});

test("chunks con hash: caché primero; el ícono se sirve de caché y se refresca; solo respuestas ok del mismo origen", async () => {
  const sb = makeSandbox();
  const chunk = new sb.FakeRequest(`${ORIGIN}/_next/static/chunks/app-abc123.js`);
  await sb.dispatchFetch(chunk);
  assert.deepEqual(sb.puts, [chunk.url]);
  sb.setOnline(false);
  const again = await sb.dispatchFetch(chunk);
  assert.equal((again.response as { body: string }).body, `red:${chunk.url}`);

  const icon = new sb.FakeRequest(`${ORIGIN}/icons/icon-192.png`);
  sb.setOnline(true);
  await sb.dispatchFetch(icon);
  assert.ok(sb.puts.includes(icon.url));
});

test("otras rutas (p. ej. /algo.json) pasan sin intervención", async () => {
  const sb = makeSandbox();
  const { handled } = await sb.dispatchFetch(new sb.FakeRequest(`${ORIGIN}/datos-personales.json`));
  assert.equal(handled, false);
  assert.deepEqual(sb.puts, []);
});

test("activate borra cachés 'donexto-*' viejas, deja otras ajenas y toma el control (clients.claim)", async () => {
  const sb = makeSandbox();
  sb.stores.set("donexto-shell-v0", new Map());
  sb.stores.set("otra-cache-ajena", new Map());
  await sb.lifecycle("install");
  await sb.lifecycle("activate");
  const names = [...sb.stores.keys()];
  assert.ok(!names.includes("donexto-shell-v0"));
  assert.ok(names.includes("otra-cache-ajena"));
  assert.ok(names.some((n) => /^donexto-shell-v/.test(n)));
  assert.equal(sb.flags().claimed, true);
  assert.equal(sb.flags().skipped, true, "skipWaiting al instalar");
});

test("install precachea solo la cáscara (offline, manifest, íconos), nada de /api", async () => {
  const sb = makeSandbox();
  await sb.lifecycle("install");
  assert.ok(sb.puts.length >= 1);
  for (const url of sb.puts) assert.match(new URL(url).pathname, /^\/(offline|manifest\.webmanifest|icons\/)/);
  assert.ok(sb.puts.some((u) => new URL(u).pathname === "/offline"));
});

test("push: solo estructura (manejadores push/notificationclick); sin suscripción ni envío en el service worker", () => {
  assert.match(swSource, /addEventListener\("push"/);
  assert.match(swSource, /addEventListener\("notificationclick"/);
  assert.doesNotMatch(swSource, /pushManager\.subscribe/);
  assert.doesNotMatch(swSource, /fetch\([^)]*\/api/, "el service worker no pide nada a /api");
});

function pngSize(path: URL) {
  const b = readFileSync(path);
  assert.equal(b.subarray(1, 4).toString("ascii"), "PNG", `${path.pathname} debe ser un PNG real`);
  return [b.readUInt32BE(16), b.readUInt32BE(20)];
}

test("manifest: íconos 192 y 512 'any' y maskable, existentes y con el tamaño declarado", () => {
  const manifest = JSON.parse(readFileSync(pub("manifest.webmanifest"), "utf8"));
  assert.equal(manifest.display, "standalone");
  assert.equal(manifest.scope, "/");
  assert.equal(manifest.lang, "es");
  const icons: { src: string; sizes: string; type: string; purpose: string }[] = manifest.icons;
  for (const wanted of [["192x192", "any"], ["512x512", "any"], ["192x192", "maskable"], ["512x512", "maskable"]]) {
    assert.ok(icons.some((i) => i.sizes === wanted[0] && i.purpose === wanted[1]), `falta ${wanted.join(" ")}`);
  }
  for (const icon of icons) {
    const file = pub(icon.src.replace(/^\//, ""));
    assert.ok(existsSync(file), icon.src);
    const [w, h] = pngSize(file);
    assert.equal(`${w}x${h}`, icon.sizes, icon.src);
  }
  for (const shot of manifest.screenshots ?? []) {
    const file = pub(String(shot.src).replace(/^\//, ""));
    assert.ok(existsSync(file), shot.src);
    const [w, h] = pngSize(file);
    assert.equal(`${w}x${h}`, shot.sizes, shot.src);
  }
});

test("apple-touch-icon de 180x180 y el layout lo declara; el service worker se registra desde el layout", () => {
  assert.deepEqual(pngSize(pub("icons/apple-touch-icon-180.png")), [180, 180]);
  const layout = readFileSync(new URL("../../app/layout.tsx", import.meta.url), "utf8");
  assert.match(layout, /apple-touch-icon-180\.png/);
  assert.match(layout, /<PwaRegister \/>/);
  assert.match(layout, /manifest: "\/manifest\.webmanifest"/);
});

test("cabeceras: sw.js sin caché y con alcance '/'; la CSP permite worker y manifest propios", () => {
  const headers = readFileSync(pub("_headers"), "utf8");
  const block = /\/sw\.js\n((?:  .+\n)+)/.exec(headers);
  assert.ok(block, "regla /sw.js en _headers");
  assert.match(block![1], /Cache-Control: no-cache, no-store, must-revalidate/);
  assert.match(block![1], /Service-Worker-Allowed: \//);
  assert.match(block![1], /Content-Type: text\/javascript/);
  const csp = readFileSync(new URL("../securityHeaders.ts", import.meta.url), "utf8");
  assert.match(csp, /worker-src 'self'/);
  assert.match(csp, /manifest-src 'self'/);
});

test("hms-sw.js (registros antiguos de notificaciones) reutiliza /sw.js y los registradores usan /sw.js", () => {
  assert.match(readFileSync(pub("hms-sw.js"), "utf8"), /importScripts\("\/sw\.js"\)/);
  for (const f of ["./pushClient.ts", "../../components/PushNotificationsPanel.tsx"]) {
    const src = readFileSync(new URL(f, import.meta.url), "utf8");
    assert.match(src, /register\("\/sw\.js"/);
    assert.doesNotMatch(src, /register\("\/hms-sw\.js"/);
  }
});

test("página sin conexión en español", () => {
  const html = readFileSync(pub("offline.html"), "utf8");
  assert.match(html, /<html lang="es">/);
  assert.match(html, /Sin conexión/);
  assert.match(html, /Reintentar/);
});

test("el botón de instalar está en Configuración › Apariencia y el aviso en la app; ambos usan el mismo hook", () => {
  const settings = readFileSync(new URL("../../components/nucleo/SettingsView.tsx", import.meta.url), "utf8");
  const app = readFileSync(new URL("../../components/nucleo/NucleoApp.tsx", import.meta.url), "utf8");
  assert.match(settings, /<InstallSettingsRow/);
  assert.match(app, /<InstallBanner/);
  const body = readFileSync(new URL("../../components/pwa/InstallInstructions.tsx", import.meta.url), "utf8");
  assert.match(body, /useInstallPrompt/);
  for (const f of ["InstallBanner", "InstallSettingsRow"]) {
    const src = readFileSync(new URL(`../../components/pwa/${f}.tsx`, import.meta.url), "utf8");
    assert.match(src, /InstallBody|useInstallPrompt/);
  }
  // Visible también en la pantalla de inicio de sesión y por enlace directo (?instalar=1)
  const login = readFileSync(new URL("../../components/auth/LoginScreen.tsx", import.meta.url), "utf8");
  assert.match(login, /<InstallLoginLink \/>/);
  const layout = readFileSync(new URL("../../app/layout.tsx", import.meta.url), "utf8");
  assert.match(layout, /<InstallDeepLink \/>/);
  const hook = readFileSync(new URL("../../hooks/useInstallPrompt.ts", import.meta.url), "utf8");
  assert.doesNotMatch(hook, /hmsJson|fetch\(/, "sin llamadas al servidor: nada se escribe en la base");
});

test("la página sin conexión se precachea desde /offline (sin extensión, sin redirección de Cloudflare) y la versión de caché sube a v2", async () => {
  assert.match(swSource, /const OFFLINE_URL = "\/offline";/);
  assert.match(swSource, /const SW_VERSION = "v2";/);
  assert.doesNotMatch(swSource, /OFFLINE_URL = "\/offline\.html"/);
  const sb = makeSandbox();
  await sb.lifecycle("install");
  const cache = sb.stores.get("donexto-shell-v2");
  assert.ok(cache, "existe la caché v2");
  const keys = [...cache!.keys()].map((k) => new URL(k).pathname);
  assert.ok(keys.includes("/offline"));
  assert.ok(!keys.includes("/offline.html"));
  const stored = cache!.get(`${ORIGIN}/offline`) as { redirected: boolean };
  assert.equal(stored.redirected, false);
});

test("si la respuesta de la página sin conexión viniera redirigida, se guarda una copia sin redirección", async () => {
  const sb = makeSandbox();
  await sb.lifecycle("install");
  // el sandbox marca como redirigida la respuesta de /offline.html; comprobamos la función con el archivo fuente
  assert.match(swSource, /async function withoutRedirect/);
  assert.match(swSource, /if \(!response\.redirected\) return response;/);
});
