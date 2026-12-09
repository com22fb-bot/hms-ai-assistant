import assert from "node:assert/strict";
import test from "node:test";

import {
  INSTALL_DISMISS_DAYS,
  INSTALL_DISMISS_KEY,
  bannerEligible,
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
