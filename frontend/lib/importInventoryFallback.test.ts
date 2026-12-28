// DON-95: si el conteo del historial tarda o falla, el asistente de descarga
// deja iniciar la descarga; ante un error real siempre hay botón Reintentar.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  INVENTORY_CLIENT_TIMEOUT_MS,
  deferredInventoryFromStatus,
  isInventoryDeferred,
  normalizeInventory,
  withTimeout,
} from "./importInventoryFallback.ts";

const wizard = readFileSync(new URL("../components/GuidedImportWizard.tsx", import.meta.url), "utf8");

test("conteo fallido: el respaldo queda diferido y usa el último estimado del estado", () => {
  const fallback = deferredInventoryFromStatus({
    email: "grande@example.com",
    provider: "yahoo",
    progress: { expected: 19675 },
  });
  assert.equal(fallback.inventory_deferred, true);
  assert.equal(fallback.estimated_from_cache, true);
  assert.equal(fallback.eligible_messages, 19675);
  assert.equal(fallback.email, "grande@example.com");
  assert.equal(fallback.provider_label, "Yahoo");
});

test("conteo fallido sin estimado: diferido con 0, sin bloquear", () => {
  const fallback = deferredInventoryFromStatus({ email: "x@example.com", provider: "yahoo", progress: { expected: 0 } });
  assert.equal(fallback.inventory_deferred, true);
  assert.equal(fallback.eligible_messages, 0);
  assert.equal(isInventoryDeferred(fallback), true);
});

test("respuesta diferida del backend sin estimado toma el estimado del último trabajo", () => {
  const remote = { ...deferredInventoryFromStatus(null), eligible_messages: 0, estimated_from_cache: false };
  const normalized = normalizeInventory(remote, { progress: { expected: 19675 } });
  assert.equal(normalized.eligible_messages, 19675);
  assert.equal(normalized.estimated_from_cache, true);
});

test("respuesta normal no se altera", () => {
  const remote = { ...deferredInventoryFromStatus(null), inventory_deferred: false, eligible_messages: 12 };
  assert.equal(normalizeInventory(remote, null), remote);
});

test("conteo lento: withTimeout rechaza al vencer y deja pasar respuestas rápidas", async () => {
  assert.ok(INVENTORY_CLIENT_TIMEOUT_MS <= 15_000);
  await assert.rejects(withTimeout(new Promise(() => {}), 10), /inventory_timeout/);
  assert.equal(await withTimeout(Promise.resolve(7), 1000), 7);
});

test("el asistente usa el respaldo diferido en loadInventory y muestra la pantalla de inicio", () => {
  assert.ok(wizard.includes("withTimeout("));
  assert.ok(wizard.includes("API}/inventory"));
  assert.ok(wizard.includes("data = deferredInventoryFromStatus(current) as Inventory;"));
  // La pantalla de revisión (con el botón de iniciar) depende de inventory, que ya nunca queda vacío por el conteo.
  assert.match(wizard, /status\?\.needs_initial_import\s*&&\s*!status\.active\s*&&\s*inventory \?/);
  assert.ok(wizard.includes('onClick={() => void start("initial")}'));
  assert.ok(wizard.includes("guided-import-inventory-deferred"));
});

test("el estado de error del asistente siempre ofrece Reintentar", () => {
  const start = wizard.indexOf("{error ? (");
  const errorBlock = wizard.slice(start, wizard.indexOf(") : null}", start));
  assert.ok(errorBlock.includes('data-testid="guided-import-retry"'));
  assert.ok(errorBlock.includes("retryInitialize()"));
  assert.match(wizard, /async function retryInitialize\(\)[\s\S]*await loadStatus\(\)/);
});
