import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import test from "node:test";

import {
  INSTALL_DISMISS_DAYS,
  INSTALL_DISMISS_KEY,
  bannerEligible,
  ANDROID_APK_URL,
  isNativeAndroidApp,
  installPlatform,
  wantsInstallInstructions,
  clearInstallDismissed,
  createInstallStore,
  installMode,
  readInstallDismissed,
  writeInstallDismissed,
} from "./pwaInstall.ts";
import { shouldRegisterServiceWorker } from "./pwaRegister.ts";

function mem() {
  const m = new Map<string, string>();
  return {
    getItem: (k: string) => m.get(k) ?? null,
    setItem: (k: string, v: string) => void m.set(k, v),
    removeItem: (k: string) => void m.delete(k),
    m,
  };
}

test("Chrome/Edge/Android: con beforeinstallprompt se ofrece instalar con un clic", () => {
  assert.equal(installMode({ standalone: false, hasPrompt: true, ios: false }), "prompt");
  assert.equal(bannerEligible("prompt"), true);
});

test("iPhone/Safari: sin evento, se muestran instrucciones (Compartir → Agregar a pantalla de inicio)", () => {
  assert.equal(installMode({ standalone: false, hasPrompt: false, ios: true }), "ios");
  assert.equal(bannerEligible("ios"), true);
});

test("ya instalada (standalone): se oculta todo, aunque haya evento o sea iOS", () => {
  assert.equal(installMode({ standalone: true, hasPrompt: true, ios: false }), "installed");
  assert.equal(installMode({ standalone: true, hasPrompt: false, ios: true }), "installed");
  assert.equal(bannerEligible("installed"), false);
});

test("sin evento y sin iOS (p. ej. Firefox, o Chrome que aún no ofrece instalar): el aviso SÍ aparece, con instrucciones", () => {
  assert.equal(installMode({ standalone: false, hasPrompt: false, ios: false }), "manual");
  assert.equal(bannerEligible("manual"), true);
});

test("instrucciones según la plataforma", () => {
  assert.equal(installPlatform({ ios: true, android: false }), "ios");
  assert.equal(installPlatform({ ios: false, android: true }), "android");
  assert.equal(installPlatform({ ios: false, android: false }), "desktop");
});

test("enlace de la landing ?instalar=1 (o #instalar) abre las instrucciones", () => {
  assert.equal(wantsInstallInstructions("?instalar=1"), true);
  assert.equal(wantsInstallInstructions("?x=2&instalar=1"), true);
  assert.equal(wantsInstallInstructions("", "#instalar"), true);
  assert.equal(wantsInstallInstructions("?instalar=0"), false);
  assert.equal(wantsInstallInstructions(""), false);
});

test("'Ahora no' se guarda por dispositivo en localStorage y caduca a los 30 días", () => {
  const s = mem();
  const t0 = Date.UTC(2026, 11, 8);
  assert.equal(readInstallDismissed(s, t0), false);
  writeInstallDismissed(s, t0);
  assert.equal(s.m.has(INSTALL_DISMISS_KEY), true);
  assert.equal(readInstallDismissed(s, t0 + 24 * 3600 * 1000), true);
  assert.equal(readInstallDismissed(s, t0 + (INSTALL_DISMISS_DAYS + 1) * 24 * 3600 * 1000), false);
  clearInstallDismissed(s);
  assert.equal(readInstallDismissed(s, t0), false);
});

test("almacenamiento bloqueado no rompe nada", () => {
  const broken = {
    getItem() { throw new Error("blocked"); },
    setItem() { throw new Error("blocked"); },
    removeItem() { throw new Error("blocked"); },
  };
  assert.equal(readInstallDismissed(broken), false);
  assert.doesNotThrow(() => writeInstallDismissed(broken));
  assert.doesNotThrow(() => clearInstallDismissed(broken));
  assert.equal(readInstallDismissed(null), false);
});

test("el almacén captura el evento (preventDefault), lanza el diálogo una sola vez y avisa a los oyentes", async () => {
  const store = createInstallStore();
  let notified = 0;
  store.subscribe(() => { notified += 1; });
  let prevented = false;
  let prompted = 0;
  const event = Object.assign(new Event("beforeinstallprompt"), {
    preventDefault() { prevented = true; },
    prompt: async () => { prompted += 1; },
    userChoice: Promise.resolve({ outcome: "accepted" as const }),
  });
  assert.equal(store.hasPrompt(), false);
  store.capture(event);
  assert.equal(prevented, true);
  assert.equal(store.hasPrompt(), true);
  assert.equal(await store.prompt(), "accepted");
  assert.equal(prompted, 1);
  assert.equal(store.hasPrompt(), false);
  assert.equal(await store.prompt(), "unavailable");
  assert.equal(prompted, 1);
  assert.ok(notified >= 2);
});

test("appinstalled marca instalada y descarta el evento", () => {
  const store = createInstallStore();
  store.capture(Object.assign(new Event("beforeinstallprompt"), { prompt: async () => {}, userChoice: Promise.resolve({ outcome: "dismissed" as const }) }));
  store.markInstalled();
  assert.equal(store.isInstalled(), true);
  assert.equal(store.hasPrompt(), false);
});

test("el service worker solo se registra en producción (o con bandera) y en contexto seguro", () => {
  assert.equal(shouldRegisterServiceWorker({ nodeEnv: "production", hasServiceWorker: true, secure: true }), true);
  assert.equal(shouldRegisterServiceWorker({ nodeEnv: "development", hasServiceWorker: true, secure: true }), false);
  assert.equal(shouldRegisterServiceWorker({ nodeEnv: "development", hasServiceWorker: true, secure: true, forceDev: true }), true);
  assert.equal(shouldRegisterServiceWorker({ nodeEnv: "production", hasServiceWorker: false, secure: true }), false);
  assert.equal(shouldRegisterServiceWorker({ nodeEnv: "production", hasServiceWorker: true, secure: false }), false);
});

// ---- Detección de "ya instalada" (8-dic-2026 9:24 p. m.) ----
import {
  INSTALLED_FLAG_KEY,
  checkInstalledRelatedApps,
  detectInstalledElsewhere,
  heuristicProbablyInstalled,
  isChromiumBrowser,
  readInstalledFlag,
  writeInstalledFlag,
} from "./pwaInstall.ts";

const CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36";
const EDGE = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36 Edg/130.0";
const FIREFOX = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:130.0) Gecko/20100101 Firefox/130.0";
const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1";

function memInstalled() {
  const m = new Map<string, string>();
  return {
    getItem: (k: string) => m.get(k) ?? null,
    setItem: (k: string, v: string) => void m.set(k, v),
    removeItem: (k: string) => void m.delete(k),
    m,
  };
}

test("modo installed también cuando se sabe por otra vía (knownInstalled)", () => {
  assert.equal(installMode({ standalone: false, hasPrompt: false, ios: false, knownInstalled: true }), "installed");
  assert.equal(installMode({ standalone: false, hasPrompt: true, ios: false, knownInstalled: true }), "installed");
  assert.equal(installMode({ standalone: false, hasPrompt: false, ios: false }), "manual");
});

test("reconoce Chromium (Chrome/Edge) y descarta Firefox e iOS", () => {
  assert.equal(isChromiumBrowser(CHROME), true);
  assert.equal(isChromiumBrowser(EDGE), true);
  assert.equal(isChromiumBrowser(FIREFOX), false);
  assert.equal(isChromiumBrowser(IPHONE), false);
});

test("heurística: Chrome sin beforeinstallprompt tras la espera = probablemente instalada; antes de la espera o con evento, no", () => {
  assert.equal(heuristicProbablyInstalled({ chromium: true, ios: false, hasPrompt: false, waited: true }), true);
  assert.equal(heuristicProbablyInstalled({ chromium: true, ios: false, hasPrompt: false, waited: false }), false);
  assert.equal(heuristicProbablyInstalled({ chromium: true, ios: false, hasPrompt: true, waited: true }), false);
  assert.equal(heuristicProbablyInstalled({ chromium: false, ios: false, hasPrompt: false, waited: true }), false);
  assert.equal(heuristicProbablyInstalled({ chromium: true, ios: true, hasPrompt: false, waited: true }), false);
});

test("bandera de instalada en localStorage", () => {
  const s = memInstalled();
  assert.equal(readInstalledFlag(s), false);
  writeInstalledFlag(s);
  assert.equal(s.m.get(INSTALLED_FLAG_KEY), "1");
  assert.equal(readInstalledFlag(s), true);
});

test("getInstalledRelatedApps: true si hay una app webapp, false si no hay, null si no existe", async () => {
  assert.equal(await checkInstalledRelatedApps({ getInstalledRelatedApps: async () => [{ platform: "webapp" }] } as never), true);
  assert.equal(await checkInstalledRelatedApps({ getInstalledRelatedApps: async () => [] } as never), false);
  assert.equal(await checkInstalledRelatedApps({} as never), null);
  assert.equal(await checkInstalledRelatedApps({ getInstalledRelatedApps: async () => { throw new Error("x"); } } as never), null);
});

test("detectInstalledElsewhere: bandera guardada, arranque standalone y apps relacionadas", async () => {
  const mk = (opts: { flag?: boolean; standalone?: boolean; related?: Array<{ platform: string }> }) => {
    const s = memInstalled();
    if (opts.flag) s.setItem(INSTALLED_FLAG_KEY, "1");
    return {
      s,
      win: {
        localStorage: s,
        matchMedia: () => ({ matches: Boolean(opts.standalone) }),
        navigator: opts.related ? { getInstalledRelatedApps: async () => opts.related } : {},
      } as never,
    };
  };
  assert.equal(await detectInstalledElsewhere(mk({ flag: true }).win), true);
  const st = mk({ standalone: true });
  assert.equal(await detectInstalledElsewhere(st.win), true);
  assert.equal(readInstalledFlag(st.s), true, "el arranque standalone guarda la bandera");
  assert.equal(await detectInstalledElsewhere(mk({ related: [{ platform: "webapp" }] }).win), true);
  assert.equal(await detectInstalledElsewhere(mk({ related: [] }).win), false);
  assert.equal(await detectInstalledElsewhere(mk({}).win), null);
});

test("manifest declara related_applications webapp y prefer_related_applications=false (requisito de getInstalledRelatedApps)", () => {
  const m = JSON.parse(readFileSync(new URL("../../public/manifest.webmanifest", import.meta.url), "utf8"));
  assert.equal(m.prefer_related_applications, false);
  assert.ok(m.related_applications.some((a: { platform: string; url: string }) => a.platform === "webapp" && /manifest\.webmanifest$/.test(a.url)));
});

test("el texto de 'ya instalada' indica dónde abrirla y el enlace de la bienvenida y el aviso se ocultan si está instalada o aún se revisa", async () => {
  const copy = readFileSync(new URL("./copy.ts", import.meta.url), "utf8");
  assert.match(copy, /Donexto ya está instalada en este dispositivo\. Ábrela desde tu escritorio o menú Inicio, o con el botón «Abrir en aplicación» de la barra de direcciones\./);
  assert.match(copy, /Donexto ya está instalada en este dispositivo\. Ábrela desde tu pantalla de inicio\./);
  const login = readFileSync(new URL("../../components/pwa/InstallLoginLink.tsx", import.meta.url), "utf8");
  assert.match(login, /mode === "installed" \|\| \(checking && mode !== "prompt" && platform !== "android"\)/);
  // Android: el enlace de la bienvenida descarga el APK nativo.
  assert.match(login, /platform === "android"/);
  assert.match(login, /ANDROID_APK_URL/);
  const banner = readFileSync(new URL("../../components/pwa/InstallBanner.tsx", import.meta.url), "utf8");
  assert.match(banner, /checking && mode !== "prompt" && !androidApk/);
  assert.match(banner, /android-apk-banner-button/);
});

test("Android: la instalación ofrece el APK nativo y no la nota negativa ni el menú de Chrome", () => {
  const copy = readFileSync(new URL("./copy.ts", import.meta.url), "utf8");
  assert.equal(ANDROID_APK_URL, "https://www.donexto.com/descargas/donexto-android.apk");
  assert.match(copy, /Descarga e instala la app de Donexto para Android y Huawei en un toque\./);
  assert.doesNotMatch(copy, /installNote/);
  assert.doesNotMatch(copy, /no puede instalarse sola|cannot install itself/);
  assert.doesNotMatch(copy, /En Android \(Chrome\)/);
  assert.equal(isNativeAndroidApp("Mozilla/5.0 (Linux; Android 14) Chrome/130 DonextoAndroid/1.0.1"), true);
  assert.equal(isNativeAndroidApp("Mozilla/5.0 (Linux; Android 14) Chrome/130"), false);
  const body = readFileSync(new URL("../../components/pwa/InstallInstructions.tsx", import.meta.url), "utf8");
  assert.doesNotMatch(body, /pwa-install-note/);
  assert.match(body, /android-apk-settings-button/);
});
