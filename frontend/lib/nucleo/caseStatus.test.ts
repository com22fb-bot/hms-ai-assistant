import assert from "node:assert/strict";
import test from "node:test";

import { CASE_STATUSES, CASE_STATUS_LABELS, caseStatusLabel, normalizeCaseStatus } from "./caseStatus.ts";
import { buildLifeItems, isOpenStatus } from "./lifeAreas.ts";
import { pendingItems } from "./dashboardV3.ts";
import { nx } from "./copy.ts";
import { isClosedStatus } from "./caseActions.ts";
import { mailCategoryLabel } from "../i18n/mailInbox.ts";

const languages = ["es", "en", "fr", "it", "pt"] as const;
const now = new Date();
const base = {
  case_type: "general", priority: "normal", summary: null, requested_action: null, requester_name: null,
  requester_email: null, last_activity_at: now.toISOString(), due_at: null, source_count: 1,
};

test("every case status has a readable label in all five languages", () => {
  for (const lang of languages) {
    for (const status of [...CASE_STATUSES, "unknown"] as const) {
      const label = caseStatusLabel(lang, status);
      assert.ok(label.length > 0);
      assert.doesNotMatch(label, /_/);
    }
    assert.equal(nx(lang, "statusScheduled"), CASE_STATUS_LABELS[lang].scheduled);
    assert.equal(nx(lang, "statusNoAction"), CASE_STATUS_LABELS[lang].no_action);
    assert.equal(nx(lang, "statusNeedsReview"), CASE_STATUS_LABELS[lang].needs_review);
    assert.equal(nx(lang, "statusUnknown"), CASE_STATUS_LABELS[lang].unknown);
    assert.ok(nx(lang, "statusFilterLabel"));
    for (const category of ["classifying", "retry_pending"]) {
      assert.notEqual(mailCategoryLabel(lang, category), mailCategoryLabel(lang, "future"));
    }
  }
});

test("unknown statuses have a translated fallback", () => {
  for (const value of ["future_state", "", null, undefined, 3, "__proto__", "constructor"]) {
    assert.equal(normalizeCaseStatus(value), "unknown");
    assert.equal(caseStatusLabel("fr", value), "Statut inconnu");
  }
  assert.equal(caseStatusLabel("unsupported", "scheduled"), "Programado");
});

test("dashboard separates open, closed, scheduled and unknown cases", () => {
  const closed = new Set(["resolved", "closed", "archived", "no_action"]);
  const items = buildLifeItems(
    [...CASE_STATUSES, "future_state"].map((status, i) => ({
      ...base, id: String(i), title: "Compromiso distinto " + String.fromCharCode(65 + i) + " " + status.replaceAll("_", " "), status,
    })),
    [],
  );
  for (const item of items) {
    assert.equal(isOpenStatus(item.status), !closed.has(item.status), item.status);
    assert.equal(isClosedStatus(item.status), closed.has(item.status), item.status);
  }
  const scheduled = pendingItems(items, "scheduled", "all", now, () => false);
  assert.deepEqual(scheduled.map((item) => item.status), ["scheduled"]);
  assert.equal(pendingItems(items, "scheduled", "all", now, () => true).length, 0);
  const done = pendingItems(items, "done", "all", now, () => false);
  assert.equal(done.length, 4);
  assert.ok(pendingItems(items, "open", "all", now, () => false).some((item) => item.status === "unknown"));
});
