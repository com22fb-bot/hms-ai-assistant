#!/usr/bin/env python3
"""Síntesis original de tres tonos de notificación para Donexto.

Solo usa ondas matemáticas: no contiene muestras ni grabaciones de terceros.
Requiere numpy, scipy y ffmpeg.

Desde la raíz del repositorio:
  python3 frontend/scripts/generate-alert-sounds.py --tone 3A --install
  python3 frontend/scripts/generate-alert-sounds.py --tone 1 --install
  python3 frontend/scripts/generate-alert-sounds.py --tone 2 --install
  python3 frontend/scripts/generate-alert-sounds.py --tone 3 --install

1 = Cristal, 2 = Brisa, 3 = Pulso.
3A = Pulso Bot, 3B = Nexto Chime, 3C = Pulso Oro.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np
from scipy import signal

SR = 44100


def hz(midi: float) -> float:
    return 440.0 * 2.0 ** ((midi - 69) / 12.0)


def smooth(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return 0.5 - 0.5 * np.cos(np.pi * x)


def note(freq: float, length: float, partials, attack=0.008, decay=0.16,
         sustain=0.12, release=0.22, glide=0.0) -> np.ndarray:
    n = int(round(length * SR))
    t = np.arange(n) / SR
    # ADSR: ataque cosenoidal, caída exponencial, sostenido bajo y salida suave.
    env = sustain + (1.0 - sustain) * np.exp(-np.maximum(t - attack, 0.0) / decay)
    env *= smooth(t / attack)
    env *= smooth((length - t) / release)
    inst = freq * (1.0 + glide * np.exp(-t / 0.018))
    phase = 2.0 * np.pi * np.cumsum(inst) / SR
    out = np.zeros(n)
    for ratio, amp, rate in partials:
        if freq * ratio < SR / 2:
            out += amp * np.sin(ratio * phase) * np.exp(-t * rate)
    out *= env
    out[0] = 0.0
    out[-1] = 0.0
    return out


MARIMBA_CRYSTAL = [
    (1.0, 1.00, 0.0),
    (2.0, 0.24, 3.5),
    (3.0, 0.075, 7.0),
    (4.0, 0.11, 9.0),
    (5.43, 0.025, 18.0),
]
DROP_BELL = [
    (1.0, 1.00, 0.0),
    (2.0, 0.30, 3.0),
    (3.0, 0.10, 5.5),
    (4.01, 0.055, 10.0),
]
WOOD = [
    (1.0, 1.00, 0.0),
    (2.0, 0.16, 6.0),
    (3.98, 0.10, 16.0),
    (4.0, 0.04, 8.0),
]


def render(duration, notes) -> np.ndarray:
    n = int(round(duration * SR))
    stereo = np.zeros((n, 2))
    for start, midi, amp, partials, kwargs, pan in notes:
        i = int(round(start * SR))
        s = note(hz(midi), duration - start, partials, **kwargs) * amp
        s = s[: n - i]
        left = np.cos((pan + 1.0) * np.pi / 4.0) * np.sqrt(2.0)
        right = np.sin((pan + 1.0) * np.pi / 4.0) * np.sqrt(2.0)
        stereo[i:i + len(s), 0] += s * left
        stereo[i:i + len(s), 1] += s * right

    dry = stereo.copy()
    # Reflexiones muy discretas, sin cola larga.
    for delay, gain in ((0.047, 0.075), (0.083, 0.045), (0.121, 0.025)):
        d = int(round(delay * SR))
        stereo[d:, 0] += dry[:-d, 1] * gain
        stereo[d:, 1] += dry[:-d, 0] * gain

    sos = signal.butter(2, 6500, btype="lowpass", fs=SR, output="sos")
    stereo = signal.sosfilt(sos, stereo, axis=0)
    t = np.arange(n) / SR
    fade = smooth(t / 0.004) * smooth((duration - t) / 0.16)
    stereo *= fade[:, None]
    stereo[0] = 0.0
    stereo[-1] = 0.0
    stereo *= (10 ** (-3.0 / 20.0)) / np.max(np.abs(stereo))
    return stereo


def proposals():
    return {
        # Sol5 -> Do6: cuarta ascendente, cálida y sobria.
        "donexto-tono-1-cristal": render(0.86, [
            (0.000, 79, 0.82, MARIMBA_CRYSTAL, dict(attack=0.009, decay=0.15, sustain=0.10, release=0.30), -0.10),
            (0.145, 84, 0.90, MARIMBA_CRYSTAL, dict(attack=0.009, decay=0.18, sustain=0.10, release=0.32), 0.10),
        ]),
        # Re5 -> Fa#5 -> La5: arpegio mayor luminoso con un leve deslizamiento de gota.
        "donexto-tono-2-brisa": render(0.94, [
            (0.000, 74, 0.76, DROP_BELL, dict(attack=0.007, decay=0.14, sustain=0.10, release=0.30, glide=-0.025), -0.14),
            (0.115, 78, 0.76, DROP_BELL, dict(attack=0.007, decay=0.15, sustain=0.10, release=0.30, glide=-0.020), 0.00),
            (0.230, 81, 0.84, DROP_BELL, dict(attack=0.008, decay=0.18, sustain=0.10, release=0.32, glide=-0.015), 0.14),
        ]),
        # Doble toque: La5 y Mi5, madera suave con un toque cristalino.
        "donexto-tono-3-pulso": render(0.70, [
            (0.000, 81, 0.90, WOOD, dict(attack=0.006, decay=0.085, sustain=0.05, release=0.22), -0.06),
            (0.165, 76, 0.82, WOOD, dict(attack=0.007, decay=0.110, sustain=0.05, release=0.25), 0.06),
        ]),
    }


def write_wav(path: Path, data: np.ndarray) -> None:
    pcm = np.round(np.clip(data, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def encode(wav: Path, dest: Path, ext: str) -> None:
    codec = ["-codec:a", "libmp3lame", "-b:a", "192k"] if ext == "mp3" else ["-codec:a", "libvorbis", "-q:a", "5"]
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-ar", str(SR),
         "-map_metadata", "-1", *codec, str(dest)],
        check=True,
    )


TONES = {
    1: ("donexto-tono-1-cristal", "cristal"),
    2: ("donexto-tono-2-brisa", "brisa"),
    3: ("donexto-tono-3-pulso", "pulso"),
    "3A": ("donexto-sello-3A-pulso-bot", "sello_a"),
    "3B": ("donexto-sello-3B-nexto-chime", "sello_b"),
    "3C": ("donexto-sello-3C-pulso-oro", "sello_c"),
}


def replace_once(path: Path, pattern: str, replacement: str) -> None:
    text = path.read_text(encoding="utf-8")
    updated, count = re.subn(pattern, replacement, text)
    if count != 1:
        raise SystemExit(f"No se pudo actualizar {path}: {pattern}")
    path.write_text(updated, encoding="utf-8")


def install(repo: Path, tone, chosen: Path, wav: Path) -> None:
    _, key = TONES[tone]
    public = repo / "frontend" / "public" / "sounds"
    raw = repo / "mobile" / "android-native" / "app" / "src" / "main" / "res" / "raw"
    public.mkdir(parents=True, exist_ok=True)
    raw.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(chosen, public / "donexto-notify.mp3")
    shutil.copyfile(chosen, raw / "donexto_notify.mp3")
    ogg = wav.with_suffix(".ogg")
    encode(wav, ogg, "ogg")
    if tone in ("3A", "3B", "3C"):
        # Compensa también la variación de pico de la codificación Ogg.
        spec = importlib.util.spec_from_file_location(
            "donexto_signature_measure", Path(__file__).with_name("generate-signature-sounds.py")
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with wave.open(str(wav), "rb") as w:
            original = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").reshape(-1, 2) / 32767.0
        gain = 1.0
        for _ in range(3):
            peak = module.measure(ogg)["max_db"]
            if abs(peak + 1.0) <= .1:
                break
            gain *= 10 ** ((-1.0 - peak) / 20)
            adjusted = wav.with_name(wav.stem + "-ogg.wav")
            write_wav(adjusted, original * gain)
            encode(adjusted, ogg, "ogg")
    # Rutas antiguas: clientes con código anterior también escuchan el tono nuevo.
    for lang in ("es", "en", "fr", "it", "pt"):
        shutil.copyfile(chosen, public / f"alert-{lang}.mp3")
        shutil.copyfile(ogg, public / f"alert-{lang}.ogg")

    replace_once(
        repo / "frontend" / "lib" / "nucleo" / "speech.ts",
        r'(export const ACTIVE_ALERT_TONE: keyof typeof FALLBACK_TONES = ")[a-z0-9_]+(";)',
        rf"\g<1>{key}\g<2>",
    )
    replace_once(
        repo / "mobile" / "android-native" / "app" / "src" / "main" / "java" / "com" / "donexto" / "app" / "MainActivity.java",
        r'(static final String NOTIFICATION_CHANNEL_ID = ")donexto_alerts_[a-z0-9_]+(";)',
        rf"\g<1>donexto_alerts_{key}_v1\g<2>",
    )


def parse_tone(value: str):
    value = value.upper()
    return int(value) if value.isdigit() else value


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=None, help="Carpeta donde guardar las tres propuestas.")
    p.add_argument("--tone", type=parse_tone, choices=list(TONES), default="3A")
    p.add_argument("--install", action="store_true", help="Instala el tono elegido en la web y en Android.")
    p.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    args = p.parse_args()
    if args.tone in (1, 2, 3):
        sounds = proposals()
    else:
        spec = importlib.util.spec_from_file_location(
            "donexto_signature_sounds", Path(__file__).with_name("generate-signature-sounds.py")
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sounds = module.make()
    with tempfile.TemporaryDirectory() as tmp:
        out = args.out or Path(tmp) / "out"
        out.mkdir(parents=True, exist_ok=True)
        for name, data in sounds.items():
            wav = Path(tmp) / f"{name}.wav"
            write_wav(wav, data)
            encode(wav, out / f"{name}.mp3", "mp3")
            if args.tone not in (1, 2, 3):
                # Compensa la variación de pico que introduce la codificación MP3.
                for _ in range(3):
                    peak = module.measure(out / f"{name}.mp3")["max_db"]
                    if abs(peak + 1.0) <= .1:
                        break
                    data = data * 10 ** ((-1.0 - peak) / 20)
                    write_wav(wav, data)
                    encode(wav, out / f"{name}.mp3", "mp3")
        if args.install:
            name = TONES[args.tone][0]
            install(args.repo, args.tone, out / f"{name}.mp3", Path(tmp) / f"{name}.wav")
    print(json.dumps({name: round(len(data) / SR, 3) for name, data in sounds.items()}))


if __name__ == "__main__":
    main()
