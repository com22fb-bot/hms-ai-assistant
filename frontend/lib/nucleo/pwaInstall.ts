/**
 * Lógica pura del botón "Instalar Donexto" (PWA). Pedido de Héctor, 8-dic-2026.
 *
 * - Chrome / Edge / Android: se usa el evento `beforeinstallprompt`.
 * - iPhone / iPad: no existe ese evento; se muestran instrucciones
 *   ("Compartir → Agregar a pantalla de inicio").
 * - Si la app ya está instalada (display-mode: standalone) todo se oculta.
 * - El "Ahora no" del aviso se guarda SOLO en este dispositivo (localStorage);
 *   no se escribe nada en el servidor ni en la base de datos.
 */

export const INSTALL_DISMISS_KEY = "donexto.pwa.install.dismissed.v1";
/** Tras "Ahora no", el aviso no vuelve a salir en este plazo. El botón de Configuración siempre queda. */
export const INSTALL_DISMISS_DAYS = 30;

export type InstallMode =
  /** Ya instalada: no se muestra nada. */
  | "installed"
  /** El navegador ofrece instalación con un clic (beforeinstallprompt). */
  | "prompt"
  /** iPhone / iPad: instrucciones manuales. */
  | "ios"
  /** Sin evento ni iOS (p. ej. Firefox de escritorio): solo una pista en Configuración. */
  | "manual";

export type InstallInputs = {
  standalone: boolean;
  hasPrompt: boolean;
  ios: boolean;
  /** Ya instalada según getInstalledRelatedApps, la bandera guardada o la heurística. */
  knownInstalled?: boolean;
};

export function installMode(input: InstallInputs): InstallMode {
  if (input.standalone || input.knownInstalled) return "installed";
  if (input.hasPrompt) return "prompt";
  if (input.ios) return "ios";
  return "manual";
}

/**
 * El aviso flotante aparece siempre que la app no esté instalada (8-dic 8:54 p. m.: Héctor no lo
 * encontraba). Si el navegador no ofrece instalar con un clic, muestra instrucciones según la plataforma.
 */
export function bannerEligible(mode: InstallMode): boolean {
  return mode !== "installed";
}

export type InstallPlatform = "ios" | "android" | "desktop";

/** APK nativo de Donexto para Android y Huawei (PR del instalador Android). */
export const ANDROID_APK_URL = "https://www.donexto.com/descargas/donexto-android.apk";

/** La app abierta dentro del contenedor nativo de Android (user agent con "DonextoAndroid/"). */
export function isNativeAndroidApp(userAgent: string): boolean {
  return /DonextoAndroid\//.test(userAgent);
}

/** Qué instrucciones mostrar cuando no hay aviso del navegador. */
export function installPlatform(input: { ios: boolean; android: boolean }): InstallPlatform {
  if (input.ios) return "ios";
  if (input.android) return "android";
  return "desktop";
}

/** ¿La URL pide abrir las instrucciones de instalación? (enlace "Instalar la app" de la landing). */
export function wantsInstallInstructions(search: string, hash = ""): boolean {
  try {
    const params = new URLSearchParams(search);
    const v = params.get("instalar");
    if (v !== null && v !== "0" && v !== "no") return true;
  } catch {
    /* ignore */
  }
  return hash === "#instalar";
}

type StorageLike = Pick<Storage, "getItem" | "setItem" | "removeItem">;

export function readInstallDismissed(
  storage: StorageLike | null | undefined,
  now: number = Date.now(),
): boolean {
  try {
    const raw = storage?.getItem(INSTALL_DISMISS_KEY);
    if (!raw) return false;
    const at = Number(raw);
    if (!Number.isFinite(at)) return true;
    return now - at < INSTALL_DISMISS_DAYS * 24 * 60 * 60 * 1000;
  } catch {
    return false;
  }
}

export function writeInstallDismissed(
  storage: StorageLike | null | undefined,
  now: number = Date.now(),
): void {
  try {
    storage?.setItem(INSTALL_DISMISS_KEY, String(now));
  } catch {
    /* almacenamiento bloqueado: el aviso solo se oculta en esta sesión */
  }
}

export function clearInstallDismissed(storage: StorageLike | null | undefined): void {
  try {
    storage?.removeItem(INSTALL_DISMISS_KEY);
  } catch {
    /* nada que limpiar */
  }
}

/** Evento no estándar de Chromium. */
export type BeforeInstallPromptEvent = Event & {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed"; platform?: string }>;
};

type Listener = () => void;

/**
 * Guarda el evento `beforeinstallprompt` (suele dispararse antes de que el
 * componente exista) y avisa a quien esté escuchando.
 */
export function createInstallStore() {
  let deferred: BeforeInstallPromptEvent | null = null;
  let installed = false;
  const listeners = new Set<Listener>();
  const emit = () => listeners.forEach((fn) => fn());
  return {
    capture(event: Event) {
      event.preventDefault();
      deferred = event as BeforeInstallPromptEvent;
      emit();
    },
    markInstalled() {
      deferred = null;
      installed = true;
      emit();
    },
    hasPrompt: () => deferred !== null,
    isInstalled: () => installed,
    subscribe(fn: Listener) {
      listeners.add(fn);
      return () => {
        listeners.delete(fn);
      };
    },
    /** Lanza el diálogo nativo. El evento solo sirve una vez. */
    async prompt(): Promise<"accepted" | "dismissed" | "unavailable"> {
      const event = deferred;
      if (!event) return "unavailable";
      deferred = null;
      emit();
      try {
        await event.prompt();
        const choice = await event.userChoice;
        return choice.outcome;
      } catch {
        return "unavailable";
      }
    },
  };
}

export const installStore = createInstallStore();

// ---------------------------------------------------------------------------
// Detección de "ya instalada" aunque la pestaña del navegador no esté en modo standalone
// (8-dic-2026 9:24 p. m.: Chrome mostraba "Abrir en aplicación" y el aviso repetía las instrucciones).
// ---------------------------------------------------------------------------

export const INSTALLED_FLAG_KEY = "donexto.pwa.installed.v1";
/** Cuánto se espera a `beforeinstallprompt` antes de aplicar la heurística. */
export const PROMPT_WAIT_MS = 4000;

export function readInstalledFlag(storage: StorageLike | null | undefined): boolean {
  try {
    return storage?.getItem(INSTALLED_FLAG_KEY) === "1";
  } catch {
    return false;
  }
}

export function writeInstalledFlag(storage: StorageLike | null | undefined): void {
  try {
    storage?.setItem(INSTALLED_FLAG_KEY, "1");
  } catch {
    /* almacenamiento bloqueado */
  }
}

/** Navegador Chromium (Chrome, Edge, Android Chrome) que sí dispara `beforeinstallprompt`. */
export function isChromiumBrowser(ua: string): boolean {
  return /Chrome\/|Chromium\/|Edg\//.test(ua) && !/Firefox|FxiOS|OPR\//.test(ua) && !/CriOS|EdgiOS/.test(ua);
}

/**
 * Heurística: en Chrome/Edge de escritorio o Android, si ya pasó el tiempo de espera y no llegó
 * `beforeinstallprompt`, es probable que ya esté instalada (Chrome no ofrece instalar dos veces).
 */
export function heuristicProbablyInstalled(input: {
  chromium: boolean;
  ios: boolean;
  hasPrompt: boolean;
  waited: boolean;
}): boolean {
  return input.chromium && !input.ios && input.waited && !input.hasPrompt;
}

type RelatedAppsNavigator = Navigator & {
  getInstalledRelatedApps?: () => Promise<Array<{ platform?: string; url?: string }>>;
};

/** `getInstalledRelatedApps()` (Chrome/Edge). Devuelve null si el navegador no lo soporta o falla. */
export async function checkInstalledRelatedApps(nav: Navigator): Promise<boolean | null> {
  const fn = (nav as RelatedAppsNavigator).getInstalledRelatedApps;
  if (typeof fn !== "function") return null;
  try {
    const apps = await fn.call(nav);
    return Array.isArray(apps) && apps.some((a) => a.platform === "webapp");
  } catch {
    return null;
  }
}

let captureStarted = false;
/** Se llama una vez desde el layout (todas las rutas). Idempotente. */
export function startInstallCapture(win: Window): void {
  if (captureStarted) return;
  captureStarted = true;
  win.addEventListener("beforeinstallprompt", (event) => installStore.capture(event));
  win.addEventListener("appinstalled", () => {
    installStore.markInstalled();
    writeInstalledFlag(safeLocalStorage(win));
  });
}

function safeLocalStorage(win: Window): Storage | null {
  try {
    return win.localStorage;
  } catch {
    return null;
  }
}

/**
 * Revisa si la app ya está instalada por fuera de esta pestaña:
 *  1. bandera guardada (evento appinstalled o arranque previo en modo standalone),
 *  2. arranque actual en modo standalone (se guarda la bandera),
 *  3. getInstalledRelatedApps().
 * Devuelve true/false; null si no se puede saber.
 */
export async function detectInstalledElsewhere(win: Window): Promise<boolean | null> {
  const storage = safeLocalStorage(win);
  if (readInstalledFlag(storage)) return true;
  let standalone = false;
  try {
    standalone =
      win.matchMedia("(display-mode: standalone)").matches ||
      Boolean((win.navigator as Navigator & { standalone?: boolean }).standalone);
  } catch {
    standalone = false;
  }
  if (standalone) {
    writeInstalledFlag(storage);
    return true;
  }
  return checkInstalledRelatedApps(win.navigator);
}
