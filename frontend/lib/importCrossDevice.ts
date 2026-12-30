// El servidor es la única fuente del estado: cada dispositivo vuelve a leerlo.
// Las pestañas del mismo navegador se avisan al instante; los demás dispositivos
// consultan periódicamente y al volver a primer plano.
export const IMPORT_SYNC_EVENT = "hms:import-sync";
const CHANNEL = "donexto-import-sync";
export const IMPORT_ACTIVE_POLL_MS = 5000;
export const IMPORT_IDLE_POLL_MS = 5000;

let senderChannel: BroadcastChannel | null = null;

export function notifyImportChanged(): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new Event(IMPORT_SYNC_EVENT));
  try {
    if (typeof BroadcastChannel !== "undefined") {
      if (!senderChannel) senderChannel = new BroadcastChannel(CHANNEL);
      senderChannel.postMessage({ type: "changed" });
    }
  } catch {
    /* sin canal: la consulta periódica sigue funcionando */
  }
}

export function subscribeImportRefresh(refresh: () => void): () => void {
  const visibleRefresh = () => {
    if (document.visibilityState !== "hidden") refresh();
  };
  document.addEventListener("visibilitychange", visibleRefresh);
  window.addEventListener("focus", visibleRefresh);
  window.addEventListener("pageshow", visibleRefresh);
  window.addEventListener("online", visibleRefresh);
  window.addEventListener(IMPORT_SYNC_EVENT, visibleRefresh);
  let channel: BroadcastChannel | null = null;
  try {
    if (typeof BroadcastChannel !== "undefined") {
      channel = new BroadcastChannel(CHANNEL);
      channel.onmessage = () => visibleRefresh();
    }
  } catch {
    channel = null;
  }
  return () => {
    document.removeEventListener("visibilitychange", visibleRefresh);
    window.removeEventListener("focus", visibleRefresh);
    window.removeEventListener("pageshow", visibleRefresh);
    window.removeEventListener("online", visibleRefresh);
    window.removeEventListener(IMPORT_SYNC_EVENT, visibleRefresh);
    channel?.close();
  };
}

/** Evita que una respuesta antigua, que llegó tarde, reemplace una más reciente. */
export function createStatusOrder() {
  let issued = 0;
  let applied = 0;
  return {
    begin(): number {
      issued += 1;
      return issued;
    },
    accept(ticket: number): boolean {
      if (ticket < applied) return false;
      applied = ticket;
      return true;
    },
    invalidate(): void {
      issued += 1;
      applied = issued;
    },
  };
}
