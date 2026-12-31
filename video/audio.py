"""Original royalty-free pulse, plus voiceover mix with ducking."""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np


def _read_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if sw != 2:
        raise RuntimeError(f"expected 16-bit wav: {path}")
    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        audio = audio.reshape(-1, ch).mean(axis=1)
    return audio, sr


def _resample(audio: np.ndarray, src: int, dst: int) -> np.ndarray:
    if src == dst or len(audio) == 0:
        return audio
    n = int(round(len(audio) * dst / src))
    x = np.linspace(0, 1, len(audio), endpoint=False)
    xi = np.linspace(0, 1, n, endpoint=False)
    return np.interp(xi, x, audio).astype(np.float32)


def write_wav(path: Path, audio: np.ndarray, sr: int = 44100) -> None:
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def write_beat(path: Path, duration: float, sr: int = 44100, bpm: float = 128.0) -> None:
    n = int(duration * sr)
    t = np.arange(n) / sr
    audio = np.zeros(n, dtype=np.float64)
    beat = 60.0 / bpm

    def env_exp(length: int, decay: float) -> np.ndarray:
        x = np.arange(length) / sr
        return np.exp(-x * decay)

    kick_len = int(0.16 * sr)
    kick_t = np.arange(kick_len) / sr
    kick = np.sin(2 * np.pi * (90 * np.exp(-kick_t * 18) + 42) * kick_t) * env_exp(kick_len, 16)

    hat_len = int(0.035 * sr)
    rng = np.random.default_rng(7)
    hat = rng.uniform(-1, 1, hat_len) * env_exp(hat_len, 60)

    bass = 0.06 * np.sin(2 * np.pi * 55 * t) * (0.55 + 0.45 * np.sin(2 * np.pi * (bpm / 60.0) * t) ** 2)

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
    fade = int(0.08 * sr)
    audio[:fade] *= np.linspace(0, 1, fade)
    audio[-fade:] *= np.linspace(1, 0, fade)
    peak = np.max(np.abs(audio)) or 1.0
    audio = np.clip(audio / peak * 0.70, -1, 1)
    write_wav(path, audio.astype(np.float32), sr)


def mix_voiceover(
    beat_path: Path,
    clips: list[tuple[float, Path]],
    dest: Path,
    duration: float,
    sr: int = 44100,
) -> None:
    """Lay voice clips on the beat and duck the beat while speech is active."""
    beat, beat_sr = _read_wav(beat_path)
    beat = _resample(beat, beat_sr, sr)
    n = int(duration * sr)
    if len(beat) < n:
        beat = np.pad(beat, (0, n - len(beat)))
    beat = beat[:n].astype(np.float32)

    voice = np.zeros(n, dtype=np.float32)
    envelope = np.zeros(n, dtype=np.float32)
    for start, path in clips:
        clip, clip_sr = _read_wav(path)
        clip = _resample(clip, clip_sr, sr)
        i0 = int(start * sr)
        i1 = min(n, i0 + len(clip))
        if i0 >= n or i1 <= i0:
            continue
        voice[i0:i1] += clip[: i1 - i0]
        envelope[i0:i1] = 1.0

    # Smooth duck so the beat drops under speech and comes back between lines.
    win = max(1, int(0.06 * sr))
    kernel = np.ones(win, dtype=np.float32) / win
    duck = np.convolve(envelope, kernel, mode="same")
    beat_gain = 0.55 * (1.0 - 0.78 * duck)
    mixed = beat * beat_gain + voice * 0.95
    peak = np.max(np.abs(mixed)) or 1.0
    if peak > 0.98:
        mixed = mixed / peak * 0.98
    write_wav(dest, mixed, sr)
