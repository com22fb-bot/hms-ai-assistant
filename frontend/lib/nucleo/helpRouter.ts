/**
 * Enrutador local de "Pregunta a Donexto": distingue ayuda de uso y búsqueda
 * de correos. No usa red ni modelos de lenguaje.
 */
import { HELP_ENTRIES, helpEntry, type HelpEntry } from "./helpKb.ts";

export type InstallPlatformId = "android" | "ios" | "windows" | "mac" | "inapp";

export const INSTALL_CHOICES: Array<{ id: string; platform: InstallPlatformId }> = [
  { id: "installAndroid", platform: "android" },
  { id: "installIos", platform: "ios" },
  { id: "installWindows", platform: "windows" },
  { id: "installMac", platform: "mac" },
  { id: "installInApp", platform: "inapp" },
];

export function detectInstallPlatform(userAgent: string, maxTouchPoints = 0): InstallPlatformId {
  if (/WhatsApp|FBAN|FBAV|FB_IAB|Instagram|Messenger|Line\/|TikTok|musical_ly|; wv\)/i.test(userAgent)) return "inapp";
  if (/iPhone|iPad|iPod/i.test(userAgent) || (/Macintosh/i.test(userAgent) && maxTouchPoints > 1)) return "ios";
  if (/Android/i.test(userAgent)) return "android";
  if (/Macintosh|Mac OS X/i.test(userAgent)) return "mac";
  return "windows";
}

export function installIdFor(platform: InstallPlatformId): string {
  return INSTALL_CHOICES.find((c) => c.platform === platform)?.id ?? "installWindows";
}

const ABBR: Record<string, string> = {
  q: "que", k: "que", ke: "que", kq: "que", xq: "porque", xke: "porque", pq: "porque", porq: "porque",
  x: "por", pa: "para", pra: "para", d: "de", dl: "del", tmb: "tambien", tb: "tambien",
  cel: "celular", cels: "celular", telefono: "celular", movil: "celular", smartphone: "celular",
  phone: "celular", mobile: "celular", tel: "celular",
  app: "app", apps: "app", aplicacion: "app", aplicaciones: "app", aplicacionn: "app", apli: "app", programa: "app", application: "app",
  instlar: "instalar", instalr: "instalar", inslatar: "instalar", istallar: "instalar",
  config: "configurar", configuracion: "configurar", configuraciones: "configurar", ajustes: "configurar", ajuste: "configurar", settings: "configurar",
  notis: "notificacion", notif: "notificacion", notifs: "notificacion",
  correo: "correo", correos: "correo", email: "correo", emails: "correo", mail: "correo", mails: "correo",
  xfa: "", plis: "", pls: "", porfa: "", porfavor: "", please: "",
  cm: "como", komo: "como", cmo: "como",
  dnd: "donde", onde: "onde",
  info: "informacion",
  iphone: "iphone", ipad: "iphone", ios: "iphone", aifon: "iphone",
  macbook: "mac", macos: "mac", imac: "mac",
  pc: "windows", computadora: "windows", computador: "windows", ordenador: "windows", laptop: "windows",
  hotmail: "outlook", microsoft: "outlook",
  gogle: "google",
  pass: "contrasena", password: "contrasena", clave: "contrasena", contras: "contrasena",
};

const GROUPS: Record<string, string> = {
  instalar: "instalar instalo instalas instala instalamos instalen instalare instalado instalada instalacion instalaciones instalarla instalarlo instalarmela install installs installing installation instalacion",
  desinstalar: "desinstalar desinstalo desinstala desinstalacion uninstall",
  conectar: "conectar conecto conectas conecta conecte conectado conectada conexion vincular vinculo vincula vinculacion enlazar enlazo enlaza agregar agrego agrega agregar anadir anado connect connecting connection link add",
  desconectar: "desconectar desconecto desconecta desvinculo desvincular desvincular desvinculacion revocar revoco disconnect revoke",
  eliminar: "eliminar elimino elimina eliminacion borrar borro borra borrado delete remove quitar quito quita",
  correo: "mensaje mensajes",
  buscar: "buscar busco busca busque buscarlo encontrar encuentro encuentra encontrar encontrar localizar search find",
  posponer: "posponer pospongo pospon pospone pospuesto pospuestos pospuesta pospuestas pospones aplazar aplazo aplaza diferir recordar recordatorio recordatorios recuerda snooze snoozed postpone",
  hecho: "hecho hechos terminar termino terminado terminados completar completo completado completados resolver resuelvo resuelto resueltos done complete",
  descartar: "descartar descarto descarta descartado descartados descartada ignorar ignoro dismiss",
  reabrir: "reabrir reabro reabre reabierto reabiertos recuperar recupero reopen restore",
  actualizar: "actualizar actualizo actualiza actualizacion actualizaciones actualizarse sincronizar sincronizo sincroniza sincronizacion refrescar refresco update sync synchronize refresh",
  descargar: "descargar descargo descarga descargas descargando descargado download",
  importar: "importar importo importa importacion import",
  cambiar: "cambiar cambio cambia cambie modificar modifico change",
  activar: "activar activo activa activacion encender prender enable activate turnon",
  desactivar: "desactivar desactivo desactiva apagar apago disable deactivate",
  ocultar: "ocultar oculto oculta esconder escondo hide",
  notificacion: "notificacion notificaciones notificar avisos aviso notificaciones notification notifications push",
  regla: "regla reglas rule rules",
  cuenta: "cuenta cuentas account",
  pendiente: "pendiente pendientes tarea tareas todo todos pendientes",
  categoria: "categoria categorias area areas category categories",
  alerta: "alerta alertas alarma alarmas campana campanita alert alerts",
  agenda: "agenda calendario calendar",
  tema: "tema temas theme themes",
  idioma: "idioma idiomas lenguaje language",
  sesion: "sesion session",
  salir: "salir salgo salirme logout",
  privacidad: "privacidad privacy",
  historial: "historial historico historicos history",
  antiguo: "antiguo antiguos antigua antiguas viejo viejos vieja viejas old",
  instalar_: "",
  ver: "ver veo vemos mirar mostrar muestra muestrame abrir abro abre ver view see open show",
  leer: "leer leo lee leerme leerlo read",
  escuchar: "escuchar escucho escucha listen",
  voz: "voz voices voice",
  ayuda: "ayuda ayudame ayudarme ayudenme help",
  pago: "pago pagos cobrar cargos cargo pagos payments payment",
  pedido: "pedido pedidos compra compras paquete paquetes order orders",
  suscripcion: "suscripcion suscripciones membresia membresias subscription subscriptions",
  familia: "familia familiar familiares family",
  seguridad: "seguridad security",
  instalar__: "",
};

const CANON = new Map<string, string>();
for (const [canon, words] of Object.entries(GROUPS)) {
  if (canon.endsWith("_")) continue;
  for (const w of words.split(/\s+/)) if (w && !CANON.has(w)) CANON.set(w, canon);
}

const STOP = new Set((
  "a al algo algun alguna algunos ante aqui asi aun cada como con cual cuales cuando de del desde donde el ella ellos en entre era es esa ese eso esta estan este esto estos " +
  "hay la las le les lo los mas me mi mis mucho muy o para pero por porque puedo puede pueden puedo podria podrias que quiero quisiera necesito se si sin su sus te tengo ti tu tus un una uno unos unas y ya yo " +
  "hago hacer hace haces funciona funcionan sirve sirven uso usar utilizo " +
  "the an to of in on for is are do does did i my me you your can could how what where when why want need it this that and or with please " +
  "donexto hola buenas buenos dias tardes gracias favor " +
  "le la les je des du il di che"
).split(/\s+/));

function plain(text: string): string {
  return text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
}

export function normalizeQuestion(text: string): string[] {
  const base = plain(text)
    .replace(/\be[\s-]?mails?\b/g, " correo ")
    .replace(/\bi[\s-]?phone\b/g, " iphone ")
    .replace(/\bi[\s-]?cloud\b/g, " icloud ")
    .replace(/\bwhats[\s-]?app\b/g, " whatsapp ")
    .replace(/\bplay[\s-]?store\b/g, " play store ")
    .replace(/[^a-z0-9+]+/g, " ")
    .trim();
  if (!base) return [];
  const out: string[] = [];
  for (const word of base.split(" ")) {
    let mapped = Object.prototype.hasOwnProperty.call(ABBR, word) ? ABBR[word] : word;
    if (mapped === word && word.length >= 6 && !rawWords().has(word)) {
      const fixed = correct(word);
      if (fixed) mapped = Object.prototype.hasOwnProperty.call(ABBR, fixed) ? ABBR[fixed] : fixed;
    }
    if (mapped) out.push(mapped);
  }
  return out;
}

let raw: Set<string> | null = null;
function rawWords(): Set<string> {
  if (!raw) {
    raw = new Set<string>([...Object.keys(ABBR), ...CANON.keys(), ...STOP]);
    for (const entry of HELP_ENTRIES) {
      for (const phrase of [...entry.strong, ...entry.weak, entry.copy.es.title, entry.copy.en.title]) {
        for (const w of plain(phrase).split(/[^a-z0-9+]+/)) if (w) raw.add(w);
      }
    }
  }
  return raw;
}

function correct(word: string): string | null {
  const max = word.length >= 9 ? 2 : 1;
  let best: string | null = null;
  let bestDistance = 3;
  for (const candidate of rawWords()) {
    if (candidate.length < 5 || Math.abs(candidate.length - word.length) > max) continue;
    const d = distance(word, candidate);
    if (d <= max && d < bestDistance) {
      best = candidate;
      bestDistance = d;
    }
  }
  return best;
}

const KEEP = new Set(["windows", "ios", "macos", "whatsapp", "gmail", "yahoo", "outlook", "icloud", "iphone", "android", "edge", "chrome", "safari"]);

function stem(word: string): string {
  if (KEEP.has(word)) return word;
  const c = CANON.get(word);
  if (c) return c;
  if (word.length > 5 && word.endsWith("ciones")) return word.slice(0, -6) + "cion";
  if (word.length > 4 && word.endsWith("es") && /[rndl]es$/.test(word)) return word.slice(0, -2);
  if (word.length > 4 && word.endsWith("s") && !word.endsWith("ss")) return word.slice(0, -1);
  return word;
}

function meaningful(words: string[]): string[] {
  return words.filter((w) => !STOP.has(w)).map(stem);
}

/** Distancia con transposición de letras vecinas. */
function distance(a: string, b: string): number {
  if (a === b) return 0;
  const m = a.length, n = b.length;
  if (Math.abs(m - n) > 2) return 3;
  const d: number[][] = Array.from({ length: m + 1 }, () => new Array<number>(n + 1).fill(0));
  for (let i = 0; i <= m; i++) d[i][0] = i;
  for (let j = 0; j <= n; j++) d[0][j] = j;
  for (let i = 1; i <= m; i++) {
    for (let j = 1; j <= n; j++) {
      d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) d[i][j] = Math.min(d[i][j], d[i - 2][j - 2] + 1);
    }
  }
  return d[m][n];
}

type Phrase = { words: string[]; strong: boolean };
let index: Array<{ entry: HelpEntry; phrases: Phrase[] }> | null = null;
let vocab = new Set<string>();

function buildIndex() {
  if (index) return index;
  index = HELP_ENTRIES.filter((entry) => !entry.hoverOnly).map((entry) => {
    const phrases: Phrase[] = [];
    const add = (text: string, strong: boolean) => {
      const words = meaningful(normalizeQuestion(text));
      if (words.length) phrases.push({ words, strong });
    };
    entry.strong.forEach((p) => add(p, true));
    entry.weak.forEach((p) => add(p, false));
    add(entry.copy.es.title, false);
    add(entry.copy.en.title, false);
    return { entry, phrases };
  });
  vocab = new Set(index.flatMap((i) => i.phrases.flatMap((p) => p.words)));
  return index;
}

function same(a: string, b: string): number {
  if (a === b) return 1;
  if (a.length < 4 || b.length < 4) return 0;
  if (vocab.has(a) && vocab.has(b)) return 0;
  const max = a.length >= 8 && b.length >= 8 ? 2 : a.length >= 5 && b.length >= 5 ? 1 : 0;
  if (!max) {
    // Palabras de 4 letras: solo transposición (ej. "yaho" no).
    return 0;
  }
  return distance(a, b) <= max ? 0.82 : 0;
}

export type HelpContext = { topic: string | null; question: string } | null;
export type RouteKind = "help" | "mail" | "ambiguous" | "unknown";
export type HelpRoute = {
  kind: RouteKind;
  entries: HelpEntry[];
  suggestions: HelpEntry[];
  query: string;
  mailQuery: string;
  context: HelpContext;
  followUp: boolean;
};

const INTENT = new Set("como donde puedo podria ayuda ayudame quiero necesito funciona sirve funciona que para how where can help what why cual porque explicar explicame ensename".split(" "));

function platformIn(words: string[]): InstallPlatformId | null {
  if (words.some((w) => ["whatsapp", "facebook", "instagram", "messenger", "tiktok"].includes(w))) return "inapp";
  if (words.includes("iphone")) return "ios";
  if (words.includes("android") || words.includes("samsung") || words.includes("galaxy")) return "android";
  if (words.includes("mac")) return "mac";
  if (words.includes("windows") || words.includes("edge")) return "windows";
  return null;
}

function providerIn(words: string[]): string | null {
  if (words.includes("gmail") || words.includes("google")) return "connectGmail";
  if (words.includes("yahoo")) return "connectYahoo";
  if (words.includes("outlook") || words.includes("live")) return words.includes("outlook") ? "connectOutlook" : null;
  if (words.includes("icloud") || words.includes("apple")) return words.includes("icloud") ? "connectIcloud" : null;
  return null;
}

function isInstallTopic(id: string | null | undefined): boolean {
  return Boolean(id && (id === "install" || id.startsWith("install")));
}
function isConnectTopic(id: string | null | undefined): boolean {
  return Boolean(id && (id.startsWith("connect") || id === "appPassword"));
}

function explicitMail(words: string[]): boolean {
  const s = words.join(" ");
  if (/^(como|donde|how|where)\b/.test(s) && /\b(buscar|busco|buscarlo|encontrar|encuentro|search|find)\b/.test(s) && !/\b(de|del|from)\s+\w+/.test(s.replace(/\b(de|del)\s+(correo)\b/g, ""))) {
    return false;
  }
  if (/\b(buscar|busco|busca|encuentra|encontrar|muestrame|muestra|filtra|filtrar|search|find|show)\b.*\b(correo|emails?)\b/.test(s)) {
    // "buscar email novo" (portugués) = traer correo nuevo.
    if (/\bcorreo (novo|novos|nuevo|nuevos)\b/.test(s) && words.length <= 3) return false;
    return true;
  }
  if (/\ben (mis|mi) (correo|buzon)\b|\bin my (correo|inbox)\b/.test(s)) return true;
  if (/^(correo|correos)\s+(de|del|sobre|from|about)\b/.test(s)) return true;
  if (/\b(tengo|hay|llego|llegaron|recibi)\b.*\bcorreo\b.*\b(de|del|sobre)\b/.test(s)) return true;
  return false;
}

export function cleanMailQuery(text: string): string {
  const cleaned = text
    .replace(/[¿?¡!]/g, " ")
    .replace(/^\s*(por favor\s+)?(busca|buscar|búscame|buscame|búsca|encuentra|encontrar|muéstrame|muestrame|muestra|search|find|show)(\s+me)?\s+/i, "")
    .replace(/^(en\s+)?(mis|mi|los|el|un|una|unos|unas|todos los)?\s*(correos?|e-?mails?|mensajes?)(\s+electr[oó]nicos?)?\s*/i, "")
    .replace(/^(de|del|sobre|from|about|con)\s+/i, "")
    .replace(/\s+en\s+(mis|mi)\s+(correos?|buz[oó]n)\s*$/i, "")
    .replace(/\s+/g, " ")
    .trim();
  return cleaned || text.trim();
}

const DEFAULT_SUGGESTIONS = ["install", "today", "pending", "connectMail", "done", "notifications"];

export function suggestionsForScreen(view: string, settingsTab?: string): string[] {
  if (view === "settings") {
    switch (settingsTab) {
      case "account": return ["deleteAccount", "language", "plan", "logout"];
      case "mail": return ["connectMail", "connectYahoo", "refreshMail", "importMail"];
      case "notifications": return ["notifications", "disableNotifications", "sound"];
      case "appearance": return ["theme", "install", "hideNexto", "listen"];
      case "privacy": return ["privacy", "readOnly", "deleteAccount"];
      case "alerts": return ["rules", "deleteRule", "alerts"];
      default: return ["settings", "theme", "connectMail"];
    }
  }
  switch (view) {
    case "pending": return ["pending", "snooze", "dismiss", "reopen", "history"];
    case "agenda": return ["agenda", "snooze", "notifications"];
    case "mail": return ["mailSearch", "mailFilters", "favorites", "classify", "refreshMail"];
    case "categories": return ["areas", "family", "orders", "money"];
    case "alerts": return ["alerts", "rules", "notifications"];
    default: return ["today", "install", "pending", "done", "refreshMail"];
  }
}

function entries(ids: string[]): HelpEntry[] {
  const seen = new Set<string>();
  const out: HelpEntry[] = [];
  for (const id of ids) {
    const e = helpEntry(id);
    if (e && !seen.has(id)) { seen.add(id); out.push(e); }
  }
  return out;
}

type Scored = { entry: HelpEntry; score: number; covered: Set<number>; strong: boolean };

function scoreAll(words: string[]): Scored[] {
  const q = meaningful(words);
  if (!q.length) return [];
  const out: Scored[] = [];
  for (const { entry, phrases } of buildIndex()) {
    let best = 0;
    let bestCovered = new Set<number>();
    let bestStrong = false;
    let extra = 0;
    for (const phrase of phrases) {
      const covered = new Set<number>();
      let total = 0;
      let ok = true;
      for (const pw of phrase.words) {
        let match = -1;
        let value = 0;
        for (let i = 0; i < q.length; i++) {
          const v = same(q[i], pw);
          if (v > value && (!covered.has(i) || v === 1)) {
            if (!covered.has(i)) { match = i; value = v; }
          }
          if (v === 1 && !covered.has(i)) break;
        }
        if (match < 0) { ok = false; break; }
        covered.add(match);
        total += value;
      }
      if (!ok) continue;
      const coverage = covered.size / q.length;
      let score = total * 3 + (phrase.words.length > 1 ? 2 : 0) + coverage * 4;
      if (!phrase.strong) score -= 2.5;
      if (score > best) {
        extra += best > 0 ? 0.25 : 0;
        best = score;
        bestCovered = covered;
        bestStrong = phrase.strong;
      } else {
        extra += 0.15;
      }
    }
    if (best > 0) out.push({ entry, score: best + Math.min(extra, 1), covered: bestCovered, strong: bestStrong });
  }
  return out.sort((a, b) => b.score - a.score);
}

function result(kind: RouteKind, ids: string[], query: string, previous: HelpContext, opts: Partial<HelpRoute> = {}): HelpRoute {
  const found = entries(ids);
  return {
    kind,
    entries: found,
    suggestions: [],
    query,
    mailQuery: query,
    context: found[0] && kind !== "mail" ? { topic: found[0].id, question: query } : previous,
    followUp: false,
    ...opts,
  };
}

export function routeQuestion(
  text: string,
  previous: HelpContext = null,
  platform: InstallPlatformId = "android",
  screen = "today",
): HelpRoute {
  const query = text.trim();
  const words = normalizeQuestion(query);
  const fallback = () => entries([...suggestionsForScreen(screen), ...DEFAULT_SUGGESTIONS].slice(0, 5));
  if (!words.length) return result("unknown", [], query, previous, { suggestions: fallback() });

  if (explicitMail(words)) {
    return result("mail", [], query, previous, { mailQuery: cleanMailQuery(query) });
  }

  const q = meaningful(words);
  const plat = platformIn(words);
  const provider = providerIn(words);
  const joined = words.join(" ");

  // Repreguntas: "¿y en iPhone?", "¿y en Windows?", "¿y con Yahoo?"
  const followMarker = /^(y|e|o|and|or|en|para|con|ahora|tambien|what about|and in|in|on)\b/.test(joined);
  if (previous?.topic && q.length <= 3) {
    const onlyContext = q.every((w) => ["iphone", "android", "mac", "windows", "edge", "chrome", "safari", "celular", "samsung", "galaxy", "whatsapp", "facebook", "instagram", "gmail", "google", "yahoo", "outlook", "icloud", "apple"].includes(w));
    if (onlyContext && (followMarker || q.length > 0)) {
      if (isInstallTopic(previous.topic)) {
        const id = plat ? installIdFor(plat) : previous.topic;
        return result("help", [id], query, previous, { followUp: true });
      }
      if ((previous.topic === "uninstall" || previous.topic === "updateApp" || previous.topic === "notifications" || previous.topic === "disableNotifications") && plat) {
        const id = previous.topic === "notifications" && plat === "ios" ? "installIos" : previous.topic;
        return result("help", [id], query, previous, { followUp: true });
      }
      if (isConnectTopic(previous.topic) && provider) {
        return result("help", [provider], query, previous, { followUp: true });
      }
    }
  }

  // Instalación: detectar antes que otras coincidencias.
  const has = (w: string) => q.some((x) => same(x, w) > 0);
  const installWord = has("instalar");
  const uninstallWord = has("desinstalar");
  const store = /\b(google play|play store|app store|appstore|tienda de aplicaciones)\b/.test(joined);
  const downloadApp = (has("descargar") || q.includes("bajar") || q.includes("bajo")) && (q.includes("app") || words.includes("donexto")) && !q.includes("correo");
  const homeScreen = /\b(pantalla principal|pantalla de inicio|agregar a inicio|anadir a inicio|home screen|dock)\b/.test(joined);
  const otherProduct = q.some((w) => ["telmex", "netflix", "amazon", "cfe", "banco"].includes(w));

  if (uninstallWord && !otherProduct) return result("help", ["uninstall"], query, previous);
  if ((installWord || store || downloadApp || homeScreen) && !otherProduct) {
    if (plat) return result("help", [installIdFor(plat)], query, previous);
    if (q.includes("celular")) return result("help", [platform === "ios" ? "installIos" : "installAndroid"], query, previous);
    const kind: RouteKind = q.length === 1 && !words.some((w) => INTENT.has(w)) ? "ambiguous" : "help";
    return result("help", [installIdFor(platform)], query, previous, kind === "ambiguous" ? { kind: "ambiguous" } : {});
  }
  if (plat === "inapp" && q.every((w) => ["whatsapp", "facebook", "instagram", "messenger", "tiktok", "ver", "app"].includes(w))) {
    return result("help", ["installInApp"], query, previous);
  }

  // Conexión de proveedores.
  const connecting = has("conectar") || has("contrasena");
  if (provider && connecting && !has("desconectar")) {
    return result("help", [provider, ...(provider === "connectGmail" ? [] : [])], query, previous);
  }

  // Actualizar la app vs. actualizar el correo.
  if (has("actualizar") && q.some((w) => w === "app") && !q.includes("correo")) {
    return result("help", ["updateApp"], query, previous);
  }

  // Privacidad: ¿Donexto borra, envía o mueve mis correos?
  if (words.includes("donexto") && q.includes("correo") && q.some((w) => ["eliminar", "enviar", "envia", "enviar", "mover", "mueve", "leer", "vend", "vende"].includes(w)) && !has("desconectar")) {
    return result("help", ["readOnly"], query, previous);
  }

  const scored = scoreAll(words);
  const intent = words.some((w) => INTENT.has(w) || w === "cuanto" || w === "cuantos" || w === "cuanta");
  const top = scored[0];

  if (!top) {
    // Si parece una búsqueda de correo, conserva la búsqueda; si no, sugiere temas.
    // Un término sin forma de pregunta (p. ej. «factura de luz») busca en los correos.
    if (!intent) return result("mail", [], query, previous, { suggestions: fallback() });
    return result("unknown", [], query, previous, { suggestions: fallback(), mailQuery: query });
  }

  const unexplained = q.filter((_, i) => !top.covered.has(i));
  const generic = new Set(["app", "ver", "ayuda", "correo", "ahora", "aqui", "favor", "por", "paso", "pasos", "manera", "forma", "opcion", "boton", "seccion", "celular", "mi"]);
  const extra = unexplained.filter((w) => !generic.has(w));

  // Palabras ajenas a la ayuda (remitentes, empresas) indican búsqueda de correo.
  if (extra.length > 0) {
    const foreign = extra.filter((w) => !vocab.has(w));
    if (foreign.length > 0 && (!intent || foreign.length >= 2 || otherProduct)) {
      if (!intent) return result("mail", [], query, previous, { suggestions: fallback() });
      return result("ambiguous", scored.slice(0, 2).map((s) => s.entry.id), query, previous);
    }
  }

  // Una sola palabra débil o un tema que también puede ser correo.
  const ranked = scored.filter((s) => s.score >= top.score * 0.72).slice(0, 3);
  const ids = ranked.map((s) => s.entry.id);

  const mailTopics = new Set(["orders", "money", "subs", "family", "work", "travel", "government", "insurance", "security", "pricing", "inbox", "agenda", "history", "attachments", "today", "pending", "alerts"]);
  if (!intent && (mailTopics.has(top.entry.id) || q.length === 1)) {
    return result("ambiguous", ids, query, previous);
  }
  if (!top.strong && !intent) {
    return result("ambiguous", ids, query, previous);
  }
  return result("help", ids, query, previous);
}
