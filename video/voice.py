"""Voiceover providers for the weekly stats video.

Default engine is Kokoro-82M (Apache-2.0). Piper stays available as a fallback.
If ELEVENLABS_API_KEY or OPENAI_API_KEY is set, that paid provider is used
automatically. Scene length follows the processed spoken line.
"""
from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.request
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

KOKORO_VOICE = "am_michael"
KOKORO_SPEED = 1.0
PIPER_VOICE = "en_US-joe-medium"
PIPER_LENGTH_SCALE = 1.04
MODEL_DIR = Path(__file__).resolve().parent / ".voices"
SAMPLE_RATE = 24000


@dataclass
class Spoken:
    text: str
    wav: Path
    duration: float
    phrases: list[tuple[float, float, str]]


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


def light_filter() -> str:
    """Gentle EQ, compression, and a very short room tail. No pitch shift."""
    return ",".join(
        [
            "highpass=f=70",
            "equalizer=f=160:t=q:w=0.8:g=1.2",
            "acompressor=threshold=-20dB:ratio=2:attack=12:release=90:makeup=1.4",
            "aecho=0.96:0.92:14:0.035",
            "alimiter=limit=0.96",
        ]
    )


def process_voice(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-i", str(src), "-af", light_filter(), "-ac", "1", str(dest)]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace")[-1500:]
        raise RuntimeError(f"voice processing failed:\n{err}")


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


class KokoroProvider:
    name = "kokoro"

    def __init__(self, voice: str = KOKORO_VOICE, speed: float = KOKORO_SPEED):
        self.voice = voice
        self.speed = speed
        self._pipes: dict[str, object] = {}

    def available(self) -> bool:
        try:
            import kokoro  # noqa: F401
        except Exception:
            return False
        return True

    def _pipeline(self, voice: str):
        from kokoro import KPipeline

        lang = "b" if voice.startswith("b") else "a"
        if lang not in self._pipes:
            self._pipes[lang] = KPipeline(lang_code=lang, repo_id="hexgrad/Kokoro-82M")
        return self._pipes[lang]

    def speak(self, text: str, dest: Path) -> None:
        chunks = []
        for _, _, audio in self._pipeline(self.voice)(text, voice=self.voice, speed=self.speed):
            if audio is not None:
                chunks.append(np.asarray(audio, dtype=np.float32))
        if not chunks:
            raise RuntimeError(f"Kokoro produced no audio for: {text}")
        _write_wav(dest, np.concatenate(chunks), SAMPLE_RATE)


class PiperProvider:
    name = "piper"

    def __init__(self, voice: str = PIPER_VOICE, length_scale: float = PIPER_LENGTH_SCALE):
        self.voice_name = voice
        self.length_scale = length_scale
        self._voice = None
        self._sr = 22050

    def available(self) -> bool:
        try:
            import piper  # noqa: F401
            return True
        except Exception:
            try:
                import piper_tts  # noqa: F401
                return True
            except Exception:
                return False

    def _ensure(self) -> Path:
        locale, rest = self.voice_name.split("-", 1)
        speaker, quality = rest.rsplit("-", 1)
        lang = locale.split("_", 1)[0]
        base = (
            "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
            f"{lang}/{locale}/{speaker}/{quality}/{self.voice_name}"
        )
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        onnx = MODEL_DIR / f"{self.voice_name}.onnx"
        cfg = MODEL_DIR / f"{self.voice_name}.onnx.json"
        for path, url in ((onnx, base + ".onnx"), (cfg, base + ".onnx.json")):
            if path.exists() and path.stat().st_size > 1000:
                continue
            print(f"downloading {url}")
            urllib.request.urlretrieve(url, path)
        return onnx

    def speak(self, text: str, dest: Path) -> None:
        try:
            from piper import PiperVoice, SynthesisConfig
        except Exception:
            from piper_tts import PiperVoice, SynthesisConfig

        if self._voice is None:
            self._voice = PiperVoice.load(str(self._ensure()), include_alignments=False)
            self._sr = self._voice.config.sample_rate
        cfg = SynthesisConfig(length_scale=self.length_scale, sentence_silence=0.08)
        chunks = list(self._voice.synthesize(text, syn_config=cfg))
        if not chunks:
            raise RuntimeError(f"Piper produced no audio for: {text}")
        audio = np.concatenate([c.audio_float_array for c in chunks])
        _write_wav(dest, audio, self._sr)


class ElevenLabsProvider:
    name = "elevenlabs"

    def available(self) -> bool:
        return bool(os.environ.get("ELEVENLABS_API_KEY"))

    def speak(self, text: str, dest: Path) -> None:
        key = os.environ["ELEVENLABS_API_KEY"]
        voice_id = os.environ.get("ELEVENLABS_VOICE_ID", "pNInz6obpgDQGcFmaJgB")
        model_id = os.environ.get("ELEVENLABS_MODEL_ID", "eleven_multilingual_v2")
        req = urllib.request.Request(
            f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
            data=json.dumps({"text": text, "model_id": model_id}).encode(),
            headers={
                "xi-api-key": key,
                "Content-Type": "application/json",
                "Accept": "audio/mpeg",
            },
            method="POST",
        )
        _download_audio(req, dest)


class OpenAIProvider:
    name = "openai"

    def available(self) -> bool:
        return bool(os.environ.get("OPENAI_API_KEY"))

    def speak(self, text: str, dest: Path) -> None:
        key = os.environ["OPENAI_API_KEY"]
        payload = {
            "model": os.environ.get("OPENAI_TTS_MODEL", "tts-1"),
            "voice": os.environ.get("OPENAI_TTS_VOICE", "onyx"),
            "input": text,
            "response_format": "wav",
        }
        req = urllib.request.Request(
            "https://api.openai.com/v1/audio/speech",
            data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            method="POST",
        )
        _download_audio(req, dest)


def _download_audio(req: urllib.request.Request, dest: Path) -> None:
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:400]
        raise RuntimeError(f"TTS request failed ({e.code}): {detail}") from e
    tmp = dest.with_suffix(".download")
    tmp.write_bytes(raw)
    cmd = ["ffmpeg", "-y", "-i", str(tmp), "-ac", "1", "-ar", str(SAMPLE_RATE), str(dest)]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    tmp.unlink(missing_ok=True)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace")[-800:]
        raise RuntimeError(f"could not decode TTS audio:\n{err}")


def resolve_engine(requested: str = "auto") -> str:
    requested = (requested or "auto").lower()
    if requested != "auto":
        return requested
    if os.environ.get("ELEVENLABS_API_KEY"):
        return "elevenlabs"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai"
    return "kokoro"


def make_provider(engine: str):
    engine = engine.lower()
    if engine == "kokoro":
        return KokoroProvider()
    if engine == "piper":
        return PiperProvider()
    if engine == "elevenlabs":
        return ElevenLabsProvider()
    if engine == "openai":
        return OpenAIProvider()
    raise ValueError(f"unknown TTS engine: {engine}")


def synthesize_lines(lines: list[str], out_dir: Path, engine: str = "kokoro", voice: str | None = None) -> list[Spoken]:
    provider = make_provider(engine)
    if voice and hasattr(provider, "voice"):
        provider.voice = voice
    if voice and hasattr(provider, "voice_name"):
        provider.voice_name = voice
    if not provider.available():
        raise RuntimeError(f"{engine} TTS is not available")
    spoken: list[Spoken] = []
    out_dir.mkdir(parents=True, exist_ok=True)
    for i, text in enumerate(lines):
        raw = out_dir / f"vo_{i:02d}_raw.wav"
        wav = out_dir / f"vo_{i:02d}.wav"
        provider.speak(text, raw)
        process_voice(raw, wav)
        duration = wav_duration(wav)
        spoken.append(Spoken(text=text, wav=wav, duration=duration, phrases=_even_phrases(text, duration)))
        print(f"  VO {duration:.2f}s  {text}")
    return spoken


def voice_available(engine: str = "kokoro") -> bool:
    try:
        return make_provider(engine).available()
    except Exception:
        return False
