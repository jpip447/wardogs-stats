"""Deep male announcer voiceover with Piper plus a short arena treatment.

The voice is a stock Piper model, not a clone of any real person, and the
processing uses only ffmpeg filters. Scene length follows the processed line.
"""
from __future__ import annotations

import subprocess
import urllib.request
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

# Deepest stock male voice that stayed intelligible after the announcer chain.
VOICE_NAME = "en_US-joe-medium"
MODEL_DIR = Path(__file__).resolve().parent / ".voices"
# Slightly slower than conversational TTS so each callout lands.
LENGTH_SCALE = 1.04
# About a third of a semitone down. Larger drops made the callouts harder to follow.
PITCH_RATIO = 0.985


@dataclass
class Spoken:
    text: str
    wav: Path
    duration: float
    phrases: list[tuple[float, float, str]]


def model_paths(voice_name: str = VOICE_NAME) -> tuple[Path, Path]:
    return MODEL_DIR / f"{voice_name}.onnx", MODEL_DIR / f"{voice_name}.onnx.json"


def voice_url(voice_name: str = VOICE_NAME) -> str:
    # rhasspy layout: en/en_US/joe/medium/en_US-joe-medium.onnx
    locale, rest = voice_name.split("-", 1)
    speaker, quality = rest.rsplit("-", 1)
    lang = locale.split("_", 1)[0]
    return f"https://huggingface.co/rhasspy/piper-voices/resolve/main/{lang}/{locale}/{speaker}/{quality}/{voice_name}"


def ensure_voice(voice_name: str = VOICE_NAME) -> Path:
    onnx = MODEL_DIR / f"{voice_name}.onnx"
    cfg = MODEL_DIR / f"{voice_name}.onnx.json"
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    base = voice_url(voice_name)
    for path, url in ((onnx, base + ".onnx"), (cfg, base + ".onnx.json")):
        if path.exists() and path.stat().st_size > 1000:
            continue
        print(f"downloading {url}")
        urllib.request.urlretrieve(url, path)
    return onnx


def _write_wav(path: Path, audio: np.ndarray, sr: int) -> None:
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as wf:
        return wf.getnframes() / float(wf.getframerate())


def announcer_filter(sample_rate: int, pitch_ratio: float = PITCH_RATIO) -> str:
    """Slight pitch-down, low-end weight, compression, short arena echo, limiter."""
    parts: list[str] = []
    if abs(pitch_ratio - 1.0) > 0.001:
        parts.append(f"asetrate={int(sample_rate * pitch_ratio)}")
        parts.append(f"aresample={sample_rate}")
        parts.append(f"atempo={1.0 / pitch_ratio:.4f}")
    parts.extend(
        [
            "highpass=f=80",
            "bass=g=3:f=130:w=0.7",
            "equalizer=f=200:t=q:w=1:g=1.5",
            "acompressor=threshold=-18dB:ratio=3:attack=5:release=60:makeup=2",
            "aecho=0.92:0.85:18|36:0.08|0.04",
            "alimiter=limit=0.95",
        ]
    )
    return ",".join(parts)


def process_announcer(src: Path, dest: Path, sample_rate: int) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-i", str(src),
        "-af", announcer_filter(sample_rate),
        "-ac", "1",
        str(dest),
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace")[-1500:]
        raise RuntimeError(f"announcer processing failed:\n{err}")


def _even_phrases(text: str, duration: float) -> list[tuple[float, float, str]]:
    words = [w for w in text.split() if w]
    if not words:
        return []
    duration = max(duration, 0.4)
    parts = []
    i = 0
    while i < len(words):
        parts.append(words[i : i + 4])
        i += 4
    slot = duration / len(parts)
    return [(n * slot, (n + 1) * slot, " ".join(part)) for n, part in enumerate(parts)]


def synthesize_lines(
    lines: list[str],
    out_dir: Path,
    voice_name: str = VOICE_NAME,
    length_scale: float = LENGTH_SCALE,
) -> list[Spoken]:
    from piper import PiperVoice, SynthesisConfig

    model = ensure_voice(voice_name)
    voice = PiperVoice.load(str(model), include_alignments=False)
    cfg = SynthesisConfig(length_scale=length_scale, sentence_silence=0.08)
    sr = voice.config.sample_rate
    spoken: list[Spoken] = []
    out_dir.mkdir(parents=True, exist_ok=True)
    for i, text in enumerate(lines):
        chunks = list(voice.synthesize(text, syn_config=cfg))
        if not chunks:
            raise RuntimeError(f"Piper produced no audio for: {text}")
        audio = np.concatenate([c.audio_float_array for c in chunks])
        raw = out_dir / f"vo_{i:02d}_raw.wav"
        wav = out_dir / f"vo_{i:02d}.wav"
        _write_wav(raw, audio, sr)
        process_announcer(raw, wav, sr)
        duration = wav_duration(wav)
        spoken.append(Spoken(text=text, wav=wav, duration=duration, phrases=_even_phrases(text, duration)))
        print(f"  VO {duration:.2f}s  {text}")
    return spoken


def voice_available() -> bool:
    try:
        import piper  # noqa: F401
    except Exception:
        try:
            import piper_tts  # noqa: F401
        except Exception:
            return False
    return True
