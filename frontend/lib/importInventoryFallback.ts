/**
 * DON-95: el conteo del historial (GET /gmail/import/inventory) nunca debe dejar
 * al usuario atrapado. Si tarda, falla o el backend lo marca como diferido, el
 * asistente muestra igual la pantalla para iniciar la descarga.
 */

export type InventoryLike = {
  email: string;
  provider_label: string;
  eligible_messages: number;
  period_start_local: string;
  history_days?: number;
  period_end_local: string;
  timezone: string;
  breakdown: { key: string; count: number }[];
  excluded: { drafts: number; spam: number; trash: number };
  notice: string;
  inventory_deferred?: boolean;
  estimated_from_cache?: boolean;
};

export type StatusLike = {
  email?: string | null;
  provider?: string | null;
  progress?: { expected?: number | null } | null;
};

/** Tiempo máximo que el asistente espera el conteo antes de dejar iniciar la descarga. */
export const INVENTORY_CLIENT_TIMEOUT_MS = 12_000;

const PROVIDER_LABELS: Record<string, string> = {
  yahoo: "Yahoo",
  imap: "Yahoo",
  icloud: "iCloud",
  gmail_imap: "Gmail",
  aol: "AOL Mail",
  microsoft: "Outlook",
  outlook: "Outlook",
  google: "Google",
  gmail: "Google",
};

export function deferredInventoryFromStatus(status: StatusLike | null, now: Date = new Date()): InventoryLike {
  const expected = Number(status?.progress?.expected ?? 0);
  const estimate = Number.isFinite(expected) && expected > 0 ? Math.round(expected) : 0;
  const provider = String(status?.provider ?? "").trim().toLowerCase();
  const iso = now.toISOString();
  return {
    email: String(status?.email ?? ""),
    provider_label: PROVIDER_LABELS[provider] ?? "",
    eligible_messages: estimate,
    period_start_local: iso,
    period_end_local: iso,
    timezone: "America/Chihuahua",
    breakdown: [],
    excluded: { drafts: 0, spam: 0, trash: 0 },
    notice: "",
    inventory_deferred: true,
    estimated_from_cache: estimate > 0,
  };
}

/** Normaliza la respuesta del inventario: diferido sin estimado usa el del último trabajo si existe. */
export function normalizeInventory<T extends InventoryLike>(data: T, status: StatusLike | null): T | InventoryLike {
  if (!data || typeof data !== "object") return deferredInventoryFromStatus(status);
  if (data.inventory_deferred && !(Number(data.eligible_messages) > 0)) {
    const fallback = deferredInventoryFromStatus(status);
    return {
      ...data,
      email: data.email || fallback.email,
      eligible_messages: fallback.eligible_messages,
      estimated_from_cache: fallback.estimated_from_cache,
    };
  }
  return data;
}

export function isInventoryDeferred(inventory: InventoryLike | null): boolean {
  return Boolean(inventory?.inventory_deferred);
}

/** Ejecuta la carga con límite de tiempo; al vencer rechaza para usar el respaldo. */
export function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => {
      const error = new Error("inventory_timeout");
      error.name = "InventoryTimeoutError";
      reject(error);
    }, ms);
    promise.then(
      (value) => {
        clearTimeout(timer);
        resolve(value);
      },
      (reason) => {
        clearTimeout(timer);
        reject(reason);
      },
    );
  });
}
