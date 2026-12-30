import { useState } from "react";
import { createRoot } from "react-dom/client";
import { CaseDetail, ListView, filterItems } from "@/components/nucleo/NucleoApp";
import { PendingAC } from "@/components/nucleo/DashboardAC";
import CaseList from "@/components/cases/CaseList";
import { LanguageProvider } from "@/lib/i18n/LanguageProvider";
import { buildLifeItems, type LifeItem } from "@/lib/nucleo/lifeAreas";
import { nx } from "@/lib/nucleo/copy";
import { DEFAULT_PREFS } from "@/lib/nucleo/prefs";
import { dx } from "@/lib/nucleo/dashboardCopy";
import { localeForLanguage, type AppLanguage } from "@/lib/i18n/languages";

const params = new URLSearchParams(window.location.search);
const language = (params.get("lang") || "es") as AppLanguage;
const t = (key: Parameters<typeof nx>[1], vars?: Record<string, string | number>) => nx(language, key, vars);
const locale = localeForLanguage(language);
const now = new Date();
const statuses = ["new", "analyzing", "in_progress", "delegated", "waiting_internal", "waiting_external",
  "scheduled", "needs_review", "resolved", "closed", "archived", "no_action", "future_unknown_status"];
const cases = statuses.map((status, i) => ({
  id: "00000000-0000-0000-0000-" + String(i + 1).padStart(12, "0"),
  title: "Compromiso de prueba " + (i + 1),
  case_type: "meeting",
  status,
  priority: "normal",
  risk_score: 10,
  summary: null,
  requested_action: null,
  requester_name: "Persona de prueba",
  requester_email: "persona@example.test",
  last_activity_at: now.toISOString(),
  due_at: null,
  event_at: status === "scheduled" ? new Date(now.getTime() + 86400000).toISOString() : null,
  source_count: 1,
}));
const noop = () => {};

function Harness() {
  const [filter, setFilter] = useState<Parameters<typeof filterItems>[3]>("all");
  const [pending, setPending] = useState<Parameters<typeof import("@/lib/nucleo/dashboardV3").pendingItems>[1]>("open");
  const [selected, setSelected] = useState<LifeItem | null>(null);
  const items = buildLifeItems(cases, []);
  // Orden estable para que las capturas sean comparables.
  const ordered = cases.map((c) => items.find((item) => item.caseId === c.id)!);

  let content;
  if (selected) {
    content = <CaseDetail t={t} item={selected} caseId={selected.caseId!} preview locale={locale} language={language}
      readAloud={false} rate={1} onBack={() => setSelected(null)} onDone={noop} onReopen={noop}
      onDismiss={noop} onDeactivate={noop} onReactivate={noop} onOpenMail={noop} onCaption={noop} />;
  } else if (params.get("view") === "dashboard") {
    content = <PendingAC items={ordered} filter={pending} onFilter={setPending} category="all" onCategory={noop}
      now={now.getTime()} snoozed={() => false} snoozeMap={{}} rules={[]} connected loading={false} onConnect={noop}
      t={(key, vars) => dx(language, key, vars)} lang={language} locale={locale}
      areaLabel={() => t("navAreas")} onOpen={setSelected} onDone={noop} onSnooze={noop} onReopen={noop} />;
  } else if (params.get("view") === "legacy") {
    content = <CaseList cases={cases as never} loading={false} />;
  } else {
    content = <ListView t={t} title={t("navToday")} items={filterItems(ordered, "today", "money", filter, DEFAULT_PREFS)}
      loading={false} connected statusFilter={filter} onStatus={setFilter} showReview showScheduled showNoAction
      locale={locale} notes={[]} onOpen={setSelected} onReadNote={noop} onConnect={noop} empty="—" />;
  }
  return <div className="nx" data-theme="nucleo"><main style={{ padding: 12, minWidth: 0 }}>{content}</main></div>;
}

createRoot(document.getElementById("root")!).render(<LanguageProvider><Harness /></LanguageProvider>);
