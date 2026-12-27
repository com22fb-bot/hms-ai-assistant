#!/usr/bin/env python3
"""Sellos originales de Donexto derivados del Tono 3 (Pulso). Sin muestras externas."""
import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from scipy import signal
from scipy.io import wavfile

SR = 44100

def hz(m):
    return 440.0 * 2 ** ((m - 69) / 12)

def smooth(x):
    x = np.clip(x, 0, 1)
    return 0.5 - 0.5 * np.cos(np.pi * x)

# Madera cálida del Tono 3, con un destello breve de cristal.
WOOD_CRYSTAL = [(1, 1.0, 0), (2, .20, 4.5), (3, .035, 8), (3.98, .065, 16)]
ROUND = [(1, 1.0, 0), (2, .17, 3.2), (3, .045, 6.5), (4, .025, 12)]
GOLD = [(1, 1.0, 0), (2, .27, 3.0), (3, .10, 5.0), (4, .035, 10), (5, .018, 14)]
BOT = [(1, 1.0, 0), (2, .12, 4), (3, .035, 8)]

class Sound:
    def __init__(self, duration):
        self.duration = duration
        self.x = np.zeros((int(round(duration * SR)), 2))

    def mix(self, start, s, pan=0):
        off = int(round(start * SR))
        s = s[:len(self.x) - off]
        angle = (pan + 1) * np.pi / 4
        self.x[off:off+len(s), 0] += s * np.cos(angle) * np.sqrt(2)
        self.x[off:off+len(s), 1] += s * np.sin(angle) * np.sqrt(2)

    def add(self, start, midi, amp=.8, decay=.24, sustain=.22, attack=.008,
            partials=WOOD_CRYSTAL, pan=0, fm=0, length=None, release=.18):
        off = int(round(start * SR))
        n = len(self.x) - off
        if length is not None:
            n = min(n, int(round(length * SR)))
        t = np.arange(n) / SR
        d = n / SR
        f = hz(midi)
        phase = 2 * np.pi * f * t
        env = sustain + (1 - sustain) * np.exp(-np.maximum(t - attack, 0) / decay)
        env *= smooth(t / attack) * smooth((d - t) / min(release, d * .45))
        s = np.zeros(n)
        for ratio, a, dec in partials:
            if f * ratio < 5200:
                mod = fm * np.exp(-t / .08) * np.sin(phase)
                s += a * np.sin(ratio * phase + mod) * np.exp(-t * dec)
        self.mix(start, s * env * amp, pan)

    def chirp(self, start, first, last, length=.24, amp=.34):
        # Deslizamiento continuo y suave: un pequeño saludo de robot amigable.
        n = int(round(length * SR))
        t = np.arange(n) / SR
        midi = first + (last - first) * smooth(t / (length * .48))
        vibrato = .045 * np.sin(2 * np.pi * 9 * t) * smooth((t - .08) / .06)
        freq = 440 * 2 ** ((midi + vibrato - 69) / 12)
        phase = 2 * np.pi * np.cumsum(freq) / SR
        env = smooth(t / .018) * smooth((length - t) / (length * .62))
        s = np.sin(phase + .16 * np.sin(phase) * np.exp(-t / .10))
        s += .12 * np.sin(2 * phase) + .025 * np.sin(3 * phase)
        self.mix(start, s * env * amp)

    def finish(self):
        dry = self.x.copy()
        for delay, gain in ((.047, .065), (.083, .040), (.121, .020)):
            k = int(delay * SR)
            self.x[k:] += dry[:-k, ::-1] * gain
        x = signal.sosfilt(signal.butter(2, 300, btype="highpass", fs=SR, output="sos"), self.x, axis=0)
        x = signal.sosfilt(signal.butter(4, 4800, btype="lowpass", fs=SR, output="sos"), x, axis=0)
        t = np.arange(len(x)) / SR
        fade = smooth(t / .005) * smooth((self.duration - t) / .14)
        x *= fade[:, None]
        x /= np.max(np.abs(x))

        # Compresión enlazada y suave: conserva el timbre y evita distorsión.
        power = np.mean(x ** 2, axis=1)
        window = np.hanning(int(.012 * SR))
        window /= window.sum()
        env = np.sqrt(np.maximum(signal.fftconvolve(power, window, mode="same"), 0))
        env = np.maximum(env, 1e-8)
        best = None
        for threshold_db in np.arange(0, -25, -.5):
            th = 10 ** (threshold_db / 20)
            ratio = 2.5
            gain = np.where(env > th, (env / th) ** (1 / ratio - 1), 1.0)
            y = x * gain[:, None]
            y /= np.max(np.abs(y))
            y *= 10 ** (-1.05 / 20)
            y[0] = 0
            y[-1] = 0
            mean = 20 * np.log10(np.sqrt(np.mean(y ** 2)))
            score = abs(mean + 11.35)
            if best is None or score < best[0]:
                best = (score, y.copy())
        return best[1]

def make():
    # 3A: conserva La5 -> Mi5 y los 165 ms del Pulso original.
    a = Sound(.88)
    a.add(0, 81, .92, decay=.16, sustain=.30, pan=-.05, length=.29, release=.12)
    a.add(.165, 76, .94, decay=.23, sustain=.27, pan=.05, length=.36, release=.16)
    a.add(.165, 76, .13, decay=.20, sustain=.15, partials=ROUND, length=.34)
    # Micro-chirp ascendente Do#6 -> Mi6, seguido de un destello discreto.
    a.chirp(.435, 85, 88, length=.27, amp=.36)
    a.add(.565, 81, .17, decay=.12, sustain=.10, partials=BOT, attack=.012, fm=.12)

    # 3B: tres toques ascendentes, "Do-nex-to": Mi5 -> La5 -> Do#6.
    b = Sound(.92)
    b.add(0, 76, .88, decay=.17, sustain=.28, pan=-.06, length=.28, release=.13)
    b.add(.165, 81, .90, decay=.18, sustain=.28, pan=.06, length=.29, release=.14)
    b.add(.330, 85, .88, decay=.28, sustain=.25, partials=ROUND, fm=.12)
    b.add(.330, 76, .25, decay=.25, sustain=.20, partials=WOOD_CRYSTAL)
    b.add(.345, 81, .20, decay=.25, sustain=.18, partials=ROUND, pan=-.08)
    # Brillo futurista suave y armónico.
    b.chirp(.535, 88, 88.0, length=.25, amp=.12)

    # 3C: doble pulso firme; cada nota lleva su quinta y un quinto armónico suave.
    c = Sound(.90)
    c.add(0, 81, .88, decay=.18, sustain=.32, partials=GOLD, pan=-.05, length=.30, release=.13)
    c.add(.012, 88, .25, decay=.13, sustain=.16, partials=BOT, pan=.08, fm=.18, length=.28, release=.13)
    c.add(.165, 76, .94, decay=.30, sustain=.28, partials=GOLD, pan=.04)
    c.add(.180, 83, .39, decay=.25, sustain=.20, partials=ROUND, pan=-.06, fm=.22)
    c.add(.195, 88, .15, decay=.20, sustain=.12, partials=BOT, attack=.014)
    return {
        "donexto-sello-3A-pulso-bot": a.finish(),
        "donexto-sello-3B-nexto-chime": b.finish(),
        "donexto-sello-3C-pulso-oro": c.finish(),
    }

def measure(path):
    p = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "volumedetect",
                        "-f", "null", "-"], capture_output=True, text=True, check=True)
    mean = float(re.search(r"mean_volume: ([-0-9.]+) dB", p.stderr).group(1))
    peak = float(re.search(r"max_volume: ([-0-9.]+) dB", p.stderr).group(1))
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
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path(tempfile.gettempdir()) / "donexto_sounds")
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        for name, x in make().items():
            wav = Path(tmp) / (name + ".wav")
            mp3 = out / (name + ".mp3")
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
