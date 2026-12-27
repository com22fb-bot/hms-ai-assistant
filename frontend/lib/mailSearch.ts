/**
 * Utilidades de la búsqueda de correos (bandeja MailInbox).
 *
 * Deben coincidir con la normalización del backend
 * (supabase/migrations/20261227_001_search_engine_audit.sql):
 * minúsculas, sin acentos, palabras separadas por espacios y sin signos de
 * puntuación al inicio o al final de cada palabra.
 */

export const MAIL_SEARCH_MAX_LENGTH = 200;
export const MAIL_SEARCH_MAX_TERMS = 10;

const EDGE_PUNCTUATION = /^[.,;:!?¡¿"'()[\]{}<>«»“”‘’]+|[.,;:!?¡¿"'()[\]{}<>«»“”‘’]+$/g;

/** Minúsculas y sin acentos (conserva la longitud carácter a carácter cuando se puede). */
export function foldSearchText(value: string): string {
  return value
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
}

/** Limpia lo que escribió el usuario antes de mandarlo al servidor. */
export function normalizeSearchQuery(value: string): string {
  return value.replace(/\s+/g, " ").trim().slice(0, MAIL_SEARCH_MAX_LENGTH).trim();
}

/** Palabras que se buscarán (máximo 10, igual que el servidor). */
export function searchTerms(query: string): string[] {
  const folded = foldSearchText(normalizeSearchQuery(query));
  if (!folded) return [];
  const pieces = folded.split(/\s+/).slice(0, MAIL_SEARCH_MAX_TERMS);
  const terms = pieces
    .map((piece) => piece.replace(EDGE_PUNCTUATION, ""))
    .filter((term) => term.length > 0);
  if (terms.length > 0) return Array.from(new Set(terms));
  // Solo signos (p. ej. "%"): el servidor lo busca literal.
  return [folded];
}

export interface HighlightSegment {
  text: string;
  hit: boolean;
}

/**
 * Divide un texto en segmentos marcando dónde aparece cada palabra buscada,
 * sin distinguir mayúsculas ni acentos. Devuelve el texto ORIGINAL (con sus
 * acentos) para mostrarlo tal cual.
 */
export function highlightSegments(text: string, query: string): HighlightSegment[] {
  if (!text) return [];
  const terms = searchTerms(query);
  if (terms.length === 0) return [{ text, hit: false }];

  // Mapa de posiciones: cada carácter plegado recuerda su índice original.
  let folded = "";
  const origin: number[] = [];
  let index = 0;
  for (const char of text) {
    const piece = foldSearchText(char);
    for (let i = 0; i < piece.length; i += 1) origin.push(index);
    folded += piece;
    index += char.length;
  }
  origin.push(text.length);

  const ranges: Array<[number, number]> = [];
  for (const term of terms) {
    let from = 0;
    while (from <= folded.length - term.length) {
      const at = folded.indexOf(term, from);
      if (at < 0) break;
      ranges.push([origin[at], origin[at + term.length]]);
      from = at + Math.max(term.length, 1);
    }
  }
  if (ranges.length === 0) return [{ text, hit: false }];

  ranges.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const merged: Array<[number, number]> = [];
  for (const range of ranges) {
    const last = merged[merged.length - 1];
    if (last && range[0] <= last[1]) last[1] = Math.max(last[1], range[1]);
    else merged.push([range[0], range[1]]);
  }

  const segments: HighlightSegment[] = [];
  let cursor = 0;
  for (const [start, end] of merged) {
    if (start > cursor) segments.push({ text: text.slice(cursor, start), hit: false });
    segments.push({ text: text.slice(start, end), hit: true });
    cursor = end;
  }
  if (cursor < text.length) segments.push({ text: text.slice(cursor), hit: false });
  return segments;
}

/**
 * Control de respuestas fuera de orden: cada petición recibe un número y solo
 * la más reciente puede actualizar la pantalla. Evita que una búsqueda lenta
 * anterior pise el resultado de la búsqueda actual.
 */
export function createLatestRequestGuard() {
  let latest = 0;
  return {
    begin(): number {
      latest += 1;
      return latest;
    },
    isLatest(id: number): boolean {
      return id === latest;
    },
    cancelAll(): void {
      latest += 1;
    },
  };
}

export function isAbortError(reason: unknown): boolean {
  return (
    typeof reason === "object" &&
    reason !== null &&
    (reason as { name?: unknown }).name === "AbortError"
  );
}
