"""Original royalty-free pulse generated with numpy. No samples, no copyrighted music."""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np


def write_beat(path: Path, duration: float, sr: int = 44100, bpm: float = 118.0) -> None:
    n = int(duration * sr)
    t = np.arange(n) / sr
    audio = np.zeros(n, dtype=np.float64)
    beat = 60.0 / bpm

    def env_exp(length: int, decay: float) -> np.ndarray:
        x = np.arange(length) / sr
        return np.exp(-x * decay)

    # Soft kick on each beat.
    kick_len = int(0.18 * sr)
    kick_t = np.arange(kick_len) / sr
    kick = np.sin(2 * np.pi * (90 * np.exp(-kick_t * 18) + 42) * kick_t) * env_exp(kick_len, 14)

    # Closed hat on eighth notes.
    hat_len = int(0.04 * sr)
    rng = np.random.default_rng(7)
    hat = rng.uniform(-1, 1, hat_len) * env_exp(hat_len, 55)

    # Quiet sub pulse.
    bass = 0.07 * np.sin(2 * np.pi * 55 * t) * (0.55 + 0.45 * np.sin(2 * np.pi * (bpm / 60.0) * t) ** 2)

    step = beat / 2.0
    hits = int(duration / step) + 2
    for i in range(hits):
        start = int(i * step * sr)
        if start >= n:
            break
        if i % 2 == 0:
            end = min(n, start + kick_len)
            audio[start:end] += 0.55 * kick[: end - start]
        end = min(n, start + hat_len)
        audio[start:end] += 0.08 * hat[: end - start]

    audio += bass
    # Fade in/out so the loop doesn't click on phones.
    fade = int(0.12 * sr)
    audio[:fade] *= np.linspace(0, 1, fade)
    audio[-fade:] *= np.linspace(1, 0, fade)
    peak = np.max(np.abs(audio)) or 1.0
    audio = np.clip(audio / peak * 0.72, -1, 1)
    pcm = (audio * 32767).astype(np.int16)

    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
