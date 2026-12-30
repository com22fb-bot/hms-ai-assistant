// Guardia DON-100: Nexto apagado por defecto; avisos cerrables y nunca encima del menú lateral.
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { DEFAULT_PREFS, mergePrefs } from "./prefs.ts";
import { nextoVisible, nextoBlocked } from "./nextoVisibility.ts";
import { clampPosToBounds, dockCorrection } from "./nextoDock.ts";
import { nextoSwitch } from "./dashboardAC.ts";

const FRONTEND = fileURLToPath(new URL("../../", import.meta.url));
const read = (rel: string) => readFileSync(join(FRONTEND, rel), "utf8").replace(/\r\n/g, "\n");
const app = read("components/nucleo/NucleoApp.tsx");
const css = read("app/floating-notices.css");

function walk(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    if (name === "node_modules" || name.startsWith(".")) continue;
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (name.endsWith(".css")) out.push(full);
  }
  return out;
}

test("Nexto está apagado por defecto, también con preferencias anteriores", () => {
  assert.equal(DEFAULT_PREFS.guide, false);
  for (const raw of [null, undefined, {}, { theme: "command" }, { guide: true }, { guide: "yes" }]) {
    const prefs = mergePrefs(raw);
    assert.equal(prefs.guide, false);
    assert.equal(nextoVisible(prefs.guide, false), false);
  }
  assert.equal(mergePrefs({ theme: "command", guide: true }).theme, "command");
  const backend = read("../backend/app/services/nucleo_prefs.py");
  assert.match(backend, /"guide": raw\.get\("guide"\) is True and raw\.get\("guideOptIn"\) is True/);
});

test("si el usuario activa Nexto en Configuración, se muestra y se conserva al recargar", () => {
  const settings = read("components/nucleo/SettingsView.tsx");
  assert.match(settings, /if \(!prefs\.guide\) patch\(\{ guide: true \}\)/);
  const enabled = nextoSwitch({ guide: DEFAULT_PREFS.guide, hiddenLocally: false }, true);
  assert.equal(enabled.guide, true);
  const saved = mergePrefs(JSON.parse(JSON.stringify({ ...DEFAULT_PREFS, guide: true, guideOptIn: true })));
  assert.equal(nextoVisible(saved.guide, false), true);
  assert.equal(mergePrefs({ ...saved, guide: false }).guide, false);
  assert.match(app, /const next = \{ \.\.\.changed, guide, guideOptIn: guide \};/);
  // El globo solo existe dentro de Nexto: no se muestra por separado.
  assert.equal((app.match(/className="bubble card"/g) ?? []).length, 1);
  assert.match(app, /\{nextoReady && nextoVisible\(prefs\.guide, nextoHiddenLocally\) \? \(\s*<NextoDock[\s\S]*?bubble=\{bubble \? \(/);
});

const FLOATING = [
  ".nx .bot-dock",
  ".nx .nexto-restore",
  ".nx .flash",
  ".nx .caption-bar",
  ".nx .preview-pill",
  ".nx .sync-toast",
  ".nx .pwa-banner",
  ".nx-external-notice",
  ".hms-import-status-panel",
  ".hms-import-pill-group",
  ".hms-import-minimized-chip",
  ".dx-passkey-prompt",
];

test("con el menú lateral abierto se ocultan Nexto, su globo y todos los avisos flotantes", () => {
  assert.equal(nextoBlocked({ drawer: true, modal: false }), true);
  assert.equal(nextoBlocked({ drawer: false, modal: false }), false);
  const start = css.indexOf('body:has(.nx .sidebar.is-open) :is(');
  assert.ok(start >= 0, "falta la regla del menú lateral");
  const block = css.slice(start, css.indexOf("}", start));
  for (const selector of FLOATING) assert.ok(block.includes(selector), selector + " puede tapar el menú");
  assert.match(block, /display:\s*none\s*!important/);
  assert.match(app, /data-drawer=\{drawer \? "open" : undefined\}/);
  assert.match(app, /if \(!prefs\.guide \|\| drawer \|\| props\.overlayOpen\) return;/);
  assert.match(read("app/layout.tsx"), /import "\.\/floating-notices\.css";/);
});

test("Nexto se oculta con cualquier modal, hoja o menú", () => {
  assert.equal(nextoBlocked({ drawer: false, externalOverlay: true, modal: false }), true);
  assert.equal(nextoBlocked({ drawer: false, modal: true }), true);
  const start = css.indexOf("body:has(\n  [aria-modal=\"true\"]");
  assert.ok(start >= 0);
  const block = css.slice(start, css.indexOf("}", start));
  assert.match(block, /\.nx \.hp-panel/);
  assert.match(block, /\.nx :is\(\.bot-dock, \.nexto-restore\)/);
  assert.match(block, /display:\s*none\s*!important/);
  for (const state of ["helpOpen", "agendaSheet", "onboard", "topOpen", "shortcuts", "profileOpen"]) {
    const attr = app.slice(app.indexOf("data-nexto-blocked="), app.indexOf("data-typing="));
    assert.ok(attr.includes(state), state);
  }
});

test("Nexto y su globo se mantienen fuera de la barra lateral y de la navegación inferior", () => {
  const bounds = { left: 246, top: 14, right: 1352, bottom: 754 };
  assert.deepEqual(clampPosToBounds({ x: 0, y: 900 }, { w: 96, h: 112 }, bounds), { x: 246, y: 642 });
  assert.deepEqual(dockCorrection({ left: 100, top: 300, right: 500, bottom: 420 }, bounds), { x: 146, y: 0 });
  const mobile = { left: 14, top: 14, right: 346, bottom: 700 };
  assert.deepEqual(dockCorrection({ left: 20, top: 650, right: 370, bottom: 780 }, mobile), { x: -6, y: -80 });
  assert.deepEqual(dockCorrection({ left: 300, top: 300, right: 600, bottom: 420 }, bounds), { x: 0, y: 0 });
  const dock = read("components/nucleo/NextoDock.tsx");
  assert.match(dock, /clampPosToBounds\(next, box, safeBounds\(\)\)/);
  assert.match(dock, /dockCorrection\(union, safeBounds\(\)\)/);
});

test("la X nueva mide 44×44, tiene nombre accesible y cierra con Escape", () => {
  const button = read("components/FloatingNotice.tsx");
  assert.match(button, /className="dx-modal-close dx-notice-close"/);
  assert.match(button, /type="button"/);
  assert.match(button, /aria-label=\{text\}/);
  assert.match(button, /event\.key === "Escape"/);
  const rule = css.slice(css.indexOf(".dx-modal-close.dx-notice-close"));
  const body = rule.slice(rule.indexOf("{"), rule.indexOf("}"));
  assert.match(body, /min-width: 44px/);
  assert.match(body, /min-height: 44px/);
});

test("cada aviso revisado tiene una forma de cerrarse", () => {
  const cases: Array<[string, RegExp]> = [
    ["components/nucleo/NucleoApp.tsx", /className="flash dx-dismissible"[\s\S]{0,250}<NoticeCloseButton/],
    ["components/nucleo/NucleoApp.tsx", /className="caption-bar dx-dismissible"[\s\S]{0,250}<NoticeCloseButton/],
    ["components/nucleo/NucleoApp.tsx", /<DismissibleNotice[^>]*><div className="preview-pill"/],
    ["components/nucleo/NucleoApp.tsx", /testId="mail-sync-running-close"/],
    ["components/nucleo/NucleoApp.tsx", /data-testid="case-action-toast"[\s\S]{0,900}setCaseNote\(null\)/],
    ["components/nucleo/NucleoApp.tsx", /className="x" aria-label=\{t\("close"\)\}[^\n]*onClick=\{closeBubble\}/],
    ["components/pwa/InstallBanner.tsx", /onClick=\{dismiss\} data-testid="pwa-install-dismiss"/],
    ["app/page.tsx", /<DismissibleNotice resetKey=\{notice\}[\s\S]*?className="nx-external-notice"/],
    ["app/page.tsx", /testId="reauth-notice-close"[\s\S]*?className="nx-external-notice nx-reauth"/],
    ["components/ImportStatusPanel.tsx", /testId="import-status-minimized-close"/],
    ["components/ImportStatusPanel.tsx", /testId="import-status-dismiss-active"/],
    ["components/GuidedImportWizard.tsx", /testId="guided-import-minimized-close" onClose=\{onClose\}/],
    ["components/auth/PasskeyEnrollPrompt.tsx", /onClick=\{later\}[\s\S]{0,120}data-dx-close/],
  ];
  for (const [file, pattern] of cases) assert.match(read(file), pattern, file + " " + pattern);

  for (const file of ["components/nucleo/DashboardAC.tsx", "components/nucleo/NucleoApp.tsx"]) {
    const src = read(file);
    const notices = [...src.matchAll(/<(?:section|div) className="(?:card )?dx-notice"/g)];
    for (const notice of notices) {
      const before = src.slice(Math.max(0, (notice.index ?? 0) - 160), notice.index);
      assert.match(before, /<DismissibleNotice[^>]*>\s*$/, file + ": aviso sin cierre en " + notice[0]);
    }
  }
  assert.match(app, /function Banner\([\s\S]*?<DismissibleNotice/);
});

test("cerrar los avisos de descarga no detiene la descarga", () => {
  for (const file of ["components/ImportStatusPanel.tsx", "components/GuidedImportWizard.tsx"]) {
    const buttons = read(file).match(/<NoticeCloseButton[^\n]*\/>/g) ?? [];
    assert.ok(buttons.length >= 1, file);
    for (const button of buttons) assert.doesNotMatch(button, /cancel|stopDownload/i);
  }
  assert.match(app, /if \(hiddenRunning && props\.state\.phase === "running"\) return null;/);
});

test("todo elemento fijo nuevo debe revisarse: navegación, modal o aviso cerrable", () => {
  // Si agregas un elemento position:fixed, decide cómo se cierra y escóndelo con el menú abierto.
  const known = new Set([
    // Navegación, fondos decorativos y cajones.
    ".quantum-sidebar", ".quantum-sidebar-overlay", ".nova-sidebar", ".nova-mobile-overlay",
    ".app-sidebar", ".app-mobile-overlay", ".app-mobile-nav", ".app-profile-dropdown",
    ".dx-admin > .dx-admin__nav", ".nx .sidebar.is-open", ".nx .tabbar", ".nx .overlay", ".nx .ambient",
    // Modales y hojas: los vigila modalCloseGuard.test.ts.
    ".pwa-dialog-wrap", ".app-evaluation-overlay", ".dx-ag__overlay", ".dx-settings-overlay",
    ".hms-classification-overlay", ".hms-mailbox-overlay", ".hms-mail-detail", ".hms-mail-detail-loading",
    ".hms-favorite-dialog-backdrop", ".hms-import-backdrop", ".hms-push-backdrop", ".dx-connect-overlay",
    ".nx .onboard", ".dx-oauth-return", ".nx .snooze-pop.is-floating", ".nx .dx-sheet", ".nx .hp-panel",
    // Avisos flotantes auditados.
    ".hms-import-status-panel", ".hms-import-status-panel.is-minimized", ".hms-import-minimized-chip",
    ".hms-import-pill-group", ".hms-import-pill-group.is-wizard",
    ".nx .flash", ".nx .caption-bar", ".nx .preview-pill", ".nx-external-notice",
    ".nx .sync-toast", ".nx .bot-dock", ".nx .nexto-restore", ".nx .pwa-banner",
    ".hms-import-pill-group > .hms-import-status-panel.is-minimized",
    ".hms-import-pill-group > .hms-import-minimized-chip",
    ".nx .flash.dx-dismissible", ".nx .caption-bar.dx-dismissible", ".nx .preview-pill.dx-dismissible",
  ]);
  const unknown: string[] = [];
  for (const file of [...walk(join(FRONTEND, "app")), ...walk(join(FRONTEND, "components"))]) {
    const src = readFileSync(file, "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
    for (const match of src.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
      if (!/position\s*:\s*fixed/.test(match[2])) continue;
      for (const raw of match[1].split(",")) {
        const selector = raw.trim().replace(/\s+/g, " ");
        if (!known.has(selector)) unknown.push(relative(FRONTEND, file) + ": " + selector);
      }
    }
  }
  assert.deepEqual(unknown, []);
});
