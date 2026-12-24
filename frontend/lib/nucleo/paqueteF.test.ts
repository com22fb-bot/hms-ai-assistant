import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

import {
  DEFAULT_ANDROID_PACKAGE,
  buildAssetLinksPayload,
  isValidDeleteConfirmation,
  paqueteFCopy,
} from "./paqueteF.ts";

test("self-delete confirmation accepts ELIMINAR or DELETE only", () => {
  assert.equal(isValidDeleteConfirmation("ELIMINAR"), true);
  assert.equal(isValidDeleteConfirmation(" eliminar "), true);
  assert.equal(isValidDeleteConfirmation("delete"), true);
  assert.equal(isValidDeleteConfirmation("CANCELAR"), false);
  assert.equal(isValidDeleteConfirmation(""), false);
});

test("buildAssetLinksPayload returns valid Digital Asset Links JSON", () => {
  const payload = buildAssetLinksPayload();
  assert.equal(payload.length, 1);
  assert.equal(payload[0].target.namespace, "android_app");
  assert.equal(payload[0].target.package_name, DEFAULT_ANDROID_PACKAGE);
  assert.ok(payload[0].relation.includes("delegate_permission/common.handle_all_urls"));
  assert.ok(payload[0].target.sha256_cert_fingerprints.length >= 1);

  const custom = buildAssetLinksPayload("com.donexto.custom", "AA:BB:CC, DD:EE:FF");
  assert.equal(custom[0].target.package_name, "com.donexto.custom");
  assert.deepEqual(custom[0].target.sha256_cert_fingerprints, ["AA:BB:CC", "DD:EE:FF"]);
});

test("static /.well-known/assetlinks.json exists and is valid JSON", () => {
  const file = path.resolve(process.cwd(), "public/.well-known/assetlinks.json");
  assert.equal(fs.existsSync(file), true);
  const parsed = JSON.parse(fs.readFileSync(file, "utf8"));
  assert.ok(Array.isArray(parsed) && parsed.length === 1);
  assert.equal(parsed[0].target.package_name, "com.donexto.app");
});

test("paqueteFCopy returns Spanish and English labels cleanly", () => {
  const es = paqueteFCopy("es");
  const en = paqueteFCopy("en");
  assert.ok(es.deleteConfirmBtn.includes("Eliminar"));
  assert.ok(en.deleteConfirmBtn.includes("Delete"));
  assert.ok(es.inboundTitle.includes("Plan B"));
  assert.ok(en.inboundTitle.includes("Plan B"));
});
