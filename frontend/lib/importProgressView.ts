/**
 * DON-105: panel «Descarga de tu correo» estilo Apple.
 * Traduce el estado REAL del trabajo a una sola vista mínima: título, una barra,
 * un conteo grande y una sola línea de estado tranquila. Función pura para probar
 * cada estado (preparando, revisando, proveedor lento, sin señal corta/larga,
 * pausa, terminada, reanudada con avance previo).
 */

export type ProgressLang = "es" | "en" | "fr" | "it" | "pt";

export function progressLang(language: string | null | undefined): ProgressLang {
  const value = String(language ?? "");
  return value === "es" || value === "fr" || value === "it" || value === "pt" ? value : "en";
}

type JobLike = {
  id?: string;
  status?: string | null;
  metadata?: Record<string, unknown> | null;
} | null | undefined;

export type ProgressStatusData = {
  phase?: string | null;
  job_status?: string | null;
  active?: unknown;
  latest?: unknown;
  provider?: string | null;
  resumable?: boolean | null;
  heartbeat_at?: string | null;
  server_time?: string | null;
  initial_import_complete?: boolean | null;
  cap_reached?: boolean | null;
  max_emails_cap?: number | null;
  failure?: { reason?: string | null } | null;
  download_phase?: string | null;
  progress?: {
    /** DON-101: total y avance acumulado estables entre reanudaciones. */
    total?: number | null;
    processed_total?: number | null;
    stored?: number | null;
    expected?: number | null;
    found?: number | null;
    processed?: number | null;
    downloaded?: number | null;
    classified?: number | null;
    created_cases?: number | null;
  } | null;
};
export type ProgressStatus = ProgressStatusData | null | undefined;

export type ProgressKind =
  | "preparing"
  | "reviewing"
  | "creating_cases"
  | "provider_slow"
  | "working"
  | "slow"
  | "paused"
  | "stopped"
  | "done";

export type ProgressView = {
  kind: ProgressKind;
  /** Barra indeterminada (aún no hay un total confiable). */
  indeterminate: boolean;
  processed: number;
  expected: number;
  percent: number;
  /** Hay avance de intentos anteriores sumado. */
  resumed: boolean;
  active: boolean;
  status: string;
  secondary: string | null;
};

/** Sin señal más de 10 minutos: línea amable. Antes se absorbe en silencio. */
export const LONG_STALL_SECONDS = 600;

const SHRINKING_REF_PROVIDERS = new Set(["yahoo", "icloud", "aol", "gmail_imap"]);

const n = (v: unknown) => (typeof v === "number" && Number.isFinite(v) && v > 0 ? v : 0);
const obj = (v: unknown): Record<string, unknown> | null =>
  v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null;

export const PROGRESS_TEXT: Record<ProgressLang, Record<string, string>> = {
  es: {
    title: "Descarga de tu correo",
    of: "de",
    preparing: "Preparando tus correos…",
    reviewing: "Revisando tus correos…",
    creating_cases: "Creando tus casos…",
    provider_slow: "{p} va lento; seguimos en un momento.",
    provider_slow_generic: "Tu correo va lento; seguimos en un momento.",
    working: "Seguimos trabajando…",
    slow: "Tardando más de lo normal; ya lo estamos revisando.",
    paused: "Descarga en pausa. Lo ya descargado está a salvo.",
    stopped: "Descarga detenida. Lo ya descargado se conserva.",
    done: "Listo. Tu correo ya está ordenado.",
    keepGoing: "Puedes cerrar la app; seguimos trabajando.",
    pause: "Pausar",
    pausing: "Pausando…",
    close: "Cerrar",
    minimize: "Minimizar",
    expand: "Mostrar avance de la descarga",
    progressLabel: "Avance de la descarga",
  },
  en: {
    title: "Downloading your mail",
    of: "of",
    preparing: "Preparing your emails…",
    reviewing: "Reviewing your emails…",
    creating_cases: "Creating your cases…",
    provider_slow: "{p} is slow; we'll continue in a moment.",
    provider_slow_generic: "Your mail is slow; we'll continue in a moment.",
    working: "Still working…",
    slow: "Taking longer than usual; we're already looking into it.",
    paused: "Download paused. What's already downloaded is safe.",
    stopped: "Download stopped. What was already downloaded is kept.",
    done: "Done. Your mail is now organized.",
    keepGoing: "You can close the app; we'll keep working.",
    pause: "Pause",
    pausing: "Pausing…",
    close: "Close",
    minimize: "Minimize",
    expand: "Show download progress",
    progressLabel: "Download progress",
  },
  fr: {
    title: "Téléchargement de vos e-mails",
    of: "sur",
    preparing: "Préparation de vos e-mails…",
    reviewing: "Analyse de vos e-mails…",
    creating_cases: "Création de vos dossiers…",
    provider_slow: "{p} est lent ; nous reprenons dans un instant.",
    provider_slow_generic: "Votre messagerie est lente ; nous reprenons dans un instant.",
    working: "Nous continuons…",
    slow: "Cela prend plus de temps que d'habitude ; nous vérifions déjà.",
    paused: "Téléchargement en pause. Ce qui est déjà téléchargé est conservé.",
    stopped: "Téléchargement arrêté. Ce qui est déjà téléchargé est conservé.",
    done: "Terminé. Vos e-mails sont maintenant organisés.",
    keepGoing: "Vous pouvez fermer l'application ; nous continuons.",
    pause: "Pause",
    pausing: "Mise en pause…",
    close: "Fermer",
    minimize: "Réduire",
    expand: "Afficher la progression du téléchargement",
    progressLabel: "Progression du téléchargement",
  },
  it: {
    title: "Download della tua posta",
    of: "di",
    preparing: "Preparazione delle tue email…",
    reviewing: "Analisi delle tue email…",
    creating_cases: "Creazione dei tuoi casi…",
    provider_slow: "{p} è lento; riprendiamo tra un momento.",
    provider_slow_generic: "La tua posta è lenta; riprendiamo tra un momento.",
    working: "Stiamo continuando…",
    slow: "Ci sta mettendo più del solito; lo stiamo già controllando.",
    paused: "Download in pausa. Ciò che è già stato scaricato è al sicuro.",
    stopped: "Download interrotto. Ciò che è già stato scaricato viene conservato.",
    done: "Fatto. La tua posta è ora organizzata.",
    keepGoing: "Puoi chiudere l'app; continuiamo a lavorare.",
    pause: "Pausa",
    pausing: "Pausa in corso…",
    close: "Chiudi",
    minimize: "Riduci",
    expand: "Mostra l'avanzamento del download",
    progressLabel: "Avanzamento del download",
  },
  pt: {
    title: "Download do seu e-mail",
    of: "de",
    preparing: "Preparando seus e-mails…",
    reviewing: "Analisando seus e-mails…",
    creating_cases: "Criando seus casos…",
    provider_slow: "O {p} está lento; continuaremos em instantes.",
    provider_slow_generic: "Seu e-mail está lento; continuaremos em instantes.",
    working: "Continuamos trabalhando…",
    slow: "Está demorando mais que o normal; já estamos verificando.",
    paused: "Download em pausa. O que já foi baixado está seguro.",
    stopped: "Download interrompido. O que já foi baixado é mantido.",
    done: "Pronto. Seu e-mail já está organizado.",
    keepGoing: "Você pode fechar o app; continuamos trabalhando.",
    pause: "Pausar",
    pausing: "Pausando…",
    close: "Fechar",
    minimize: "Minimizar",
    expand: "Mostrar o progresso do download",
    progressLabel: "Progresso do download",
  },
};

const PROVIDER_NAMES: Record<string, string> = {
  yahoo: "Yahoo",
  google: "Gmail",
  gmail: "Gmail",
  gmail_imap: "Gmail",
  microsoft: "Outlook",
  outlook: "Outlook",
  icloud: "iCloud",
  aol: "AOL",
};

const LOCALES: Record<ProgressLang, string> = { es: "es-MX", en: "en-US", fr: "fr-FR", it: "it-IT", pt: "pt-BR" };

export function formatCount(value: number, lang: ProgressLang): string {
  return Math.max(0, Math.round(value)).toLocaleString(LOCALES[lang]);
}

/**
 * Avance acumulado entre reanudaciones. Al reanudar, el servidor pone en cero los
 * contadores del intento y, en Yahoo/IMAP, deja en «expected» solo lo que falta.
 * El historial de intentos (resume_history) viaja en el trabajo público.
 */
export function cumulativeProgress(status: ProgressStatus): { processed: number; expected: number; resumed: boolean } {
  const p = status?.progress ?? {};
  const active = obj(status?.active) as JobLike;
  const latest = obj(status?.latest) as JobLike;
  const job = active ?? latest;
  const meta = obj(job?.metadata);
  const history = Array.isArray(meta?.resume_history) ? (meta!.resume_history as unknown[]) : [];
  // DON-101 (servidor): total y avance acumulado ya estables entre reanudaciones.
  if (typeof p.processed_total === "number" || typeof p.total === "number") {
    const expected = n(p.total) || n(p.expected);
    const processed = Math.max(n(p.processed_total), n(p.stored));
    return { processed: expected > 0 ? Math.min(processed, expected) : processed, expected, resumed: history.length > 0 };
  }
  const current = Math.max(n(p.processed), n(p.found), n(p.downloaded));
  const expected = n(p.expected);
  const provider = String(status?.provider ?? "").toLowerCase();
  let prior = 0;
  for (const entry of history) {
    const e = obj(entry);
    if (!e) continue;
    prior += Math.max(n(e.messages_found), n(e.messages_inserted));
  }
  if (prior <= 0) return { processed: current, expected, resumed: false };
  if (SHRINKING_REF_PROVIDERS.has(provider)) {
    const total = expected > 0 ? expected + prior : 0;
    return { processed: Math.min(prior + current, total || prior + current), expected: total, resumed: true };
  }
  // Gmail/Microsoft: el total no cambia al reanudar y el intento nuevo vuelve a recorrer
  // lo ya guardado (lo cuenta como encontrado). Nunca se retrocede por debajo de lo previo.
  return { processed: Math.max(current, Math.min(prior, expected || prior)), expected, resumed: true };
}

export function heartbeatAgeSeconds(status: ProgressStatus): number {
  if (!status?.heartbeat_at || !status?.server_time) return 0;
  const age = (Date.parse(status.server_time) - Date.parse(status.heartbeat_at)) / 1000;
  return Number.isFinite(age) && age > 0 ? age : 0;
}

export function progressView(
  status: ProgressStatus,
  language: string | null | undefined,
  options: { offline?: boolean; offlineSeconds?: number } = {},
): ProgressView {
  const lang = progressLang(language);
  const t = PROGRESS_TEXT[lang];
  const active = Boolean(status?.active);
  const jobStatus = String(status?.job_status ?? "").toLowerCase();
  const phase = String(status?.phase ?? "").toLowerCase();
  const { processed, expected, resumed } = cumulativeProgress(status);
  const percent = expected > 0 ? Math.min(100, Math.round((processed * 100) / expected)) : 0;
  const base = { processed, expected, percent, resumed, active };

  if (!active) {
    if (jobStatus === "completed" || phase === "ready") {
      return { ...base, kind: "done", indeterminate: false, percent: 100, status: t.done, secondary: null };
    }
    if (jobStatus === "cancelled") {
      return { ...base, kind: "stopped", indeterminate: false, status: t.stopped, secondary: null };
    }
    // Pausada o incompleta: el asistente ofrece «Reanudar descarga»; aquí solo un texto tranquilo.
    return { ...base, kind: "paused", indeterminate: expected <= 0, status: t.paused, secondary: null };
  }

  const reason = String(status?.failure?.reason ?? "");
  const longStall = heartbeatAgeSeconds(status) > LONG_STALL_SECONDS
    || (Boolean(options.offline) && n(options.offlineSeconds) > LONG_STALL_SECONDS);
  const downloadPhase = String(status?.download_phase ?? "").toLowerCase();
  const preparing = downloadPhase === "listing" || expected <= 0
    || (processed <= 0 && (jobStatus === "queued" || (n(status?.progress?.found) <= 0 && n(status?.progress?.downloaded) <= 0)));

  let kind: ProgressKind;
  if (reason === "provider_throttled" || downloadPhase === "throttled") kind = "provider_slow";
  else if (longStall) kind = "slow";
  else if (preparing) kind = "preparing";
  else if (options.offline) kind = "working";
  else if (phase === "classifying") kind = "creating_cases";
  else kind = "reviewing";

  let text = t[kind];
  if (kind === "provider_slow") {
    const name = PROVIDER_NAMES[provider(status)];
    text = name ? t.provider_slow.replace("{p}", name) : t.provider_slow_generic;
  }
  const indeterminate = kind === "preparing" && processed <= 0;
  return {
    ...base,
    kind,
    indeterminate,
    percent: kind === "preparing" && processed <= 0 ? 0 : percent,
    status: text,
    secondary: t.keepGoing,
  };
}

function provider(status: ProgressStatus): string {
  return String(status?.provider ?? "").toLowerCase();
}

/** Estado único de carga inicial del asistente: barra indeterminada y sin avisos. */
export function preparingView(language: string | null | undefined): ProgressView {
  const t = PROGRESS_TEXT[progressLang(language)];
  return {
    kind: "preparing", indeterminate: true, processed: 0, expected: 0, percent: 0,
    resumed: false, active: false, status: t.preparing, secondary: null,
  };
}

export const CAP_TEXT: Record<ProgressLang, string> = {
  es: "Se importaron los últimos {n} correos más recientes. Los correos nuevos seguirán llegando normalmente.",
  en: "The latest {n} emails were imported. New emails will keep arriving normally.",
  fr: "Les {n} e-mails les plus récents ont été importés. Les nouveaux e-mails continueront d'arriver normalement.",
  it: "Sono state importate le ultime {n} email. Le nuove email continueranno ad arrivare normalmente.",
  pt: "Os últimos {n} e-mails foram importados. Os novos e-mails continuarão chegando normalmente.",
};

/** Avisos de descarga del inicio: una sola línea tranquila, en los cinco idiomas. */
export const NOTICE_TEXT: Record<ProgressLang, Record<"running" | "paused" | "pending" | "syncFailed" | "connectFailed", string>> = {
  es: {
    running: "Revisando tus correos…",
    paused: "Descarga en pausa. Lo ya descargado está a salvo.",
    pending: "Tus correos están listos para descargarse.",
    syncFailed: "No pudimos traer correo nuevo por ahora. Puedes intentarlo de nuevo en un momento.",
    connectFailed: "No pudimos conectar tu correo por ahora. Inténtalo de nuevo en un momento.",
  },
  en: {
    running: "Reviewing your emails…",
    paused: "Download paused. What's already downloaded is safe.",
    pending: "Your emails are ready to download.",
    syncFailed: "We couldn't get new mail right now. You can try again in a moment.",
    connectFailed: "We couldn't connect your mail right now. Try again in a moment.",
  },
  fr: {
    running: "Analyse de vos e-mails…",
    paused: "Téléchargement en pause. Ce qui est déjà téléchargé est conservé.",
    pending: "Vos e-mails sont prêts à être téléchargés.",
    syncFailed: "Impossible de récupérer les nouveaux e-mails pour le moment. Vous pourrez réessayer dans un instant.",
    connectFailed: "Impossible de connecter votre messagerie pour le moment. Réessayez dans un instant.",
  },
  it: {
    running: "Analisi delle tue email…",
    paused: "Download in pausa. Ciò che è già stato scaricato è al sicuro.",
    pending: "Le tue email sono pronte per il download.",
    syncFailed: "Al momento non è stato possibile recuperare la nuova posta. Puoi riprovare tra un momento.",
    connectFailed: "Al momento non è stato possibile collegare la tua posta. Riprova tra un momento.",
  },
  pt: {
    running: "Analisando seus e-mails…",
    paused: "Download em pausa. O que já foi baixado está seguro.",
    pending: "Seus e-mails estão prontos para baixar.",
    syncFailed: "Não foi possível buscar novos e-mails agora. Você pode tentar de novo em instantes.",
    connectFailed: "Não foi possível conectar seu e-mail agora. Tente novamente em instantes.",
  },
};
