import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  attachmentDownloadUrl,
  attachmentListUrl,
  classifyAttachmentError,
  formatAttachmentSize,
} from "./attachments.ts";
import { caseActionRequest, runCaseAction } from "./caseActions.ts";
import {
  closeImportPanel,
  IMPORT_PANEL_AUTO_CLOSE_MS,
  nextImportPanelState,
  shouldAutoCloseImportPanel,
} from "./importPanelState.ts";
import { buildLifeItems } from "./lifeAreas.ts";
import {
  detectLanguageHint,
  shouldOfferTranslation,
  translationEndpoint,
} from "./translation.ts";

const readSrc = (rel: string) => readFileSync(new URL(rel, import.meta.url), "utf8");

// ---------------------------------------------------------------------------
// 24. D1, D2, D3, D5 / P3 — Tablero Hoy
// ---------------------------------------------------------------------------

test("24. menú A+C: sin áreas repetidas ni duplicación con Áreas de vida", () => {
  const nucleo = readSrc("../../components/nucleo/NucleoApp.tsx");
  const match = nucleo.match(/const NAV_AC[\s\S]*?=\s*\[([\s\S]*?)\];/);
  assert.ok(match, "NAV_AC debe existir en NucleoApp.tsx");
  const ids = [...match[1].matchAll(/id:\s*"([^"]+)"/g)].map((m) => m[1]);
  const labels = [...match[1].matchAll(/label:\s*"([^"]+)"/g)].map((m) => m[1]);
  assert.equal(ids.length, new Set(ids).size, "no debe haber IDs repetidos en NAV_AC");
  assert.equal(labels.length, new Set(labels).size, "no debe haber etiquetas repetidas en NAV_AC");
  assert.ok(ids.length <= 6);
  assert.ok(!ids.includes("areas"));
  assert.ok(!ids.includes("subs"));
});

test("24. botón «Traer correo nuevo» visible y conectado en la vista Hoy", () => {
  const dash = readSrc("../../components/nucleo/DashboardAC.tsx");
  const nucleo = readSrc("../../components/nucleo/NucleoApp.tsx");
  assert.match(dash, /data-testid="dx-refresh-mail"/);
  assert.match(dash, /onRefreshMail/);
  assert.match(nucleo, /onRefreshMail=\{props\.onRefreshMail\}/);
});

test("24. panel «Descarga de tu correo» se cierra al terminar o al cerrarlo manualmente", () => {
  assert.equal(IMPORT_PANEL_AUTO_CLOSE_MS > 0, true);
  assert.equal(shouldAutoCloseImportPanel(true, "running"), false);
  assert.equal(shouldAutoCloseImportPanel(false, "completed"), true);
  assert.equal(shouldAutoCloseImportPanel(false, "cancelled"), true);
  assert.equal(shouldAutoCloseImportPanel(false, "failed"), false);

  const running = nextImportPanelState(
    { visible: false, wasActive: false, manuallyClosed: false },
    { active: true, jobStatus: "running" },
  );
  assert.equal(running.visible, true);
  assert.equal(running.wasActive, true);
  assert.equal(running.shouldScheduleAutoClose, false);

  const finished = nextImportPanelState(running, { active: false, jobStatus: "completed" });
  assert.equal(finished.justFinished, true);
  assert.equal(finished.shouldScheduleAutoClose, true);

  const closed = closeImportPanel();
  assert.equal(closed.visible, false);
  assert.equal(closed.manuallyClosed, true);

  const stayedClosed = nextImportPanelState(closed, { active: false, jobStatus: "completed" });
  assert.equal(stayedClosed.visible, false);

  const reopenedOnNewImport = nextImportPanelState(closed, { active: true, jobStatus: "running" });
  assert.equal(reopenedOnNewImport.visible, true);
  assert.equal(reopenedOnNewImport.manuallyClosed, false);

  const panelSrc = readSrc("../../components/ImportStatusPanel.tsx");
  assert.match(panelSrc, /data-testid="import-status-close"/);
  assert.match(panelSrc, /nextImportPanelState/);
});

test("24. vista Hoy responsive en celular sin desbordes horizontales", () => {
  const css = readSrc("../../components/nucleo/dashboard-ac.css");
  assert.match(css, /\.nx \.dx-today\{[^}]*overflow-x:clip/);
  assert.match(css, /@media \(max-width:\s*600px\)/);
  assert.match(css, /\.nx \.dx-brief-acts/);
});

// ---------------------------------------------------------------------------
// Botón «Descartar» de K5 + 25. 9.12 (Desactivar / Reactivar caso)
// ---------------------------------------------------------------------------

test("K5 y 9.12: dismiss, deactivate y reactivate usan el endpoint por usuario", async () => {
  for (const action of ["dismiss", "deactivate", "reactivate"] as const) {
    const req = caseActionRequest("case-123", action);
    assert.equal(req.url, "/api/hms/cases/case-123/user-action");
    assert.equal(req.init.method, "POST");
    assert.deepEqual(JSON.parse(String(req.init.body)), { action });
  }

  const res = await runCaseAction(async () => ({ status: "archived" }), "case-123", "deactivate");
  assert.deepEqual(res, { ok: true, status: "archived" });

  const dash = readSrc("../../components/nucleo/DashboardAC.tsx");
  const nucleo = readSrc("../../components/nucleo/NucleoApp.tsx");
  assert.match(dash, /data-testid="dx-dismiss"/);
  assert.match(nucleo, /data-testid="case-dismiss"/);
  assert.match(nucleo, /data-testid="case-deactivate"/);
  assert.match(nucleo, /data-testid="case-reactivate"/);
});

test("9.12: buildLifeItems conserva metadata.deactivated", () => {
  const items = buildLifeItems(
    [
      {
        id: "c1",
        title: "Cargo mensual",
        case_type: "payment",
        status: "archived",
        priority: "normal",
        summary: "Cargo",
        requested_action: null,
        requester_name: "Tienda",
        requester_email: "pagos@example.com",
        last_activity_at: "2026-12-21T10:00:00Z",
        due_at: null,
        source_count: 1,
        metadata: { deactivated: true },
      },
    ],
    [],
  );
  assert.equal(items.length, 1);
  assert.equal(items[0].deactivated, true);
});

// ---------------------------------------------------------------------------
// 26. 9.8, 9.9 y S7 — Adjuntos bajo demanda, capa Plus e idiomas
// ---------------------------------------------------------------------------

test("9.8/S7: rutas de adjuntos, formato de tamaño y clasificación de errores", () => {
  assert.equal(attachmentListUrl("msg-1"), "/api/hms/messages/attachments/message/msg-1");
  assert.equal(attachmentDownloadUrl("att-9"), "/api/hms/messages/attachments/att-9/download");
  assert.equal(formatAttachmentSize(512), "512 B");
  assert.equal(formatAttachmentSize(2048), "2.0 KB");
  assert.equal(formatAttachmentSize(5 * 1024 * 1024), "5.00 MB");
  assert.equal(classifyAttachmentError(429, "rate_limited"), "rate_limited");
  assert.equal(classifyAttachmentError(413, "plus_required"), "plus_required");
  assert.equal(classifyAttachmentError(413, "too_large"), "too_large");
  assert.equal(classifyAttachmentError(415, "blocked_type"), "blocked_type");
});

test("9.9: traducción ofrecida solo cuando el idioma del correo difiere del preferido", () => {
  const spanishMail = "Hola, gracias por tu pedido. Hemos recibido tu pago y factura de compra.";
  const englishMail = "Hello, thank you for your order. Your invoice and payment receipt have shipped.";

  assert.equal(detectLanguageHint(spanishMail), "es");
  assert.equal(detectLanguageHint(englishMail), "en");

  assert.equal(shouldOfferTranslation(spanishMail, "es"), false);
  assert.equal(shouldOfferTranslation(englishMail, "es"), true);
  assert.equal(shouldOfferTranslation(spanishMail, "en"), true);
  assert.equal(shouldOfferTranslation(englishMail, "en"), false);
  assert.equal(translationEndpoint("msg-42"), "/api/hms/messages/stored/msg-42/translate");
});
