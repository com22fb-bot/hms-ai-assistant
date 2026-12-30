import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  expandPanel,
  initialPanelMemory,
  mailOpenAction,
  minimizePanel,
  nextPanelMemory,
  panelOnImportStarted,
  panelView,
  shouldShowImportBanner,
} from "./importUiState.ts";

const read = (rel: string) => readFileSync(new URL(rel, import.meta.url), "utf8");

test("banner «Importa tu correo» se oculta mientras hay una descarga en curso", () => {
  assert.equal(shouldShowImportBanner(true, null), true);
  assert.equal(shouldShowImportBanner(true, { kind: "pending" }), true);
  assert.equal(shouldShowImportBanner(true, { kind: "running" }), false);
  assert.equal(shouldShowImportBanner(false, { kind: "pending" }), false);
  const app = read("../../components/nucleo/NucleoApp.tsx");
  assert.match(app, /shouldShowImportBanner\(props\.importPending, downloadIssue\)/);
});

test("abrir correo durante la descarga en curso muestra la bandeja, no el asistente", () => {
  assert.equal(mailOpenAction(false, false), "wizard");
  assert.equal(mailOpenAction(false, true), "mail");
  assert.equal(mailOpenAction(true, false), "mail");
  assert.equal(mailOpenAction(undefined, false), "mail");
});

test("cerrar con X el asistente solo cierra el modal; no detiene la descarga", () => {
  const page = read("../../app/page.tsx");
  assert.match(page, /<GuidedImportWizard\s+onClose=\{\(\) => setGuidedImportOpen\(false\)\}/);
  const wizard = read("../../components/GuidedImportWizard.tsx");
  const closeButton = wizard.slice(wizard.indexOf('className="hms-import-close"'), wizard.indexOf('className="hms-import-close"') + 200);
  assert.match(closeButton, /onClick=\{onClose\}/);
  assert.doesNotMatch(closeButton, /cancel/);
});

test("el panel se puede minimizar durante la descarga activa y sigue minimizado en cada consulta", () => {
  let memory = initialPanelMemory();
  memory = nextPanelMemory(memory, true);
  assert.equal(panelView(memory, true, false), "expanded");
  memory = minimizePanel(memory);
  assert.equal(panelView(memory, true, false), "minimized");
  for (let i = 0; i < 5; i += 1) memory = nextPanelMemory(memory, true);
  assert.equal(panelView(memory, true, false), "minimized");
  memory = expandPanel(memory);
  assert.equal(panelView(memory, true, false), "expanded");
});

test("una descarga nueva vuelve a mostrar el panel; al terminar se respeta el cierre del resultado", () => {
  let memory = minimizePanel(nextPanelMemory(initialPanelMemory(), true));
  memory = panelOnImportStarted(memory);
  assert.equal(panelView(memory, true, false), "expanded");
  memory = minimizePanel(memory);
  memory = nextPanelMemory(memory, false);
  assert.equal(memory.minimized, false);
  assert.equal(panelView(memory, false, true), "expanded");
  assert.equal(panelView(memory, false, false), "hidden");
});

test("el panel tiene botón minimizar durante la descarga y minimizar no llama a cancelar", () => {
  const panel = read("../../components/ImportStatusPanel.tsx");
  assert.match(panel, /data-testid="import-status-minimize"/);
  assert.match(panel, /data-testid="import-status-minimized"/);
  const minimize = panel.slice(panel.indexOf('data-testid="import-status-minimize"'), panel.indexOf('data-testid="import-status-minimize"') + 160);
  assert.match(minimize, /onClick=\{handleMinimize\}/);
  const handler = panel.slice(panel.indexOf("const handleMinimize"), panel.indexOf("const handleExpand"));
  assert.doesNotMatch(handler, /cancel/);
});

test("en móvil el panel queda por encima de la barra inferior (84 px) y nunca la tapa", () => {
  const css = read("../../components/import-status-panel.css");
  const mobile = css.slice(css.indexOf("@media (max-width: 960px)"));
  assert.match(mobile, /bottom: calc\(84px \+ 12px \+ env\(safe-area-inset-bottom, 0px\)\)/);
  const shell = read("../../components/nucleo/shell.css");
  const tabbar = shell.slice(shell.indexOf("@media (max-width: 960px)"));
  assert.match(tabbar.slice(0, tabbar.indexOf(".nx .tabbar button")), /height: 84px/);
  const panel = read("../../components/ImportStatusPanel.tsx");
  assert.match(panel, /import "\.\/import-status-panel\.css"/);
  assert.doesNotMatch(panel, /bottom: 16,/);
});

test("«Detener descarga» queda en una sola línea con el icono junto al texto", () => {
  const css = read("../../components/import-status-panel.css");
  const stop = css.slice(css.indexOf(".hms-import-status-stop {"), css.indexOf(".hms-import-status-stop svg"));
  assert.match(stop, /display: inline-flex/);
  assert.match(stop, /align-items: center/);
  assert.match(stop, /white-space: nowrap/);
});

test("contadores sin contradicción: correos revisados vs casos creados", () => {
  const panel = read("../../components/ImportStatusPanel.tsx");
  // DON-105: el panel ya no muestra contadores separados ni lista de casos.
  assert.doesNotMatch(panel, /Correos revisados|Casos creados/);
  assert.doesNotMatch(panel, /Identificando casos/);
  assert.doesNotMatch(panel, /Casos encontrados/);
});
