import type { CaseStatus } from "../../types/cases.ts";

export const CASE_STATUSES = [
  "new", "analyzing", "in_progress", "delegated", "waiting_internal", "waiting_external",
  "scheduled", "needs_review", "resolved", "closed", "archived", "no_action",
] as const;

export const CASE_STATUS_LABELS: Record<string, Record<CaseStatus | "filter" | "event", string>> = {
  "es": {
    "new": "Nuevo",
    "analyzing": "Analizando",
    "in_progress": "En curso",
    "delegated": "Delegado",
    "waiting_internal": "Esperando equipo",
    "waiting_external": "Esperando tercero",
    "scheduled": "Programado",
    "needs_review": "Requiere revisión",
    "resolved": "Hecho",
    "closed": "Cerrado",
    "archived": "Archivado",
    "no_action": "Sin acción",
    "unknown": "Estado desconocido",
    "filter": "Filtrar casos",
    "event": "Evento"
  },
  "en": {
    "new": "New",
    "analyzing": "Analyzing",
    "in_progress": "In progress",
    "delegated": "Delegated",
    "waiting_internal": "Waiting for team",
    "waiting_external": "Waiting for third party",
    "scheduled": "Scheduled",
    "needs_review": "Needs review",
    "resolved": "Done",
    "closed": "Closed",
    "archived": "Archived",
    "no_action": "No action",
    "unknown": "Unknown status",
    "filter": "Filter cases",
    "event": "Event"
  },
  "fr": {
    "new": "Nouveau",
    "analyzing": "En cours d’analyse",
    "in_progress": "En cours",
    "delegated": "Délégué",
    "waiting_internal": "En attente de l’équipe",
    "waiting_external": "En attente d’un tiers",
    "scheduled": "Planifié",
    "needs_review": "À vérifier",
    "resolved": "Terminé",
    "closed": "Clôturé",
    "archived": "Archivé",
    "no_action": "Sans action",
    "unknown": "Statut inconnu",
    "filter": "Filtrer les dossiers",
    "event": "Événement"
  },
  "it": {
    "new": "Nuovo",
    "analyzing": "In analisi",
    "in_progress": "In corso",
    "delegated": "Delegato",
    "waiting_internal": "In attesa del team",
    "waiting_external": "In attesa di terzi",
    "scheduled": "Programmato",
    "needs_review": "Da verificare",
    "resolved": "Completato",
    "closed": "Chiuso",
    "archived": "Archiviato",
    "no_action": "Nessuna azione",
    "unknown": "Stato sconosciuto",
    "filter": "Filtra i casi",
    "event": "Evento"
  },
  "pt": {
    "new": "Novo",
    "analyzing": "Analisando",
    "in_progress": "Em andamento",
    "delegated": "Delegado",
    "waiting_internal": "Aguardando equipe",
    "waiting_external": "Aguardando terceiro",
    "scheduled": "Agendado",
    "needs_review": "Requer revisão",
    "resolved": "Concluído",
    "closed": "Encerrado",
    "archived": "Arquivado",
    "no_action": "Sem ação",
    "unknown": "Estado desconhecido",
    "filter": "Filtrar casos",
    "event": "Evento"
  }
};

function pack(language: string | null | undefined) {
  const key = String(language || "es").slice(0, 2).toLowerCase();
  return Object.prototype.hasOwnProperty.call(CASE_STATUS_LABELS, key) ? CASE_STATUS_LABELS[key] : CASE_STATUS_LABELS.es;
}

export function normalizeCaseStatus(status: unknown): CaseStatus {
  return typeof status === "string" && (CASE_STATUSES as readonly string[]).includes(status)
    ? status as CaseStatus
    : "unknown";
}

export function caseStatusLabel(language: string | null | undefined, status: unknown): string {
  return pack(language)[normalizeCaseStatus(status)];
}

export function caseStatusText(language: string | null | undefined, key: "filter" | "event"): string {
  return pack(language)[key];
}
