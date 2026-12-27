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

  const window: Record<string, unknown> = {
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
      throw new Error("Unexpected import " + name);
    },
  };
  if (!options.audioMissing) context.Audio = FakeAudio;
  const compiled = ts.transpileModule(text("./speech.ts"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2017 },
  }).outputText;
  vm.runInNewContext(compiled, context);
  const api = context.exports as {
    playAlertTone: (language: string, volume: number) => Promise<void>;
    ACTIVE_ALERT_TONE: string;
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
