import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { CAP_TEXT, NOTICE_TEXT, PROGRESS_TEXT, preparingView, progressView } from "./importProgressView.ts";

const read = (p: string) => readFileSync(new URL(p, import.meta.url), "utf8");
const langs = ["es", "en", "fr", "it", "pt"] as const;

test("asistente: carga, avance, pausa y final usan el mismo avance compartido", () => {
  const w = read("../components/GuidedImportWizard.tsx");
  assert.equal((w.match(/<ImportProgressContent/g) ?? []).length, 4);
  assert.doesNotMatch(w, /ImportInstallerSteps|hms-live-categories|hms-ready-stats|hms-progress-block|AlertTriangle size=\{48\}/);
});

test("asistente: todos los idiomas muestran el mismo texto que el panel", () => {
  for (const lang of langs) {
    const initial = preparingView(lang);
    assert.equal(initial.indeterminate, true);
    assert.equal(initial.status, PROGRESS_TEXT[lang].preparing);
    const resumed = progressView({
      active: { id: "j", metadata: { resume_history: [{ messages_found: 500 }] } },
      job_status: "running", phase: "classifying", provider: "yahoo",
      progress: { expected: 100, total: 1000, processed_total: 600, found: 100 },
    }, lang);
    assert.equal(resumed.processed, 600);
    assert.equal(resumed.expected, 1000);
    assert.equal(resumed.status, PROGRESS_TEXT[lang].creating_cases);
    for (const text of [...Object.values(NOTICE_TEXT[lang]), CAP_TEXT[lang]]) {
      assert.ok(text.trim());
      assert.doesNotMatch(text, /[a-z]+_[a-z]+/);
    }
  }
});

test("avisos del inicio y de sincronización: sin conteos de incidencias ni alertas apiladas", () => {
  const dash = read("../components/nucleo/DashboardAC.tsx");
  assert.doesNotMatch(dash, /hubo \{n\} incidencias|La última descarga falló/);
  assert.match(dash, /data-running=/);
  const app = read("../app/page.tsx");
  assert.match(app, /safeUserMessage\(notice,/);
  const modal = read("../components/MailboxConnectModal.tsx");
  assert.equal((modal.match(/safeUserMessage\(localError,/g) ?? []).length, 2);
});
