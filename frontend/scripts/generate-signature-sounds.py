#!/usr/bin/env python3
"""Sellos originales de Donexto derivados del Tono 3 (Pulso). Sin muestras externas."""
import json
import re
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from scipy import signal
from scipy.io import wavfile

SR = 44100
OUT = Path(tempfile.gettempdir()) / "donexto_sounds"

def hz(m):
    return 440.0 * 2 ** ((m - 69) / 12)

def smooth(x):
    x = np.clip(x, 0, 1)
    return 0.5 - 0.5 * np.cos(np.pi * x)

WOOD = [(1, 1.0, 0), (2, .16, 6), (3.98, .07, 16)]
CRYSTAL = [(1, 1.0, 0), (2, .22, 3.5), (3, .06, 7), (4, .045, 12)]
BELL = [(1, 1.0, 0), (2, .28, 2.8), (3, .08, 5), (4.01, .04, 9)]

class Sound:
    def __init__(self, duration):
        self.duration = duration
        self.x = np.zeros((int(round(duration * SR)), 2))

    def add(self, start, midi, amp=.8, decay=.22, sustain=.18, attack=.008,
            partials=WOOD, pan=0, glide=0, fm=0, length=None):
        off = int(round(start * SR))
        n = len(self.x) - off
        if length is not None:
            n = min(n, int(round(length * SR)))
        t = np.arange(n) / SR
        d = n / SR
        f = hz(midi)
        freq = f * 2 ** (glide * np.exp(-t / .025) / 12)
        phase = 2 * np.pi * np.cumsum(freq) / SR
        env = (sustain + (1 - sustain) * np.exp(-np.maximum(t - attack, 0) / decay))
        env *= smooth(t / attack) * smooth((d - t) / min(.16, d * .45))
        s = np.zeros(n)
        for ratio, a, dec in partials:
            if f * ratio < 6500:
                mod = fm * np.exp(-t / .09) * np.sin(2 * phase)
                s += a * np.sin(ratio * phase + mod) * np.exp(-t * dec)
        s *= env * amp
        angle = (pan + 1) * np.pi / 4
        self.x[off:off+n, 0] += s * np.cos(angle) * np.sqrt(2)
        self.x[off:off+n, 1] += s * np.sin(angle) * np.sqrt(2)

    def finish(self):
        dry = self.x.copy()
        for delay, gain in ((.047, .07), (.083, .045), (.121, .025)):
            k = int(delay * SR)
            self.x[k:] += dry[:-k, ::-1] * gain
        x = signal.sosfilt(signal.butter(2, 350, btype="highpass", fs=SR, output="sos"), self.x, axis=0)
        x = signal.sosfilt(signal.butter(4, 5200, btype="lowpass", fs=SR, output="sos"), x, axis=0)
        t = np.arange(len(x)) / SR
        fade = smooth(t / .005) * smooth((self.duration - t) / .12)
        x *= fade[:, None]
        x /= np.max(np.abs(x))

        # Compresión suave para dar presencia sin recortar ni saturar.
        best = None
        for threshold_db in np.arange(-2, -24, -1):
            th = 10 ** (threshold_db / 20)
            level = np.max(np.abs(x), axis=1)
            # Envolvente suavizada, igual en ambos canales.
            env = signal.sosfiltfilt(signal.butter(1, 35, fs=SR, output="sos"), level)
            env = np.maximum(np.abs(env), 1e-8)
            ratio = 3.0
            gain = np.where(env > th, (env / th) ** (1 / ratio - 1), 1.0)
            y = x * gain[:, None]
            y /= np.max(np.abs(y))
            y *= 10 ** (-1.15 / 20)
            y[0] = 0
            y[-1] = 0
            mean = 20 * np.log10(np.sqrt(np.mean(y ** 2)))
            score = abs(mean + 11.5)
            if best is None or score < best[0]:
                best = (score, y.copy())
        return best[1]

def make():
    a = Sound(.88)
    # Pulso original: La5 -> Mi5, con cuerpo un poco más sostenido.
    a.add(0, 81, .90, decay=.14, sustain=.16, pan=-.06)
    a.add(.165, 76, .90, decay=.20, sustain=.20, pan=.06)
    a.add(.165, 76, .12, decay=.20, sustain=.12, partials=CRYSTAL)
    # Microdestello cálido de robot amigable: Do#6 -> Mi6.
    a.add(.43, 85, .25, decay=.065, sustain=.10, attack=.006, partials=CRYSTAL,
          pan=-.10, glide=-.35, fm=.22, length=.16)
    a.add(.515, 88, .23, decay=.10, sustain=.08, attack=.006, partials=CRYSTAL,
          pan=.10, glide=-.25, fm=.18, length=.30)

    b = Sound(.92)
    # Tres toques: La5, Mi5 y cierre luminoso en La.
    b.add(0, 81, .86, decay=.12, sustain=.12, partials=WOOD, pan=-.08)
    b.add(.145, 76, .88, decay=.13, sustain=.14, partials=WOOD, pan=.08)
    b.add(.31, 81, .82, decay=.23, sustain=.20, partials=CRYSTAL, fm=.12)
    b.add(.31, 76, .30, decay=.22, sustain=.16, partials=WOOD)
    b.add(.335, 85, .20, decay=.20, sustain=.10, partials=CRYSTAL, pan=-.12)
    b.add(.46, 88, .13, decay=.13, sustain=.06, partials=CRYSTAL, pan=.12,
          glide=.30, fm=.20)

    c = Sound(.94)
    # Doble pulso firme y campana ascendente elegante.
    c.add(0, 81, .92, decay=.13, sustain=.18, partials=WOOD, pan=-.05)
    c.add(0, 69, .24, decay=.12, sustain=.12, partials=WOOD)
    c.add(.17, 76, .94, decay=.16, sustain=.20, partials=WOOD, pan=.05)
    c.add(.17, 76, .16, decay=.16, sustain=.12, partials=BELL)
    c.add(.35, 81, .34, decay=.15, sustain=.10, partials=BELL, pan=-.10, fm=.16)
    c.add(.46, 85, .30, decay=.16, sustain=.10, partials=BELL, pan=0, glide=-.20, fm=.16)
    c.add(.57, 88, .25, decay=.15, sustain=.08, partials=BELL, pan=.10, glide=-.15, fm=.12)
    return {
        "donexto-sello-3A-pulso-bot": a.finish(),
        "donexto-sello-3B-nexto-chime": b.finish(),
        "donexto-sello-3C-pulso-oro": c.finish(),
    }

def measure(path):
    p = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "volumedetect",
                        "-f", "null", "-"], capture_output=True, text=True, check=True)
    mean = float(re.search(r"mean_volume: ([-\d.]+) dB", p.stderr).group(1))
    peak = float(re.search(r"max_volume: ([-\d.]+) dB", p.stderr).group(1))
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    y = np.frombuffer(raw, dtype="<f4").reshape(-1, 2)
    over = signal.resample_poly(y, 4, 1, axis=0)
    return {
        "duration": round(len(y) / SR, 3),
        "mean_db": mean,
        "max_db": peak,
        "true_peak_db": round(float(20 * np.log10(np.max(np.abs(over)))), 2),
        "clipped_samples": int(np.sum(np.abs(y) >= .999)),
    }

def main():
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        for name, x in make().items():
            wav = Path(tmp) / (name + ".wav")
            mp3 = OUT / (name + ".mp3")
            for _ in range(4):
                wavfile.write(wav, SR, np.round(np.clip(x, -1, 1) * 32767).astype("<i2"))
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(wav), "-ar", str(SR),
                                "-map_metadata", "-1", "-codec:a", "libmp3lame", "-b:a", "192k",
                                str(mp3)], check=True)
                m = measure(mp3)
                if abs(m["max_db"] + 1.0) <= .1:
                    break
                x *= 10 ** ((-1.0 - m["max_db"]) / 20)
            results[name] = m
    print(json.dumps(results, indent=2))

if __name__ == "__main__":
    main()
