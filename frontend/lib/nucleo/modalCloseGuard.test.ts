// Guardia de cierre de modales (DON-93): ningún modal, tarjeta expandida u overlay del
// frontend puede quedar sin forma de cerrarse. Para cada archivo TSX que dibuja un
// diálogo (role="dialog" / role="alertdialog") o un fondo de modal, exige:
//   1) botón X / cerrar siempre visible (data-dx-close o <ModalCloseButton>),
//   2) cierre al tocar fuera (backdropProps / data-dx-backdrop / data-dx-outside),
//   3) cierre con Escape mediante el hook común (useModalClose / useEscapeClose).
// Si agregas un modal nuevo, usa hooks/useModalClose.ts y components/ModalCloseButton.tsx.
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const FRONTEND = fileURLToPath(new URL("../../", import.meta.url));

function walk(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    if (name === "node_modules" || name.startsWith(".")) continue;
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (name.endsWith(".tsx")) out.push(full);
  }
  return out;
}

const DIALOG = /role="(?:alert)?dialog"|:\s*"(?:alert)?dialog"/;
const BACKDROP_CLASS = /className="[^"]*(?:overlay|backdrop|dialog-wrap|dx-sheet)[^"]*"/;
/** Solo dibuja el fondo decorativo del login (auth-backdrop), no es un modal. */
const DECORATIVE = new Set(["app/page.tsx"]);

/** Paneles flotantes que no son diálogos pero deben poder cerrarse/minimizarse. */
const EXTRA_PANELS = ["components/ImportStatusPanel.tsx"];

const files = walk(join(FRONTEND, "app")).concat(walk(join(FRONTEND, "components")));
const sources = new Map(files.map((f) => [relative(FRONTEND, f), readFileSync(f, "utf8")]));

const overlays = [...sources.entries()]
  .filter(([name, src]) => DIALOG.test(src) || BACKDROP_CLASS.test(src) || EXTRA_PANELS.includes(name))
  .filter(([name]) => !DECORATIVE.has(name))
  .map(([name]) => name)
  .sort();

const hasCloseButton = (src: string) => /data-dx-close\b/.test(src) || /<ModalCloseButton\b/.test(src);
const hasBackdropClose = (src: string) =>
  /backdropProps\b/.test(src) || /data-dx-backdrop\b/.test(src) || /data-dx-outside\b/.test(src);
const hasEscape = (src: string) => /\buse(?:Modal|Escape)Close\s*\(/.test(src);

test("la guardia encuentra todos los modales y overlays conocidos", () => {
  const expected = [
    "app/admin/AgendaVivo.tsx",
    "components/GuidedImportWizard.tsx",
    "components/ImportStatusPanel.tsx",
    "components/LiveMailPanel.tsx",
    "components/MailInbox.tsx",
    "components/MailboxConnectModal.tsx",
    "components/PushNotificationsPanel.tsx",
    "components/SmartClassificationPanel.tsx",
    "components/UserSettingsPanel.tsx",
    "components/auth/OAuthReturnNotice.tsx",
    "components/auth/PasskeyEnrollPrompt.tsx",
    "components/nucleo/DeleteAccountModal.tsx",
    "components/nucleo/HelpPanel.tsx",
    "components/nucleo/NucleoApp.tsx",
    "components/nucleo/Onboarding.tsx",
    "components/nucleo/TopTen.tsx",
    "components/pwa/InstallInstructions.tsx",
  ];
  for (const name of expected) assert.ok(overlays.includes(name), `la guardia no detecta ${name}`);
});

for (const name of overlays) {
  test(`${name}: se cierra con X visible, tocando fuera y con Escape`, () => {
    const src = sources.get(name) ?? "";
    const missing: string[] = [];
    if (!hasCloseButton(src)) missing.push("botón X de cierre (data-dx-close o <ModalCloseButton>)");
    // El panel de descarga no tiene fondo: se minimiza/cierra con su botón y con Escape.
    if (name !== "components/ImportStatusPanel.tsx" && !hasBackdropClose(src)) {
      missing.push("cierre al tocar fuera (backdropProps, data-dx-backdrop o data-dx-outside)");
    }
    if (!hasEscape(src)) missing.push("cierre con Escape (useModalClose / useEscapeClose)");
    assert.deepEqual(missing, [], `${name} no se puede cerrar de todas las formas: falta ${missing.join("; ")}`);
  });
}

test("cada diálogo dentro de un archivo con varios overlays tiene su propio cierre", () => {
  // MailInbox: bandeja, correo abierto, favorito y regla. AgendaVivo: detalle y nuevo pendiente.
  const inbox = sources.get("components/MailInbox.tsx") ?? "";
  assert.equal((inbox.match(/<ModalCloseButton\b/g) ?? []).length, 3);
  assert.equal((inbox.match(/useModalClose\(/g) ?? []).length, 4);
  const agenda = sources.get("app/admin/AgendaVivo.tsx") ?? "";
  assert.equal((agenda.match(/data-dx-close\b/g) ?? []).length, 2);
  assert.equal((agenda.match(/useModalClose\(/g) ?? []).length, 2);
  const nucleo = sources.get("components/nucleo/NucleoApp.tsx") ?? "";
  assert.match(nucleo, /<ModalCloseButton onClose=\{\(\) => setShortcuts\(false\)\}/);
  assert.match(nucleo, /useModalClose\(\(\) => setAgendaSheet\(false\)/);
});

test("el botón X común es sticky arriba y mide al menos 44×44 px", () => {
  const css = readFileSync(join(FRONTEND, "app/modal-close.css"), "utf8");
  const rule = css.slice(css.indexOf(".dx-modal-close {"), css.indexOf("}", css.indexOf(".dx-modal-close {")));
  assert.match(rule, /position: sticky/);
  assert.match(rule, /min-width: 44px/);
  assert.match(rule, /min-height: 44px/);
  assert.match(css, /\.dx-modal-sticky-head \{\s*position: sticky/);
  const layout = readFileSync(join(FRONTEND, "app/layout.tsx"), "utf8");
  assert.match(layout, /modal-close\.css/);
  const button = readFileSync(join(FRONTEND, "components/ModalCloseButton.tsx"), "utf8");
  assert.match(button, /aria-label=\{label\}/);
});

test("el asistente de descarga se puede minimizar sin detener la descarga", () => {
  const wizard = sources.get("components/GuidedImportWizard.tsx") ?? "";
  assert.match(wizard, /data-testid="guided-import-minimize"/);
  assert.match(wizard, /data-testid="guided-import-minimized"/);
  const minimize = wizard.slice(wizard.indexOf('data-testid="guided-import-minimize"'), wizard.indexOf('data-testid="guided-import-minimize"') + 220);
  assert.match(minimize, /onClick=\{onMinimize\}/);
  assert.doesNotMatch(minimize, /cancel/);
  const page = readFileSync(join(FRONTEND, "app/page.tsx"), "utf8");
  assert.match(page, /overlayOpen=\{\(guidedImportOpen && !guidedImportMinimized\)/);
  // La X sigue cerrando solo el modal (PR #272).
  const closeButton = wizard.slice(wizard.indexOf('className="hms-import-close'), wizard.indexOf('className="hms-import-close') + 220);
  assert.match(closeButton, /onClick=\{onClose\}/);
});

test("la conexión de buzón obligatoria no se cierra por accidente, pero deja salir con cerrar sesión", () => {
  const modal = sources.get("components/MailboxConnectModal.tsx") ?? "";
  assert.match(modal, /useModalClose\(onClose, \{ enabled: open && canDismiss \}\)/);
  assert.match(modal, /onSignOut/);
});
