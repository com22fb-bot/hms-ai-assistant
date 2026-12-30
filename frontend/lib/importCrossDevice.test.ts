import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { createStatusOrder } from "./importCrossDevice.ts";

test("una respuesta antigua que llega tarde no reemplaza la más reciente", () => {
  const order = createStatusOrder();
  const a = order.begin();
  const b = order.begin();
  assert.equal(order.accept(b), true);
  assert.equal(order.accept(a), false);
  const c = order.begin();
  order.invalidate();
  assert.equal(order.accept(c), false);
  assert.equal(order.accept(order.begin()), true);
});

test("asistente y panel consultan el servidor también después de acciones en otros dispositivos", () => {
  const wizard = readFileSync(new URL("../components/GuidedImportWizard.tsx", import.meta.url), "utf8");
  const panel = readFileSync(new URL("../components/ImportStatusPanel.tsx", import.meta.url), "utf8");
  assert.ok(wizard.includes("subscribeImportRefresh(poll)"));
  assert.ok(wizard.includes("[hasStatus, isActive]"));
  assert.ok(panel.includes("subscribeImportRefresh(refresh)"));
  assert.ok(wizard.includes("notifyImportChanged()"));
  assert.ok(panel.includes("notifyImportChanged()"));
});
