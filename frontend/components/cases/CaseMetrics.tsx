"use client";

import {
  AlertTriangle,
  BellRing,
  CircleCheck,
  Clock3,
  Inbox,
  Users,
} from "lucide-react";

import type { CaseDashboardMetrics } from "@/types/cases";
import { useOptionalLanguage } from "@/lib/i18n/LanguageProvider";
import { caseStatusLabel } from "@/lib/nucleo/caseStatus";

type Props = {
  metrics: CaseDashboardMetrics;
};

export default function CaseMetrics({ metrics }: Props) {
  const language = useOptionalLanguage()?.language ?? "es";
  const items = [
    {
      label: "Casos abiertos",
      value: metrics.total_open,
      icon: Inbox,
    },
    {
      label: "Críticos",
      value: metrics.critical,
      icon: AlertTriangle,
    },
    {
      label: "Esperando equipo",
      value: metrics.waiting_internal,
      icon: Users,
    },
    {
      label: "Esperando tercero",
      value: metrics.waiting_external,
      icon: Clock3,
    },
    {
      label: "Vencidos",
      value: metrics.overdue,
      icon: BellRing,
    },
    {
      label: "Resueltos hoy",
      value: metrics.resolved_today,
      icon: CircleCheck,
    },
    ...(["scheduled", "needs_review", "no_action", "unknown"] as const)
      .filter((key) => (metrics[key] ?? 0) > 0)
      .map((key) => ({
        label: caseStatusLabel(language, key),
        value: metrics[key] ?? 0,
        icon: key === "needs_review" || key === "unknown" ? AlertTriangle : Clock3,
      })),
  ];

  return (
    <section className="case-metrics" aria-label="Métricas de casos">
      {items.map((item) => {
        const Icon = item.icon;

        return (
          <article className="case-metric-card" key={item.label}>
            <span className="case-metric-icon" aria-hidden="true">
              <Icon size={19} />
            </span>

            <div>
              <strong>{item.value}</strong>
              <span>{item.label}</span>
            </div>
          </article>
        );
      })}
    </section>
  );
}
