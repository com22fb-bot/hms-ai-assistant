import type { NxKey } from "@/lib/nucleo/copy";

/**
 * Catálogo de tonos de aviso de Donexto (Configuración > Notificaciones).
 * Los archivos viven en frontend/public/sounds/tones/.
 * "classic" es el tono original de producción (alert-es.mp3 de main, sin cambios).
 */
export type NotificationToneGroup = "musical" | "voice" | "classic";

export type NotificationToneId =
  | "3a-pulso-bot"
  | "3b-nexto-chime"
  | "3c-pulso-oro"
  | "1-cristal"
  | "2-brisa"
  | "3-pulso"
  | "7-rebote-gota"
  | "8-knock-nexto"
  | "9-triada-sello"
  | "10-marimba-pulso"
  | "en-11-nexto-case"
  | "en-12-nexto-message"
  | "en-13-nexto-task"
  | "en-14-nexto-robot"
  | "classic";

export type NotificationTone = {
  id: NotificationToneId;
  group: NotificationToneGroup;
  labelKey: NxKey;
  src: string;
};

export const NOTIFICATION_TONE_STORAGE_KEY = "donexto_notification_tone";
export const DEFAULT_NOTIFICATION_TONE_ID: NotificationToneId = "3a-pulso-bot";

const tone = (
  id: NotificationToneId,
  group: NotificationToneGroup,
  labelKey: NxKey,
  file: string,
): NotificationTone => ({ id, group, labelKey, src: "/sounds/tones/" + file });

export const NOTIFICATION_TONES: readonly NotificationTone[] = [
  tone("3a-pulso-bot", "musical", "tonePulsoBot", "donexto-3a-pulso-bot.mp3"),
  tone("3b-nexto-chime", "musical", "toneNextoChime", "donexto-3b-nexto-chime.mp3"),
  tone("3c-pulso-oro", "musical", "tonePulsoOro", "donexto-3c-pulso-oro.mp3"),
  tone("1-cristal", "musical", "toneCristal", "donexto-1-cristal.mp3"),
  tone("2-brisa", "musical", "toneBrisa", "donexto-2-brisa.mp3"),
  tone("3-pulso", "musical", "tonePulso", "donexto-3-pulso.mp3"),
  tone("7-rebote-gota", "musical", "toneReboteGota", "donexto-7-rebote-gota.mp3"),
  tone("8-knock-nexto", "musical", "toneKnockNexto", "donexto-8-knock-nexto.mp3"),
  tone("9-triada-sello", "musical", "toneTriadaSello", "donexto-9-triada-sello.mp3"),
  tone("10-marimba-pulso", "musical", "toneMarimbaPulso", "donexto-10-marimba-pulso.mp3"),
  tone("en-11-nexto-case", "voice", "toneNextoCase", "donexto-en-11-nexto-case.mp3"),
  tone("en-12-nexto-message", "voice", "toneNextoMessage", "donexto-en-12-nexto-message.mp3"),
  tone("en-13-nexto-task", "voice", "toneNextoTask", "donexto-en-13-nexto-task.mp3"),
  tone("en-14-nexto-robot", "voice", "toneNextoRobot", "donexto-en-14-nexto-robot.mp3"),
  tone("classic", "classic", "toneClassic", "donexto-classic.mp3"),
];

export const NOTIFICATION_TONE_GROUPS: readonly { group: NotificationToneGroup; labelKey: NxKey }[] = [
  { group: "musical", labelKey: "toneGroupMusical" },
  { group: "voice", labelKey: "toneGroupVoice" },
  { group: "classic", labelKey: "toneGroupClassic" },
];

export function isNotificationToneId(value: unknown): value is NotificationToneId {
  return typeof value === "string" && NOTIFICATION_TONES.some((item) => item.id === value);
}

export function notificationToneById(id: unknown): NotificationTone {
  const found = isNotificationToneId(id) ? NOTIFICATION_TONES.find((item) => item.id === id) : undefined;
  return found ?? NOTIFICATION_TONES[0];
}

/** Tono guardado en este dispositivo; el predeterminado (Pulso Bot) si falta, es inválido o no hay almacenamiento. */
export function getNotificationToneId(): NotificationToneId {
  if (typeof window === "undefined") return DEFAULT_NOTIFICATION_TONE_ID;
  try {
    const stored = window.localStorage.getItem(NOTIFICATION_TONE_STORAGE_KEY);
    return isNotificationToneId(stored) ? stored : DEFAULT_NOTIFICATION_TONE_ID;
  } catch {
    return DEFAULT_NOTIFICATION_TONE_ID;
  }
}

/** Guarda la elección; un valor desconocido vuelve al predeterminado. Devuelve el id guardado. */
export function setNotificationToneId(id: unknown): NotificationToneId {
  const next = isNotificationToneId(id) ? id : DEFAULT_NOTIFICATION_TONE_ID;
  if (typeof window === "undefined") return next;
  try {
    window.localStorage.setItem(NOTIFICATION_TONE_STORAGE_KEY, next);
  } catch {
    // Sin almacenamiento (modo privado bloqueado): la elección dura solo esta sesión.
  }
  return next;
}
