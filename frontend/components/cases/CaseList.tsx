"use client";

import {
  AlertTriangle,
  ArrowRight,
  Clock3,
  Mail,
  MessagesSquare,
} from "lucide-react";

import type { IntelligentCase } from "@/types/cases";
import { useOptionalLanguage } from "@/lib/i18n/LanguageProvider";
import { caseStatusLabel, caseStatusText, normalizeCaseStatus } from "@/lib/nucleo/caseStatus";
import { mailPriorityLabel } from "@/lib/i18n/mailInbox";

type Props = {
  cases: IntelligentCase[];
  loading: boolean;
};

function formatDate(value: string, locale = "es-MX"): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

export default function CaseList({ cases, loading }: Props) {
  const language = useOptionalLanguage();
  if (loading) {
    return (
      <div className="case-empty">
        Analizando Casos Inteligentes…
      </div>
    );
  }

  if (cases.length === 0) {
    return (
      <div className="case-empty">
        <MessagesSquare size={28} />
        <strong>No hay casos que requieran atención.</strong>
        <span>
          Sincroniza Gmail y ejecuta el motor de casos.
        </span>
      </div>
    );
  }

  return (
    <div className="case-list">
      {cases.map((item) => (
        <article
          className={`case-row case-priority-${item.priority}`}
          key={item.id}
        >
          <div className="case-risk">
            <strong>{item.risk_score}</strong>
            <span>RIESGO</span>
          </div>

          <div className="case-copy">
            <div className="case-row-heading">
              <span className={`case-priority-pill ${item.priority}`}>
                {item.priority === "critical" ? (
                  <AlertTriangle size={13} />
                ) : null}
                {mailPriorityLabel(language?.language ?? "es", item.priority)}
              </span>

              <span className="case-type">{item.case_type}</span>

              <span className="case-status" data-case-status={normalizeCaseStatus(item.status)}>
                {caseStatusLabel(language?.language ?? "es", item.status)}
              </span>
            </div>

            <h3>{item.title}</h3>

            <p>
              {item.requested_action ??
                item.summary ??
                "Caso detectado a partir de comunicaciones relacionadas."}
            </p>

            <div className="case-meta">
              <span>
                <Mail size={14} />
                {item.requester_email ?? "Solicitante por identificar"}
              </span>

              <span>
                <MessagesSquare size={14} />
                {item.source_count} evidencias
              </span>

              <span>
                <Clock3 size={14} />
                {formatDate(item.last_activity_at, language?.locale)}
              </span>

              {item.event_at ? (
                <span className="case-event-at">
                  <Clock3 size={14} />
                  {caseStatusText(language?.language ?? "es", "event")}: {formatDate(item.event_at, language?.locale)}
                </span>
              ) : null}
            </div>
          </div>

          <a
            className="case-open-button"
            href={`${process.env.NEXT_PUBLIC_API_BASE_URL?.replace(
              /\/$/,
              "",
            ) ?? ""}/cases/${item.id}`}
            target="_blank"
            rel="noreferrer"
            aria-label={`Abrir caso ${item.title}`}
          >
            <ArrowRight size={18} />
          </a>
        </article>
      ))}
    </div>
  );
}
