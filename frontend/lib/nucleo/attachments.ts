/**
 * Adjuntos bajo demanda (26. 9.8, 9.9 y S7).
 * - Lista solo metadatos (GET /messages/attachments/message/{id}) sin descargar bytes.
 * - Descarga únicamente al hacer clic (GET /messages/attachments/{id}/download).
 * - Maneja límite de frecuencia S7 (429), bloqueo por seguridad (415) y capa Plus (413).
 */

export type AttachmentItem = {
  id: string;
  filename: string | null;
  mime_type: string | null;
  size: number | null;
  created_at?: string | null;
  downloadable: boolean;
  blocked?: boolean;
  too_large?: boolean;
  requires_plus?: boolean;
  max_download_bytes?: number;
  plan_tier?: string;
};

export type AttachmentSummary = {
  count: number;
  total_size_bytes: number;
  downloadable_count: number;
  blocked_count: number;
  requires_plus_count: number;
  plan_tier: string;
  max_download_bytes: number;
};

export type AttachmentListResponse = {
  status: string;
  total: number;
  attachments: AttachmentItem[];
  plan_tier?: string;
  max_download_bytes?: number;
  plus_tier_enabled?: boolean;
  summary?: AttachmentSummary;
};

export function attachmentListUrl(messageId: string): string {
  return `/api/hms/messages/attachments/message/${encodeURIComponent(messageId)}`;
}

export function attachmentDownloadUrl(attachmentId: string): string {
  return `/api/hms/messages/attachments/${encodeURIComponent(attachmentId)}/download`;
}

export function formatAttachmentSize(bytes: number | null | undefined): string {
  if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes < 0) return "";
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(kb >= 100 ? 0 : 1)} KB`;
  const mb = kb / 1024;
  return `${mb.toFixed(mb >= 10 ? 1 : 2)} MB`;
}

export type AttachmentErrorKind = "rate_limited" | "plus_required" | "too_large" | "blocked_type" | "generic";

export function classifyAttachmentError(status: number, detailStatus?: string): AttachmentErrorKind {
  if (status === 429 || detailStatus === "rate_limited") return "rate_limited";
  if (status === 415 || detailStatus === "blocked_type") return "blocked_type";
  if (status === 413 && detailStatus === "plus_required") return "plus_required";
  if (status === 413 || detailStatus === "too_large") return "too_large";
  return "generic";
}
