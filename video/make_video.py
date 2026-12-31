#!/usr/bin/env python3
"""Render a weekly 9:16 WARDOGS stats video from data/wardogs.db.

Outputs an MP4, a caption file, and optional preview frames.
No auto-posting: download the files and post from your phone.

Data from WARDOGS Tracker (https://wardogstracker.gg).
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

from audio import mix_voiceover, write_beat  # noqa: E402
from render import FPS, H, W, frame_at, timeline  # noqa: E402
from stats import build_script, build_story, story_duration  # noqa: E402
from voice import resolve_engine, synthesize_lines, voice_available  # noqa: E402

HOOK_MIN, HOOK_MAX = 1.5, 4.0
BEAT_MIN, BEAT_MAX = 3.0, 8.5
END_MIN, END_MAX = 2.0, 4.0
GAP = 0.12


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default=str(REPO / "data" / "wardogs.db"))
    p.add_argument("--out", default=str(REPO / "video" / "out"))
    p.add_argument("--fps", type=int, default=FPS)
    p.add_argument("--no-audio", action="store_true")
    p.add_argument("--no-voice", action="store_true", help="disable voiceover and burned-in captions")
    p.add_argument(
        "--tts",
        default="auto",
        choices=("auto", "kokoro", "piper", "elevenlabs", "openai"),
        help="voice engine. auto uses a paid key if present, otherwise Kokoro",
    )
    p.add_argument("--piper", action="store_true", help="force the Piper fallback voice")
    p.add_argument("--preview-frames", default="", help="directory for a few PNG stills")
    p.add_argument("--dry-run", action="store_true", help="print beats and caption, do not render")
    return p.parse_args(argv)


def encode(frames_iter, n_frames: int, fps: int, wav: Path | None, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{W}x{H}",
        "-r", str(fps),
        "-i", "-",
    ]
    if wav is not None:
        cmd += ["-i", str(wav)]
    cmd += [
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-profile:v", "high",
        "-crf", "20",
        "-preset", "medium",
        "-movflags", "+faststart",
    ]
    if wav is not None:
        cmd += ["-c:a", "aac", "-b:a", "128k", "-shortest"]
    else:
        cmd += ["-an"]
    cmd.append(str(dest))
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for i, frame in enumerate(frames_iter):
            proc.stdin.write(frame.tobytes())
            if i % (fps * 4) == 0:
                print(f"  encoded frame {i}/{n_frames}", flush=True)
        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
        code = proc.wait()
    except Exception:
        proc.kill()
        raise
    if code != 0:
        raise SystemExit(f"ffmpeg failed ({code}):\n{stderr[-2000:]}")


def write_caption(path: Path, story) -> None:
    path.write_text(story.caption + "\n" + story.script, encoding="utf-8")


def _fit(vo_dur: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, vo_dur + GAP))


def apply_voice_timing(story, spoken) -> list[tuple[float, float, str]]:
    """Set scene lengths from voiceover and return absolute caption cues."""
    story.hook_duration = _fit(spoken[0].duration, HOOK_MIN, HOOK_MAX)
    # If the hook line is longer than the visual cap, keep the scene open until speech ends.
    if spoken[0].duration + 0.08 > story.hook_duration:
        story.hook_duration = spoken[0].duration + 0.08
    for beat, clip in zip(story.beats, spoken[1:-1]):
        beat.duration = max(BEAT_MIN, clip.duration + GAP)
        if beat.duration > BEAT_MAX and clip.duration + 0.08 <= BEAT_MAX:
            beat.duration = BEAT_MAX
        if clip.duration + 0.08 > beat.duration:
            beat.duration = clip.duration + 0.08
    story.end_duration = max(END_MIN, spoken[-1].duration + GAP)
    if spoken[-1].duration + 0.08 > story.end_duration:
        story.end_duration = spoken[-1].duration + 0.08

    cues: list[tuple[float, float, str]] = []
    t = 0.0
    durations = [story.hook_duration] + [b.duration for b in story.beats] + [story.end_duration]
    for clip, dur in zip(spoken, durations):
        # Keep captions readable: one or two phrases, never a single leftover word.
        sentences = [s.strip(" .") for s in re.split(r"(?<=\D)\.\s+", clip.text) if s.strip(" .")]
        if len(sentences) >= 2:
            chunks = sentences
        else:
            chunks = [clip.text.rstrip(".")]
        speak_end = min(dur, max(clip.duration, 0.4))
        slot = speak_end / len(chunks)
        for i, chunk in enumerate(chunks):
            cues.append((t + i * slot, t + (i + 1) * slot, chunk))
        t += dur
    story.script = build_script(story)
    return cues


def caption_at(cues: list[tuple[float, float, str]], seconds: float) -> str:
    for start, end, text in cues:
        if start <= seconds < end:
            return text
    return ""


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    db = Path(args.db)
    if not db.exists():
        print(f"database not found: {db}", file=sys.stderr)
        return 1
    if not shutil.which("ffmpeg"):
        print("ffmpeg is required", file=sys.stderr)
        return 1

    story = build_story(db)
    cues: list[tuple[float, float, str]] = []
    spoken = None
    use_voice = not args.no_voice and not args.no_audio
    engine = "piper" if args.piper else resolve_engine(args.tts)
    if use_voice and not voice_available(engine):
        if engine != "piper" and voice_available("piper"):
            print(f"warning: {engine} is not available; falling back to Piper", file=sys.stderr)
            engine = "piper"
        else:
            print(f"warning: {engine} TTS is not available; rendering without voiceover", file=sys.stderr)
            use_voice = False

    tmp = tempfile.TemporaryDirectory()
    tmp_path = Path(tmp.name)
    if use_voice:
        lines = [story.hook_voice] + [b.voice for b in story.beats] + [story.end_voice]
        try:
            print(f"synthesizing voiceover with {engine}")
            spoken = synthesize_lines(lines, tmp_path / "vo", engine=engine)
            cues = apply_voice_timing(story, spoken)
        except Exception as e:
            if engine != "piper" and voice_available("piper"):
                print(f"warning: {engine} failed ({e}); falling back to Piper", file=sys.stderr)
                try:
                    engine = "piper"
                    spoken = synthesize_lines(lines, tmp_path / "vo", engine=engine)
                    cues = apply_voice_timing(story, spoken)
                except Exception as piper_error:
                    print(f"warning: voiceover failed ({piper_error}); rendering without it", file=sys.stderr)
                    use_voice = False
                    spoken = None
                    cues = []
            else:
                print(f"warning: voiceover failed ({e}); rendering without it", file=sys.stderr)
                use_voice = False
                spoken = None
                cues = []

    duration = story_duration(story)
    if duration < 20 or duration > 35:
        print(f"warning: duration {duration:.1f}s is outside the 20-35s target", file=sys.stderr)

    print(f"snapshot {story.snapshot.snapshot_key}  {story.snapshot.captured_at.isoformat()}")
    print(f"history: {'%.1f days' % story.history_days if story.previous else 'single snapshot'}")
    print(f"hook: {story.hook.replace(chr(10), ' / ')}")
    print(f"beats ({len(story.beats)}): " + ", ".join(b.kind for b in story.beats))
    print(f"voice: {engine if use_voice else 'off'}")
    print(f"duration: {duration:.1f}s")
    print("--- caption ---")
    print(story.caption)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = story.snapshot.captured_at.strftime("%Y-%m-%d")
    caption_path = out / "caption.txt"
    write_caption(caption_path, story)
    print(f"wrote {caption_path}")

    if args.dry_run:
        tmp.cleanup()
        return 0

    n_frames = int(round(duration * args.fps))
    preview_dir = Path(args.preview_frames) if args.preview_frames else None
    preview_times = [0.0, 0.8, 2.4, 6.0, 10.0, 14.0, max(0.2, duration - 0.8)]

    def frames():
        saved = set()
        for i in range(n_frames):
            t = i / args.fps
            img = frame_at(story, t, caption_at(cues, t) if use_voice else "")
            if preview_dir is not None:
                for pt in preview_times:
                    key = round(pt, 1)
                    if key not in saved and abs(t - pt) < (0.5 / args.fps):
                        preview_dir.mkdir(parents=True, exist_ok=True)
                        img.save(preview_dir / f"frame_{key:04.1f}s.png")
                        saved.add(key)
            yield img.convert("RGB")

    wav = None
    if not args.no_audio:
        beat_path = tmp_path / "beat.wav"
        write_beat(beat_path, duration + 0.15)
        if use_voice and spoken:
            starts = []
            t = 0.0
            for item in timeline(story):
                starts.append(item[1])
            clips = [(starts[i], spoken[i].wav) for i in range(len(spoken))]
            wav = tmp_path / "mix.wav"
            mix_voiceover(beat_path, clips, wav, duration + 0.05)
        else:
            wav = beat_path

    mp4 = out / f"wardogs-weekly-{stamp}.mp4"
    print(f"rendering {n_frames} frames -> {mp4}")
    encode(frames(), n_frames, args.fps, wav, mp4)
    tmp.cleanup()
    print(f"wrote {mp4} ({mp4.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
