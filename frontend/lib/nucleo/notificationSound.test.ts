import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import vm from "node:vm";

const require = createRequire(import.meta.url);
const ts = require("typescript") as typeof import("typescript");
const file = (p: string) => new URL(p, import.meta.url);
const text = (p: string) => readFileSync(file(p), "utf8");

type Options = {
  audioFails?: boolean;
  audioMissing?: boolean;
  webAudio?: boolean | "webkit";
  blocked?: boolean;
  native?: "ok" | "fail" | "throw";
  storedTone?: string;
  storageThrows?: boolean;
  noWindow?: boolean;
};

function compile(path: string): string {
  return ts.transpileModule(text(path), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2017 },
  }).outputText;
}

function tonesModule(win: Record<string, unknown> | undefined) {
  const ctx: Record<string, unknown> = { exports: {}, require: () => ({}) };
  if (win) ctx.window = win;
  vm.runInNewContext(compile("./notificationTones.ts"), ctx);
  return ctx.exports as TonesApi;
}

type TonesApi = {
  NOTIFICATION_TONES: { id: string; group: string; labelKey: string; src: string }[];
  NOTIFICATION_TONE_GROUPS: { group: string; labelKey: string }[];
  DEFAULT_NOTIFICATION_TONE_ID: string;
  NOTIFICATION_TONE_STORAGE_KEY: string;
  getNotificationToneId: () => string;
  setNotificationToneId: (id: unknown) => string;
  isNotificationToneId: (id: unknown) => boolean;
};

function setup(options: Options = {}) {
  const audio: FakeAudio[] = [];
  const buffers: Float32Array[] = [];
  const gains: number[] = [];
  const native: number[] = [];
  let spoken = 0;
  let started = 0;

  class FakeAudio {
    volume = 1;
    onerror: (() => void) | null = null;
    onended: (() => void) | null = null;
    src: string;
    constructor(src: string) {
      this.src = src;
      audio.push(this);
    }
    play() {
      return options.audioFails ? Promise.reject(new Error("cannot play")) : Promise.resolve();
    }
  }

  class FakeContext {
    state = options.blocked ? "suspended" : "running";
    sampleRate = 44100;
    currentTime = 0;
    destination = {};
    resume() {
      return options.blocked ? new Promise<void>(() => {}) : Promise.resolve();
    }
    createBuffer(_channels: number, length: number) {
      const data = new Float32Array(length);
      buffers.push(data);
      return { getChannelData: () => data };
    }
    createBufferSource() {
      return { buffer: null, connect() {}, disconnect() {}, start() { started++; }, onended: null };
    }
    createGain() {
      return {
        gain: { setValueAtTime: (v: number) => { gains.push(v); } },
        connect() {},
        disconnect() {},
      };
    }
  }

  const store = new Map<string, string>();
  if (options.storedTone !== undefined) store.set("donexto_notification_tone", options.storedTone);
  const window: Record<string, unknown> = {
    localStorage: {
      getItem(key: string) {
        if (options.storageThrows) throw new Error("blocked");
        return store.has(key) ? store.get(key) : null;
      },
      setItem(key: string, value: string) {
        if (options.storageThrows) throw new Error("blocked");
        store.set(key, value);
      },
    },
    speechSynthesis: {
      cancel() {},
      speak() { spoken++; },
    },
  };
  if (options.webAudio === "webkit") window.webkitAudioContext = FakeContext;
  else if (options.webAudio !== false) window.AudioContext = FakeContext;
  if (options.native) {
    window.DonextoAndroid = {
      playNotificationSound(volume: number) {
        native.push(volume);
        if (options.native === "throw") throw new Error("native failure");
        return options.native === "ok";
      },
    };
  }

  const context: Record<string, unknown> = {
    window,
    exports: {},
    setTimeout: (fn: () => void) => setTimeout(fn, 1),
    clearTimeout,
    SpeechSynthesisUtterance: class {},
    require: (name: string) => {
      if (name === "@/lib/i18n/languages") return { localeForLanguage: () => "es-MX" };
      if (name === "@/lib/nucleo/notificationTones") return tonesModule(options.noWindow ? undefined : window);
      throw new Error("Unexpected import " + name);
    },
  };
  if (options.noWindow) delete context.window;
  if (!options.audioMissing) context.Audio = FakeAudio;
  vm.runInNewContext(compile("./speech.ts"), context);
  const api = context.exports as {
    playAlertTone: (language: string, volume: number) => Promise<void>;
    ACTIVE_ALERT_TONE: string;
    previewNotificationTone: (toneId?: string | null, volume?: number) => Promise<void>;
  };
  return {
    api, audio, buffers, gains, native,
    spoken: () => spoken,
    started: () => started,
  };
}

test("all languages play the same new notification file at the chosen volume", async () => {
  const h = setup();
  for (const lang of ["es", "en", "fr", "it", "pt"]) await h.api.playAlertTone(lang, 0.4);
  assert.equal(h.audio.length, 5);
  for (const a of h.audio) {
    assert.equal(a.src, "/sounds/donexto-notify.mp3");
    assert.equal(a.volume, 0.4);
  }
  assert.equal(h.started(), 0);
  assert.equal(h.spoken(), 0);
});

test("zero volume plays nothing and volume is clamped", async () => {
  const h = setup({ native: "ok" });
  await h.api.playAlertTone("es", 0);
  await h.api.playAlertTone("es", -1);
  assert.equal(h.native.length, 0);
  assert.equal(h.audio.length, 0);
  const web = setup();
  await web.api.playAlertTone("es", 2);
  assert.equal(web.audio[0].volume, 1);
});

test("failed audio uses a smooth harmonic fallback once, never speech", async () => {
  const cases: Options[] = [
    { audioFails: true },
    { audioMissing: true },
    { audioFails: true, webAudio: "webkit" },
  ];
  for (const options of cases) {
    const h = setup(options);
    await h.api.playAlertTone("es", 0.5);
    if (h.audio[0]?.onerror) h.audio[0].onerror();
    await new Promise((r) => setTimeout(r, 5));
    assert.equal(h.started(), 1);
    assert.equal(h.spoken(), 0);
    assert.deepEqual(h.gains, [0.5]);
    const data = h.buffers[0];
    assert.ok(data.length / 44100 >= 0.65 && data.length / 44100 <= 0.95);
    assert.equal(data[0], 0);
    assert.equal(data[data.length - 1], 0);
    let peak = 0;
    for (const v of data) {
      assert.ok(Number.isFinite(v));
      peak = Math.max(peak, Math.abs(v));
    }
    assert.ok(peak > 0.6 && peak < 0.8);
  }
});

test("a media error after playback starts triggers only one fallback", async () => {
  const h = setup();
  await h.api.playAlertTone("en", 0.7);
  h.audio[0].onerror?.();
  await new Promise((r) => setTimeout(r, 5));
  assert.equal(h.started(), 1);
});

test("unavailable or blocked audio fails quietly", async () => {
  const cases: Options[] = [
    { audioFails: true, webAudio: false },
    { audioFails: true, blocked: true },
  ];
  for (const options of cases) {
    const h = setup(options);
    await h.api.playAlertTone("es", 0.5);
    assert.equal(h.started(), 0);
    assert.equal(h.spoken(), 0);
  }
});

test("Android uses its bundled sound and falls back to web audio if needed", async () => {
  const ok = setup({ native: "ok" });
  await ok.api.playAlertTone("es", 0.3);
  assert.deepEqual(ok.native, [0.3]);
  assert.equal(ok.audio.length, 0);

  for (const native of ["fail", "throw"] as const) {
    const h = setup({ native });
    await h.api.playAlertTone("es", 0.3);
    assert.equal(h.audio.length, 1);
    assert.equal(h.audio[0].src, "/sounds/donexto-notify.mp3");
  }
});

test("web, legacy and Android assets are consistent", () => {
  const current = readFileSync(file("../../public/sounds/donexto-notify.mp3"));
  const android = readFileSync(file("../../../mobile/android-native/app/src/main/res/raw/donexto_notify.mp3"));
  assert.ok(current.length > 1000 && current.length < 100_000);
  assert.deepEqual(android, current);
  for (const lang of ["es", "en", "fr", "it", "pt"]) {
    assert.deepEqual(readFileSync(file("../../public/sounds/alert-" + lang + ".mp3")), current);
    assert.equal(readFileSync(file("../../public/sounds/alert-" + lang + ".ogg")).subarray(0, 4).toString(), "OggS");
  }
  const main = text("../../../mobile/android-native/app/src/main/java/com/donexto/app/MainActivity.java");
  const tone = setup().api.ACTIVE_ALERT_TONE;
  assert.ok(main.includes('NOTIFICATION_CHANNEL_ID = "donexto_alerts_' + tone + '_v1"'));
  assert.match(main, /channel\.setSound\(notificationSoundUri\(\), attrs\)/);
  assert.match(main, /R\.raw\.donexto_notify/);
});

test("settings describe the new alert sound in every language", () => {
  const lines = text("./copy.ts").split("\n").filter((l) => /^\s*(soundHelp|helpSound):/.test(l));
  assert.equal(lines.length, 10);
  for (const line of lines) assert.doesNotMatch(line, /robot|robô/i);
});

const EXPECTED_TONES: [string, string, string][] = [
  ["3a-pulso-bot", "musical", "donexto-3a-pulso-bot.mp3"],
  ["3b-nexto-chime", "musical", "donexto-3b-nexto-chime.mp3"],
  ["3c-pulso-oro", "musical", "donexto-3c-pulso-oro.mp3"],
  ["1-cristal", "musical", "donexto-1-cristal.mp3"],
  ["2-brisa", "musical", "donexto-2-brisa.mp3"],
  ["3-pulso", "musical", "donexto-3-pulso.mp3"],
  ["7-rebote-gota", "musical", "donexto-7-rebote-gota.mp3"],
  ["8-knock-nexto", "musical", "donexto-8-knock-nexto.mp3"],
  ["9-triada-sello", "musical", "donexto-9-triada-sello.mp3"],
  ["10-marimba-pulso", "musical", "donexto-10-marimba-pulso.mp3"],
  ["en-11-nexto-case", "voice", "donexto-en-11-nexto-case.mp3"],
  ["en-12-nexto-message", "voice", "donexto-en-12-nexto-message.mp3"],
  ["en-13-nexto-task", "voice", "donexto-en-13-nexto-task.mp3"],
  ["en-14-nexto-robot", "voice", "donexto-en-14-nexto-robot.mp3"],
  ["classic", "classic", "donexto-classic.mp3"],
];

test("catalog lists the 15 selectable tones with Pulso Bot first and as default", () => {
  const tones = tonesModule({});
  assert.equal(tones.NOTIFICATION_TONES.length, 15);
  assert.equal(
    JSON.stringify(tones.NOTIFICATION_TONES.map((t) => [t.id, t.group, t.src.replace("/sounds/tones/", "")])),
    JSON.stringify(EXPECTED_TONES),
  );
  assert.equal(new Set(tones.NOTIFICATION_TONES.map((t) => t.id)).size, 15);
  assert.equal(tones.DEFAULT_NOTIFICATION_TONE_ID, "3a-pulso-bot");
  assert.equal(tones.NOTIFICATION_TONE_STORAGE_KEY, "donexto_notification_tone");
  assert.equal(tones.NOTIFICATION_TONE_GROUPS.map((g) => g.group).join(","), "musical,voice,classic");
});

test("the 15 tone files exist, are small, and match their sources", async () => {
  const { execFileSync } = await import("node:child_process");
  let total = 0;
  for (const [, , name] of EXPECTED_TONES) {
    const data = readFileSync(file("../../public/sounds/tones/" + name));
    assert.equal(data.length > 1000 && data.length < 100_000, true, name);
    total += data.length;
  }
  assert.ok(total < 600_000);
  const selloA = readFileSync(file("../../public/sounds/donexto-notify.mp3"));
  assert.deepEqual(readFileSync(file("../../public/sounds/tones/donexto-3a-pulso-bot.mp3")), selloA);
  // El clásico es exactamente el tono original de producción (alert-es.mp3 antes de #278, commit 7c41359).
  const classic = readFileSync(file("../../public/sounds/tones/donexto-classic.mp3"));
  try {
    const original = execFileSync("git", ["show", "7c41359:frontend/public/sounds/alert-es.mp3"], {
      cwd: new URL("../../../", import.meta.url),
      maxBuffer: 10_000_000,
    });
    assert.deepEqual(classic, original);
  } catch (error) {
    if ((error as { code?: string }).code !== "ENOENT" && !(error as { status?: number }).status) throw error;
  }
  assert.equal(classic.length, 11955);
});

test("tone preference defaults to Pulso Bot and ignores invalid or unavailable storage", () => {
  assert.equal(tonesModule({}).getNotificationToneId(), "3a-pulso-bot");
  assert.equal(tonesModule(undefined).getNotificationToneId(), "3a-pulso-bot");
  const blocked = tonesModule({ localStorage: { getItem() { throw new Error("x"); }, setItem() { throw new Error("x"); } } });
  assert.equal(blocked.getNotificationToneId(), "3a-pulso-bot");
  assert.equal(blocked.setNotificationToneId("classic"), "classic");
  const store = new Map<string, string>([["donexto_notification_tone", "no-existe"]]);
  const mod = tonesModule({ localStorage: { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => { store.set(k, v); } } });
  assert.equal(mod.getNotificationToneId(), "3a-pulso-bot");
  assert.equal(mod.setNotificationToneId("8-knock-nexto"), "8-knock-nexto");
  assert.equal(store.get("donexto_notification_tone"), "8-knock-nexto");
  assert.equal(mod.getNotificationToneId(), "8-knock-nexto");
  assert.equal(mod.setNotificationToneId("<script>"), "3a-pulso-bot");
  assert.equal(mod.getNotificationToneId(), "3a-pulso-bot");
});

test("alerts play the tone chosen in settings", async () => {
  for (const [id, , name] of EXPECTED_TONES) {
    if (id === "3a-pulso-bot") continue;
    const h = setup({ storedTone: id });
    await h.api.playAlertTone("es", 0.6);
    assert.equal(h.audio.length, 1, id);
    assert.equal(h.audio[0].src, "/sounds/tones/" + name);
    assert.equal(h.audio[0].volume, 0.6);
  }
  for (const storedTone of [undefined, "3a-pulso-bot", "desconocido"]) {
    const h = setup({ storedTone });
    await h.api.playAlertTone("fr", 0.6);
    assert.equal(h.audio[0].src, "/sounds/donexto-notify.mp3");
  }
});

test("Android plays its bundled Pulso Bot only while that is the chosen tone", async () => {
  const other = setup({ native: "ok", storedTone: "en-14-nexto-robot" });
  await other.api.playAlertTone("es", 0.5);
  assert.equal(other.native.length, 0);
  assert.equal(other.audio[0].src, "/sounds/tones/donexto-en-14-nexto-robot.mp3");

  const chosen = setup({ native: "ok", storedTone: "classic" });
  await chosen.api.previewNotificationTone("3a-pulso-bot", 0.5);
  assert.deepEqual(chosen.native, [0.5]);
});

test("preview plays any catalog tone without changing the saved choice", async () => {
  const h = setup({ storedTone: "2-brisa" });
  for (const [id, , name] of EXPECTED_TONES) {
    await h.api.previewNotificationTone(id, 0.4);
    const last = h.audio[h.audio.length - 1];
    assert.equal(last.src, id === "3a-pulso-bot" ? "/sounds/donexto-notify.mp3" : "/sounds/tones/" + name);
  }
  assert.equal(h.audio.length, 15);
  await h.api.previewNotificationTone(null, 0.4);
  assert.equal(h.audio[h.audio.length - 1].src, "/sounds/tones/donexto-2-brisa.mp3");
  await h.api.previewNotificationTone("inventado", 0.4);
  assert.equal(h.audio[h.audio.length - 1].src, "/sounds/tones/donexto-2-brisa.mp3");
  await h.api.playAlertTone("es", 0.4);
  assert.equal(h.audio[h.audio.length - 1].src, "/sounds/tones/donexto-2-brisa.mp3");
});

test("a chosen tone that fails to load falls back to the harmonic tone, never speech", async () => {
  const h = setup({ storedTone: "classic", audioFails: true });
  await h.api.playAlertTone("es", 0.5);
  assert.equal(h.started(), 1);
  assert.equal(h.spoken(), 0);
});

test("settings offer the 15 tones with labels in every language", () => {
  const view = text("../../components/nucleo/SettingsView.tsx");
  assert.match(view, /id="nx-tone"/);
  assert.match(view, /setNotificationToneId\(next\)/);
  assert.match(view, /props\.onPreviewSound\(toneId\)/);
  const copy = text("./copy.ts");
  const tones = tonesModule({});
  const keys = [...tones.NOTIFICATION_TONES.map((t) => t.labelKey), ...tones.NOTIFICATION_TONE_GROUPS.map((g) => g.labelKey), "toneLabel", "toneHelp"];
  for (const key of keys) {
    const lines = copy.split("\n").filter((l) => l.trim().startsWith(key + ":"));
    assert.equal(lines.length, 5, key);
    for (const line of lines) assert.doesNotMatch(line, /\bR[1-4]\b|\bN[1-4]\b|%/);
  }
});
