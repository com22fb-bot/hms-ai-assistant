/**
 * Traducción bajo demanda solo cuando el correo está en un idioma distinto al preferido (26. 9.9).
 * La detección inicial corre en local sin llamadas externas; la traducción real se pide
 * únicamente si el usuario hace clic y el idioma detectado difiere del preferido.
 */

export type SupportedTranslationLang = "es" | "en" | "fr" | "pt" | "it" | "de";

const STOPWORDS: Record<SupportedTranslationLang, ReadonlySet<string>> = {
  es: new Set(["el", "la", "los", "las", "de", "del", "que", "por", "para", "con", "una", "tu", "tus", "hola", "gracias", "pedido", "pago", "factura", "cuenta", "correo", "entrega", "confirmacion", "confirmación", "hemos", "recibido"]),
  en: new Set(["the", "and", "your", "you", "for", "with", "that", "this", "from", "have", "has", "been", "will", "please", "thank", "thanks", "order", "payment", "invoice", "account", "delivery", "shipped", "hello", "dear", "receipt"]),
  fr: new Set(["le", "la", "les", "des", "une", "vous", "votre", "pour", "avec", "dans", "nous", "merci", "bonjour", "commande", "facture", "paiement", "compte", "livraison", "veuillez"]),
  pt: new Set(["voce", "você", "seu", "sua", "para", "com", "uma", "obrigado", "ola", "olá", "pedido", "pagamento", "fatura", "conta", "entrega", "nao", "não", "enviado"]),
  it: new Set(["il", "gli", "della", "delle", "per", "con", "una", "grazie", "ciao", "gentile", "ordine", "pagamento", "fattura", "spedizione", "consegna", "abbiamo", "ricevuto"]),
  de: new Set(["der", "die", "das", "und", "fur", "für", "mit", "ihre", "ihr", "sie", "bitte", "danke", "hallo", "bestellung", "zahlung", "rechnung", "konto", "lieferung"]),
};

const WORD_RE = /[a-zA-Záéíóúüñçàèìòùâêîôûãõäöß]+/g;

export function normalizeLangCode(code: string | null | undefined): SupportedTranslationLang {
  const primary = String(code ?? "").trim().toLowerCase().replace("_", "-").split("-")[0];
  if (primary === "es" || primary === "en" || primary === "fr" || primary === "pt" || primary === "it" || primary === "de") {
    return primary;
  }
  return "es";
}

export function detectLanguageHint(text: string | null | undefined): SupportedTranslationLang | "unknown" {
  const raw = String(text ?? "").trim().toLowerCase();
  if (!raw) return "unknown";
  const tokens = raw.match(WORD_RE) ?? [];
  if (tokens.length < 3) return "unknown";
  const scores: Record<SupportedTranslationLang, number> = { es: 0, en: 0, fr: 0, pt: 0, it: 0, de: 0 };
  for (const token of tokens.slice(0, 300)) {
    for (const lang of Object.keys(STOPWORDS) as SupportedTranslationLang[]) {
      if (STOPWORDS[lang].has(token)) scores[lang] += 1;
    }
  }
  if (/[ñ¿¡]/.test(raw)) scores.es += 2;
  if (/[ãõ]/.test(raw)) scores.pt += 2;
  if (/[ßäö]/.test(raw)) scores.de += 2;

  const ranked = (Object.entries(scores) as Array<[SupportedTranslationLang, number]>).sort((a, b) => b[1] - a[1]);
  const [bestLang, bestScore] = ranked[0];
  return bestScore >= 2 ? bestLang : "unknown";
}

export function shouldOfferTranslation(text: string | null | undefined, preferredLanguage: string): boolean {
  const detected = detectLanguageHint(text);
  if (detected === "unknown") return false;
  return detected !== normalizeLangCode(preferredLanguage);
}

export type MessageTranslationResult = {
  status: string;
  message_id: string;
  translated: boolean;
  skipped_reason: string | null;
  source_language: string;
  target_language: string;
  subject: string;
  body_text: string;
};

export function translationEndpoint(messageId: string): string {
  return `/api/hms/messages/stored/${encodeURIComponent(messageId)}/translate`;
}
