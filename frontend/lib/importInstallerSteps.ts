/**
 * Descarga guiada estilo instalador: pasos derivados SOLO del estado real del
 * trabajo (nada simulado) y avisos útiles por paso.
 */

export type InstallerStepId = "connect" | "count" | "download" | "classify" | "cases" | "done";
export const INSTALLER_STEPS: InstallerStepId[] = ["connect", "count", "download", "classify", "cases", "done"];

export type InstallerStatus = {
  phase?: string | null;
  job_status?: string | null;
  active?: unknown;
  resumable?: boolean | null;
  initial_import_complete?: boolean | null;
  progress?: {
    expected?: number | null;
    found?: number | null;
    downloaded?: number | null;
    classified?: number | null;
    created_cases?: number | null;
    processed?: number | null;
    rate_per_min?: number | null;
    eta_seconds?: number | null;
    download_errors?: number | null;
    errors?: number | null;
  } | null;
} | null | undefined;

export type StepState = "done" | "current" | "pending";

export type InstallerView = {
  current: InstallerStepId;
  steps: { id: InstallerStepId; state: StepState }[];
  paused: boolean;
  downloaded: number;
  expected: number;
  percent: number;
};

const n = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : 0);

export function installerView(status: InstallerStatus): InstallerView {
  const p = status?.progress ?? {};
  const jobStatus = String(status?.job_status ?? "").toLowerCase();
  const phase = String(status?.phase ?? "");
  const found = n(p.found);
  const downloaded = n(p.downloaded);
  const classified = n(p.classified);
  const cases = n(p.created_cases);
  const expected = n(p.expected);
  const active = Boolean(status?.active);
  const paused = !active && (jobStatus === "paused" || (phase === "failed" && Boolean(status?.resumable)));

  let current: InstallerStepId;
  if (!active && (jobStatus === "completed" || phase === "ready")) current = "done";
  else if (phase === "classifying") current = cases > 0 || classified > 0 ? "cases" : "classify";
  else if (active && jobStatus === "queued" && found === 0) current = "connect";
  else if (active && found === 0 && downloaded === 0) current = "count";
  else if (active) current = "download";
  else if (paused) current = found > 0 || downloaded > 0 ? "download" : "connect";
  else current = "connect";

  const index = INSTALLER_STEPS.indexOf(current);
  const steps = INSTALLER_STEPS.map((id, i) => ({
    id,
    state: (current === "done" || i < index ? "done" : i === index ? "current" : "pending") as StepState,
  }));
  const processed = Math.max(found, downloaded);
  const percent = expected > 0 ? Math.min(100, Math.round((processed * 100) / expected)) : current === "done" ? 100 : 0;
  return { current, steps, paused, downloaded: processed, expected, percent };
}

/**
 * Tiempo restante solo cuando el ritmo real es estable: al menos 3 lecturas,
 * avance real y variaciones de ritmo menores al 35 %.
 */
export type RateSample = { at: number; processed: number };

export function stableEtaSeconds(samples: RateSample[], expected: number): number | null {
  if (samples.length < 3 || expected <= 0) return null;
  const recent = samples.slice(-4);
  const rates: number[] = [];
  for (let i = 1; i < recent.length; i += 1) {
    const dt = (recent[i].at - recent[i - 1].at) / 1000;
    const dp = recent[i].processed - recent[i - 1].processed;
    if (dt <= 0) continue;
    rates.push(dp / dt);
  }
  if (rates.length < 2 || rates.some((r) => r <= 0)) return null;
  const avg = rates.reduce((a, b) => a + b, 0) / rates.length;
  if (rates.some((r) => Math.abs(r - avg) / avg > 0.35)) return null;
  const last = recent[recent.length - 1].processed;
  if (last >= expected) return 0;
  return Math.round((expected - last) / avg);
}

export type InstallerLang = "es" | "en";

export function installerLang(language: string | null | undefined): InstallerLang {
  return language === "es" ? "es" : "en";
}

type StepCopy = { title: string; detail: string };

export const STEP_COPY: Record<InstallerLang, Record<InstallerStepId, StepCopy>> = {
  es: {
    connect: { title: "Conectando de forma segura con tu correo", detail: "Solo lectura: confirmamos el acceso sin tocar tus correos." },
    count: { title: "Contando tus mensajes", detail: "Así sabemos cuánto falta y te mostramos un avance real." },
    download: { title: "Descargando mensajes", detail: "Guardamos una copia para ordenarla; en tu buzón todo sigue igual." },
    classify: { title: "Clasificando con la IA de Donexto", detail: "Separamos pagos, pedidos, seguridad, familia y lo demás." },
    cases: { title: "Creando tus casos", detail: "Juntamos lo relacionado para que veas qué atender primero." },
    done: { title: "Listo", detail: "Tu correo ya está ordenado por lo que importa." },
  },
  en: {
    connect: { title: "Connecting securely to your mail", detail: "Read-only: we confirm access without touching your emails." },
    count: { title: "Counting your messages", detail: "So we know how much is left and can show real progress." },
    download: { title: "Downloading messages", detail: "We save a copy to organize it; your mailbox stays exactly as it is." },
    classify: { title: "Sorting with Donexto AI", detail: "We separate payments, orders, security, family and the rest." },
    cases: { title: "Creating your cases", detail: "We group related emails so you see what to handle first." },
    done: { title: "Done", detail: "Your mail is now organized by what matters." },
  },
};

export const NOTICES: Record<InstallerLang, Record<InstallerStepId, string[]>> = {
  es: {
    connect: [
      "Donexto nunca borra, mueve ni marca tus correos.",
      "La conexión con tu correo es cifrada y de solo lectura.",
    ],
    count: [
      "Puedes cerrar la app; la descarga sigue en nuestros servidores. Al volver verás tu avance.",
      "Contamos solo lo que existe hoy; los correos nuevos seguirán llegando normal.",
    ],
    download: [
      "Los correos repetidos se omiten automáticamente.",
      "Si tu proveedor se pone lento, reintentamos solos.",
      "Puedes cerrar la app; la descarga sigue en nuestros servidores. Al volver verás tu avance.",
    ],
    classify: [
      "La IA de Donexto solo lee lo necesario para ordenar; no comparte tu correo.",
      "Pagos, pedidos, seguridad y familia quedan arriba.",
    ],
    cases: [
      "Cada caso reúne los correos de un mismo asunto, como un pedido o un recibo.",
      "Pronto verás qué necesita tu atención hoy y qué puede esperar.",
    ],
    done: [
      "Listo: revisa tus casos y empieza por lo más importante.",
    ],
  },
  en: {
    connect: [
      "Donexto never deletes, moves or labels your emails.",
      "The connection to your mail is encrypted and read-only.",
    ],
    count: [
      "You can close the app; the download continues on our servers. You'll see your progress when you come back.",
      "We only count what's there today; new emails keep arriving as usual.",
    ],
    download: [
      "Duplicate emails are skipped automatically.",
      "If your provider slows down, we retry on our own.",
      "You can close the app; the download continues on our servers. You'll see your progress when you come back.",
    ],
    classify: [
      "Donexto AI only reads what's needed to organize; it never shares your mail.",
      "Payments, orders, security and family go to the top.",
    ],
    cases: [
      "Each case gathers the emails about one thing, like an order or a receipt.",
      "Soon you'll see what needs your attention today and what can wait.",
    ],
    done: ["Done: check your cases and start with what matters most."],
  },
};

export const INSTALLER_TEXT: Record<InstallerLang, Record<string, string>> = {
  es: {
    of: "de",
    eta: "Faltan ~{t}",
    paused: "La descarga está en pausa. Lo ya descargado está a salvo.",
    retrying: "Tu correo respondió lento; reintentando solos…",
    stepsLabel: "Pasos de la descarga",
  },
  en: {
    of: "of",
    eta: "~{t} left",
    paused: "The download is paused. What was already downloaded is safe.",
    retrying: "Your mail responded slowly; retrying on our own…",
    stepsLabel: "Download steps",
  },
};

export function formatEta(seconds: number, lang: InstallerLang): string {
  if (seconds < 60) return lang === "es" ? "menos de 1 min" : "less than 1 min";
  const m = Math.round(seconds / 60);
  if (m < 60) return m + " min";
  return Math.floor(m / 60) + " h " + (m % 60) + " min";
}

// Las notificaciones push de la descarga están apagadas: nunca prometemos un aviso.
export const CLOSE_APP_NOTICE: Record<string, string> = {
  es: "Puedes cerrar la app; la descarga sigue en nuestros servidores. Al volver verás tu avance.",
  en: "You can close the app; the download continues on our servers. You'll see your progress when you come back.",
  fr: "Vous pouvez fermer l'application ; le téléchargement continue sur nos serveurs. À votre retour, vous retrouverez votre progression.",
  it: "Puoi chiudere l'app; il download continua sui nostri server. Quando torni vedrai i tuoi progressi.",
  pt: "Você pode fechar o app; o download continua nos nossos servidores. Ao voltar, você verá seu progresso.",
};

export function installerNotice(language: string | null | undefined, step: InstallerStepId, tick: number): string {
  const lang = installerLang(language);
  const notices = NOTICES[lang][step];
  const notice = notices[tick % notices.length];
  if (notice === CLOSE_APP_NOTICE[lang]) {
    return CLOSE_APP_NOTICE[String(language ?? "")] ?? CLOSE_APP_NOTICE.en;
  }
  return notice;
}
