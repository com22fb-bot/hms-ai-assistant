/**
 * Catálogo centralizado de dominios de remitente (bancos/financieras, tiendas y
 * paqueterías) y señales fuertes de seguridad, para que el dominio del
 * remitente pese más que una palabra suelta del asunto o del cuerpo.
 *
 * Coincidencia por dominio exacto o cualquier subdominio:
 *   evaluanos.banamex.com -> banamex.com, envio.santander.com.mx -> santander.com.mx
 *
 * Solo lectura y determinista: no cambia la taxonomía (mismas 16 áreas).
 */

import type { LifeAreaId } from "./lifeAreas.ts";

/**
 * Bancos, financieras, afores, procesadores de pago y billeteras de los
 * mercados objetivo (México, EE. UU., Canadá y UE).
 */
export const BANK_FINANCE_DOMAINS: readonly string[] = [
  // México
  "banamex.com", "citibanamex.com", "bbva.mx", "bbva.com", "bancomer.com",
  "santander.com.mx", "santander.com", "banorte.com", "hsbc.com.mx", "hsbc.com",
  "scotiabank.com.mx", "scotiabank.com", "inbursa.com", "banregio.com", "afirme.com",
  "bb.com.mx", "banbajio.com.mx", "bancoazteca.com.mx", "bazdigital.com", "bancoppel.com",
  "heybanco.com", "nu.com.mx", "nubank.com.br", "klar.mx", "storicard.com", "uala.com.mx",
  "actinver.com.mx", "gbm.com", "mercadopago.com", "mercadopago.com.mx",
  "paypal.com", "paypal.com.mx", "americanexpress.com", "aexp.com",
  "clip.mx", "payclip.com", "clipcuenta.mx", "stripe.com", "conekta.com", "openpay.mx",
  "kueski.com", "albo.mx", "spinbyoxxo.com.mx",
  // EE. UU. / Canadá / UE
  "chase.com", "jpmorgan.com", "bankofamerica.com", "bofa.com", "wellsfargo.com",
  "citi.com", "citibank.com", "capitalone.com", "discover.com", "usbank.com", "pnc.com",
  "td.com", "tdbank.com", "rbc.com", "bmo.com", "cibc.com", "schwab.com", "fidelity.com",
  "vanguard.com", "wise.com", "revolut.com", "n26.com", "monzo.com",
  "barclays.co.uk", "barclays.com", "lloydsbank.com", "bnpparibas.com", "db.com",
  "ing.com", "ing.es", "caixabank.es", "bancsabadell.com",
];

/** Tiendas y paqueterías: su dominio indica compra/envío, salvo promoción o seguridad. */
export const SHOP_CARRIER_DOMAINS: readonly string[] = [
  "amazon.com", "amazon.com.mx", "amazon.es", "amazon.ca",
  "mercadolibre.com", "mercadolibre.com.mx", "liverpool.com.mx", "walmart.com", "walmart.com.mx",
  "coppel.com", "homedepot.com.mx", "bestbuy.com", "ebay.com", "aliexpress.com", "shein.com",
  "temu.com", "sears.com.mx", "palaciodehierro.com", "costco.com.mx",
  "dhl.com", "dhl.com.mx", "fedex.com", "ups.com", "estafeta.com", "paquetexpress.com.mx",
  "99minutos.com", "usps.com", "correosdemexico.gob.mx",
];

function domainMatches(domain: string, known: string): boolean {
  return domain === known || domain.endsWith("." + known);
}

/** Dominio de la dirección del remitente ("Nombre <a@b.c>" o "a@b.c"); '' si no hay. */
export function senderDomainOf(sender: string | null | undefined): string {
  const value = (sender || "").trim().toLowerCase();
  if (!value) return "";
  const angle = value.match(/<([^<>\s]+@[^<>\s]+)>/);
  const address = angle ? angle[1] : (value.match(/[^\s<>"',;]+@[^\s<>"',;]+/)?.[0] ?? "");
  const domain = address.split("@").pop() ?? "";
  return domain.replace(/[>\s.]+$/, "");
}

export function isBankFinanceDomain(domain: string): boolean {
  return Boolean(domain) && BANK_FINANCE_DOMAINS.some((known) => domainMatches(domain, known));
}

export function isShopCarrierDomain(domain: string): boolean {
  return Boolean(domain) && SHOP_CARRIER_DOMAINS.some((known) => domainMatches(domain, known));
}

const SOCIAL_DOMAINS = [
  "facebookmail.com", "facebook.com", "instagram.com", "linkedin.com", "tiktok.com",
  "twitter.com", "x.com", "whatsapp.com", "pinterest.com", "youtube.com",
];

export function isSocialDomain(domain: string): boolean {
  return Boolean(domain) && SOCIAL_DOMAINS.some((known) => domainMatches(domain, known));
}

function fold(text: string): string {
  return text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
}

/**
 * Seguridad real: el evento es de acceso/cuenta. "La contraseña para abrir el
 * archivo adjunto es tu RFC" (BBVA) NO es seguridad.
 */
const STRONG_SECURITY = new RegExp(
  [
    "alerta de seguridad", "security alert", "inicio de sesion", "iniciaste sesion", "inicio sesion",
    "sign[- ]?in", "new login", "nuevo acceso", "nuevo dispositivo", "new device",
    "codigo de (?:verificacion|seguridad|acceso|un solo uso)", "verification code", "security code",
    "tu codigo", "your code", "codigo de un solo uso", "one[- ]time (?:code|password|passcode)",
    "(?:restablece|restablecer|recuperacion|recuperar|cambiar|cambio|cambi[oa]|olvidaste|reset)\w*\s+(?:de\s+)?(?:tu\s+|your\s+)?(?:contrasena|password)",
    "contrasena (?:cambiada|actualizada|modificada)", "password (?:was )?(?:changed|updated|reset)",
    "verificacion en dos pasos", "two-step", "2-step", "2fa",
    "actividad (?:inusual|sospechosa)", "unusual activity", "suspicious",
    "dispositivo de confianza", "enlace seguro", "magic link", "verifica tu (?:direccion de )?correo",
    "verify your email", "clave de acceso", "passkey", "acceso a tu cuenta", "acceso de terceros",
  ].join("|"),
);

const SECURITY_KINDS = new Set([
  "security_alert", "verification_code", "magic_link", "app_access", "security_copy", "password", "recovery_email",
]);

export function isStrongSecurity(text: string, kind?: string | null): boolean {
  if (kind && SECURITY_KINDS.has(kind)) return true;
  return STRONG_SECURITY.test(fold(text));
}

const SHOP_HIJACKABLE = new Set<LifeAreaId>(["health", "education", "social", "home", "events", "insurance", "travel"]);

export type AreaContext = {
  /** Remitente tal como llega ("Nombre <correo>" o correo). */
  sender?: string | null;
  /** Texto del correo (asunto + resumen) para detectar seguridad real. */
  text?: string | null;
  /** Tipo de evento (insight del backend o explain). */
  kind?: string | null;
};

/**
 * Precedencia por dominio del remitente sobre el área ya calculada
 * (palabras clave o insight del backend):
 *   1. Seguridad real (códigos, alertas de acceso) siempre se queda en Seguridad.
 *   2. Dominio bancario/financiero -> Dinero (incluye encuestas evaluanos.*).
 *   3. Dominio de tienda/paquetería -> Pedidos, salvo Promociones y Seguridad.
 */
export function applySenderDomainPrecedence(area: LifeAreaId, ctx: AreaContext): LifeAreaId {
  const domain = senderDomainOf(ctx.sender);
  if (!domain) return area;
  const bank = isBankFinanceDomain(domain);
  const shop = !bank && isShopCarrierDomain(domain);
  if (!bank && !shop) return area;
  if (area === "security" && isStrongSecurity(ctx.text || "", ctx.kind)) return "security";
  if (bank) return "money";
  // Tienda/paquetería: solo rescata áreas temáticas secuestradas por una palabra
  // suelta; respeta promociones, recibos (Dinero/Facturas) y suscripciones.
  if (SHOP_HIJACKABLE.has(area)) return "orders";
  // Correos de México vive bajo gob.mx, pero sus avisos son de envíos.
  if (area === "government" && domainMatches(domain, "correosdemexico.gob.mx")) return "orders";
  return area;
}
