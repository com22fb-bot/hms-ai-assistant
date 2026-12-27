import type { AppLanguage } from "@/lib/i18n/languages";
import { localeForLanguage } from "@/lib/i18n/languages";

import {
  DEFAULT_NOTIFICATION_TONE_ID,
  getNotificationToneId,
  isNotificationToneId,
  notificationToneById,
  type NotificationToneId,
} from "@/lib/nucleo/notificationTones";

export function speakText(
  text: string,
  language: AppLanguage,
  rate = 1,
): void {
  if (typeof window === "undefined" || !window.speechSynthesis || !text.trim()) {
    return;
  }
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = localeForLanguage(language);
  utterance.rate = rate;
  window.speechSynthesis.speak(utterance);
}

export function stopSpeaking(): void {
  if (typeof window === "undefined" || !window.speechSynthesis) return;
  window.speechSynthesis.cancel();
}

export const ALERT_SOUND_URL = "/sounds/donexto-notify.mp3";

type PartialTone = readonly [ratio: number, amplitude: number, decay: number];
type ToneNote = {
  start: number;
  midi: number;
  amplitude: number;
  attack: number;
  decay: number;
  sustain: number;
  release: number;
  glide?: number;
};
type Tone = { duration: number; partials: readonly PartialTone[]; notes: readonly ToneNote[] };

// Mismas notas y armónicos que los archivos generados por scripts/generate-alert-sounds.py.
const FALLBACK_TONES = {
  cristal: {
    duration: 0.86,
    partials: [[1, 1, 0], [2, 0.24, 3.5], [3, 0.075, 7], [4, 0.11, 9], [5.43, 0.025, 18]],
    notes: [
      { start: 0, midi: 79, amplitude: 0.82, attack: 0.009, decay: 0.15, sustain: 0.10, release: 0.30 },
      { start: 0.145, midi: 84, amplitude: 0.90, attack: 0.009, decay: 0.18, sustain: 0.10, release: 0.32 },
    ],
  },
  brisa: {
    duration: 0.94,
    partials: [[1, 1, 0], [2, 0.30, 3], [3, 0.10, 5.5], [4.01, 0.055, 10]],
    notes: [
      { start: 0, midi: 74, amplitude: 0.76, attack: 0.007, decay: 0.14, sustain: 0.10, release: 0.30, glide: -0.025 },
      { start: 0.115, midi: 78, amplitude: 0.76, attack: 0.007, decay: 0.15, sustain: 0.10, release: 0.30, glide: -0.020 },
      { start: 0.230, midi: 81, amplitude: 0.84, attack: 0.008, decay: 0.18, sustain: 0.10, release: 0.32, glide: -0.015 },
    ],
  },
  pulso: {
    duration: 0.70,
    partials: [[1, 1, 0], [2, 0.16, 6], [3.98, 0.10, 16], [4, 0.04, 8]],
    notes: [
      { start: 0, midi: 81, amplitude: 0.90, attack: 0.006, decay: 0.085, sustain: 0.05, release: 0.22 },
      { start: 0.165, midi: 76, amplitude: 0.82, attack: 0.007, decay: 0.11, sustain: 0.05, release: 0.25 },
    ],
  },
  sello_a: {
    duration: 0.88,
    partials: [[1, 1, 0], [2, 0.2, 4.5], [3, 0.035, 8], [3.98, 0.065, 16]],
    notes: [
      { start: 0, midi: 81, amplitude: 0.92, attack: 0.008, decay: 0.16, sustain: 0.3, release: 0.55 },
      { start: 0.165, midi: 76, amplitude: 0.94, attack: 0.008, decay: 0.23, sustain: 0.27, release: 0.4 },
      { start: 0.435, midi: 88, amplitude: 0.36, attack: 0.018, decay: 0.12, sustain: 0.1, release: 0.16, glide: -0.16 },
      { start: 0.565, midi: 81, amplitude: 0.17, attack: 0.012, decay: 0.12, sustain: 0.1, release: 0.16 },
    ],
  },
  sello_b: {
    duration: 0.92,
    partials: [[1, 1, 0], [2, 0.17, 3.2], [3, 0.045, 6.5], [4, 0.025, 12]],
    notes: [
      { start: 0, midi: 76, amplitude: 0.88, attack: 0.008, decay: 0.17, sustain: 0.28, release: 0.6 },
      { start: 0.165, midi: 81, amplitude: 0.9, attack: 0.008, decay: 0.18, sustain: 0.28, release: 0.46 },
      { start: 0.33, midi: 85, amplitude: 0.88, attack: 0.008, decay: 0.28, sustain: 0.25, release: 0.16 },
      { start: 0.33, midi: 76, amplitude: 0.25, attack: 0.008, decay: 0.25, sustain: 0.2, release: 0.16 },
      { start: 0.345, midi: 81, amplitude: 0.2, attack: 0.008, decay: 0.25, sustain: 0.18, release: 0.16 },
      { start: 0.535, midi: 88, amplitude: 0.12, attack: 0.018, decay: 0.12, sustain: 0.1, release: 0.16 },
    ],
  },
  sello_c: {
    duration: 0.9,
    partials: [[1, 1, 0], [2, 0.27, 3], [3, 0.1, 5], [4, 0.035, 10], [5, 0.018, 14]],
    notes: [
      { start: 0, midi: 81, amplitude: 0.88, attack: 0.008, decay: 0.18, sustain: 0.32, release: 0.72 },
      { start: 0.012, midi: 88, amplitude: 0.25, attack: 0.008, decay: 0.13, sustain: 0.16, release: 0.7 },
      { start: 0.165, midi: 76, amplitude: 0.94, attack: 0.008, decay: 0.3, sustain: 0.28, release: 0.16 },
      { start: 0.18, midi: 83, amplitude: 0.39, attack: 0.008, decay: 0.25, sustain: 0.2, release: 0.16 },
      { start: 0.195, midi: 88, amplitude: 0.15, attack: 0.014, decay: 0.2, sustain: 0.12, release: 0.16 },
    ],
  },
} satisfies Record<string, Tone>;

export const ACTIVE_ALERT_TONE: keyof typeof FALLBACK_TONES = "sello_a";

let fallbackContext: AudioContext | null = null;
let fallbackBuffer: AudioBuffer | null = null;

function smooth(x: number): number {
  const c = Math.min(1, Math.max(0, x));
  return 0.5 - 0.5 * Math.cos(Math.PI * c);
}

function renderFallback(ctx: AudioContext): AudioBuffer {
  const tone: Tone = FALLBACK_TONES[ACTIVE_ALERT_TONE];
  const sr = ctx.sampleRate;
  const length = Math.round(tone.duration * sr);
  const buffer = ctx.createBuffer(1, length, sr);
  const data = buffer.getChannelData(0);
  for (const note of tone.notes) {
    const offset = Math.round(note.start * sr);
    const duration = tone.duration - note.start;
    const freq = 440 * Math.pow(2, (note.midi - 69) / 12);
    let phase = 0;
    for (let i = offset; i < length; i++) {
      const t = (i - offset) / sr;
      phase += (2 * Math.PI * freq * (1 + (note.glide ?? 0) * Math.exp(-t / 0.018))) / sr;
      const env =
        (note.sustain + (1 - note.sustain) * Math.exp(-Math.max(t - note.attack, 0) / note.decay)) *
        smooth(t / note.attack) *
        smooth((duration - t) / note.release);
      let sample = 0;
      for (const [ratio, amplitude, decay] of tone.partials) {
        if (freq * ratio < sr / 2) sample += amplitude * Math.sin(ratio * phase) * Math.exp(-t * decay);
      }
      data[i] += sample * env * note.amplitude;
    }
  }
  let peak = 0;
  for (let i = 0; i < length; i++) {
    const t = i / sr;
    data[i] *= smooth(t / 0.004) * smooth((tone.duration - t) / 0.16);
    peak = Math.max(peak, Math.abs(data[i]));
  }
  if (peak > 0) {
    const gain = 0.708 / peak;
    for (let i = 0; i < length; i++) data[i] *= gain;
  }
  data[0] = 0;
  data[length - 1] = 0;
  return buffer;
}

async function playHarmonicFallback(volume: number): Promise<void> {
  try {
    const w = window as Window & { webkitAudioContext?: typeof AudioContext };
    const Context = window.AudioContext || w.webkitAudioContext;
    if (!Context) return;
    if (!fallbackContext || fallbackContext.state === "closed") {
      fallbackContext = new Context();
    }
    const ctx = fallbackContext;
    if (ctx.state !== "running") {
      await new Promise<void>((resolve) => {
        const timer = setTimeout(resolve, 1000);
        const done = () => {
          clearTimeout(timer);
          resolve();
        };
        ctx.resume().then(done, done);
      });
    }
    // Si el navegador bloquea el audio, no se sustituye por voz.
    if (ctx.state !== "running") return;
    const source = ctx.createBufferSource();
    const gain = ctx.createGain();
    if (!fallbackBuffer || fallbackBuffer.sampleRate !== ctx.sampleRate) {
      fallbackBuffer = renderFallback(ctx);
    }
    source.buffer = fallbackBuffer;
    gain.gain.setValueAtTime(volume, ctx.currentTime);
    source.connect(gain);
    gain.connect(ctx.destination);
    source.onended = () => {
      source.disconnect();
      gain.disconnect();
    };
    source.start();
  } catch {
    // El aviso visual sigue disponible aunque el dispositivo no permita audio.
  }
}

async function playToneFile(
  src: string,
  level: number,
  allowNative: boolean,
): Promise<void> {
  // APK nuevo: reproduce el recurso incluido en res/raw (Pulso Bot, el predeterminado).
  // Los APK anteriores no tienen este método y continúan con el audio web.
  // Si el usuario eligió otro tono, el puente nativo se omite para que suene su elección.
  if (allowNative) {
    try {
      const bridge = (window as Window & {
        DonextoAndroid?: { playNotificationSound?: (volume: number) => boolean };
      }).DonextoAndroid;
      if (bridge && typeof bridge.playNotificationSound === "function" && bridge.playNotificationSound(level)) {
        return;
      }
    } catch {
      // Continúa con el archivo de audio web.
    }
  }

  let fallback: Promise<void> | null = null;
  const playFallbackOnce = (): Promise<void> => {
    if (!fallback) fallback = playHarmonicFallback(level);
    return fallback;
  };

  try {
    const audio = new Audio(src);
    audio.volume = level;
    audio.onerror = () => {
      audio.onerror = null;
      void playFallbackOnce();
    };
    audio.onended = () => {
      audio.onerror = null;
    };
    await audio.play();
  } catch {
    await playFallbackOnce();
  }
  if (fallback) await fallback;
}

function levelOf(volume: number): number {
  return Number.isFinite(volume) ? Math.min(1, Math.max(0, volume)) : 0;
}

/**
 * Reproduce el tono de aviso elegido por el usuario (Pulso Bot si no eligió otro).
 * El idioma se conserva en la firma porque los tonos son los mismos en todos los idiomas.
 * El tono predeterminado usa /sounds/donexto-notify.mp3 (idéntico a tones/donexto-3a-pulso-bot.mp3)
 * para compatibilidad con versiones anteriores.
 */
export async function playAlertTone(
  _language: AppLanguage,
  volume: number,
): Promise<void> {
  if (typeof window === "undefined") return;
  const level = levelOf(volume);
  if (level === 0) return;
  const id = getNotificationToneId();
  const isDefault = id === DEFAULT_NOTIFICATION_TONE_ID;
  await playToneFile(isDefault ? ALERT_SOUND_URL : notificationToneById(id).src, level, isDefault);
}

/**
 * Reproduce al instante cualquier tono del catálogo (botón "Probar sonido" de Configuración).
 * Sin id, prueba el tono guardado. No cambia la elección guardada.
 */
export async function previewNotificationTone(
  toneId?: NotificationToneId | string | null,
  volume = 0.8,
): Promise<void> {
  if (typeof window === "undefined") return;
  const level = levelOf(volume);
  if (level === 0) return;
  const id = isNotificationToneId(toneId) ? toneId : getNotificationToneId();
  const isDefault = id === DEFAULT_NOTIFICATION_TONE_ID;
  await playToneFile(isDefault ? ALERT_SOUND_URL : notificationToneById(id).src, level, isDefault);
}

export function vibrateDevice(pattern: number[]): void {
  if (typeof navigator !== "undefined" && typeof navigator.vibrate === "function") {
    navigator.vibrate(pattern);
  }
}
