"""Free offline voiceover with Piper. Scene length follows the spoken line."""
from __future__ import annotations

import urllib.request
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

VOICE_NAME = "en_US-lessac-medium"
VOICE_BASE = (
    "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/"
    + VOICE_NAME
)
MODEL_DIR = Path(__file__).resolve().parent / ".voices"
LENGTH_SCALE = 0.84


@dataclass
class Spoken:
    text: str
    wav: Path
    duration: float
    phrases: list[tuple[float, float, str]]  # start, end, caption text relative to clip


def model_paths() -> tuple[Path, Path]:
    return MODEL_DIR / f"{VOICE_NAME}.onnx", MODEL_DIR / f"{VOICE_NAME}.onnx.json"


def ensure_voice() -> Path:
    onnx, cfg = model_paths()
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for path, url in ((onnx, VOICE_BASE + ".onnx"), (cfg, VOICE_BASE + ".onnx.json")):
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


def _phrases_from_alignments(text: str, alignments, sr: int) -> list[tuple[float, float, str]]:
    """Group spoken words into short on-screen phrases using Piper alignments."""
    words = [w for w in text.replace("—", " ").split() if w]
    if not alignments:
        return _even_phrases(text, 0.0)

    # Space phonemes mark word boundaries in Piper's espeak output.
    groups: list[tuple[float, float]] = []
    t = 0.0
    start = 0.0
    in_word = False
    for al in alignments:
        dur = al.num_samples / sr
        phon = al.phoneme
        if phon in {" ", "^", "$"} or phon.strip() == "":
            if in_word:
                groups.append((start, t))
                in_word = False
        else:
            if not in_word:
                start = t
                in_word = True
        t += dur
    if in_word:
        groups.append((start, t))

    if len(groups) != len(words):
        total = t or 1.0
        return _even_phrases(text, total)

    phrases: list[tuple[float, float, str]] = []
    i = 0
    while i < len(words):
        j = min(len(words), i + 4)
        # Keep a phrase on one breath: extend a little if the next word is tiny.
        chunk = " ".join(words[i:j])
        phrases.append((groups[i][0], groups[j - 1][1], chunk))
        i = j
    return phrases


def _even_phrases(text: str, duration: float) -> list[tuple[float, float, str]]:
    words = [w for w in text.split() if w]
    if not words:
        return []
    duration = max(duration, 0.4)
    groups = []
    i = 0
    parts = []
    while i < len(words):
        parts.append(words[i : i + 4])
        i += 4
    slot = duration / len(parts)
    for n, part in enumerate(parts):
        groups.append((n * slot, (n + 1) * slot, " ".join(part)))
    return groups


def synthesize_lines(lines: list[str], out_dir: Path) -> list[Spoken]:
    from piper import PiperVoice, SynthesisConfig

    model = ensure_voice()
    voice = PiperVoice.load(str(model), include_alignments=True)
    cfg = SynthesisConfig(length_scale=LENGTH_SCALE, sentence_silence=0.02)
    sr = voice.config.sample_rate
    spoken: list[Spoken] = []
    out_dir.mkdir(parents=True, exist_ok=True)
    for i, text in enumerate(lines):
        chunks = list(voice.synthesize(text, syn_config=cfg, include_alignments=True))
        if not chunks:
            raise RuntimeError(f"Piper produced no audio for: {text}")
        audio = np.concatenate([c.audio_float_array for c in chunks])
        alignments = []
        for c in chunks:
            if c.phoneme_alignments:
                alignments.extend(c.phoneme_alignments)
        wav = out_dir / f"vo_{i:02d}.wav"
        _write_wav(wav, audio, sr)
        duration = len(audio) / sr
        phrases = _phrases_from_alignments(text, alignments or None, sr)
        if phrases and phrases[-1][1] <= 0:
            phrases = _even_phrases(text, duration)
        spoken.append(Spoken(text=text, wav=wav, duration=duration, phrases=phrases))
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
