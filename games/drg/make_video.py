#!/usr/bin/env python3
"""Render a weekly 9:16 Deep Dive briefing from data/drg.db.

Reuses the shared WARDOGS video helpers for Piper TTS, captions, audio mix,
safe margins, and ffmpeg encode. Scene art is original and DRG-specific.
"""
from __future__ import annotations

import argparse
import importlib.util
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]
VIDEO = REPO / "video"
sys.path.insert(0, str(VIDEO))
sys.path.insert(0, str(ROOT))

from audio import mix_voiceover, write_beat  # noqa: E402
from render import FPS  # noqa: E402
from voice import synthesize_lines, voice_available  # noqa: E402


def _load_shared_make_video():
    spec = importlib.util.spec_from_file_location("wardogs_make_video", VIDEO / "make_video.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("could not load shared video/make_video.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_shared_video = _load_shared_make_video()
caption_at = _shared_video.caption_at
encode = _shared_video.encode

from briefing import build_script, build_story, story_duration  # noqa: E402
from scenes import frame_at, timeline  # noqa: E402

GAP = 0.08


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default=str(REPO / "data" / "drg.db"))
    p.add_argument("--out", default=str(REPO / "games" / "drg" / "out"))
    p.add_argument("--fps", type=int, default=FPS)
    p.add_argument("--no-audio", action="store_true")
    p.add_argument("--no-voice", action="store_true")
    p.add_argument("--preview-frames", default="")
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args(argv)


def apply_voice_timing(story, spoken) -> list[tuple[float, float, str]]:
    story.hook_duration = max(1.6, spoken[0].duration + GAP)
    for beat, clip in zip(story.beats, spoken[1:-1]):
        beat.duration = max(beat.duration, clip.duration + GAP)
    story.end_duration = max(1.8, spoken[-1].duration + GAP)

    if story_duration(story) < 15:
        story.beats[-1].duration += 15 - story_duration(story)

    cues: list[tuple[float, float, str]] = []
    t = 0.0
    durations = [story.hook_duration] + [b.duration for b in story.beats] + [story.end_duration]
    for clip, dur in zip(spoken, durations):
        sentences = [s.strip(" .") for s in re.split(r"(?<=\D)\.\s+", clip.text) if s.strip(" .")]
        chunks = sentences if len(sentences) >= 2 else [clip.text.rstrip(".")]
        speak_end = min(dur, max(clip.duration, 0.4))
        slot = speak_end / len(chunks)
        for i, chunk in enumerate(chunks):
            cues.append((t + i * slot, t + (i + 1) * slot, chunk))
        t += dur
    story.script = build_script(story)
    return cues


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
    if use_voice and not voice_available():
        print("warning: Piper is not installed; rendering without voiceover", file=sys.stderr)
        use_voice = False

    tmp = tempfile.TemporaryDirectory()
    tmp_path = Path(tmp.name)
    if use_voice:
        lines = [story.hook_voice] + [b.voice for b in story.beats] + [story.end_voice]
        try:
            print("synthesizing voiceover with the shared Kokoro helper")
            spoken = synthesize_lines(lines, tmp_path / "vo")
            cues = apply_voice_timing(story, spoken)
        except Exception as e:
            print(f"warning: voiceover failed ({e}); rendering without it", file=sys.stderr)
            use_voice = False
            spoken = None
            cues = []

    duration = story_duration(story)
    if duration < 20 or duration > 35:
        print(f"warning: duration {duration:.1f}s is outside the 20-35s target", file=sys.stderr)

    print(f"window {story.start_time} -> {story.end_time}")
    print(f"dives: {story.normal.name} / {story.elite.name}")
    print(f"voice: {'on' if use_voice else 'off'}")
    print(f"duration: {duration:.1f}s")
    print("--- caption ---")
    print(story.caption)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    caption_path = out / "caption.txt"
    caption_path.write_text(story.caption + "\n\n" + story.script, encoding="utf-8")
    print(f"wrote {caption_path}")

    if args.dry_run:
        tmp.cleanup()
        return 0

    n_frames = int(round(duration * args.fps))
    preview_dir = Path(args.preview_frames) if args.preview_frames else None
    preview_times = [0.4, 3.0, 9.0, 15.0, max(0.2, duration - 0.6)]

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
        write_beat(beat_path, duration + 0.15, bpm=112.0)
        if use_voice and spoken:
            starts = [item[1] for item in timeline(story)]
            clips = [(starts[i], spoken[i].wav) for i in range(len(spoken))]
            wav = tmp_path / "mix.wav"
            mix_voiceover(beat_path, clips, wav, duration + 0.05)
        else:
            wav = beat_path

    mp4 = out / f"drg-deepdive-{story.date_label}.mp4"
    print(f"rendering {n_frames} frames -> {mp4}")
    encode(frames(), n_frames, args.fps, wav, mp4)
    tmp.cleanup()
    print(f"wrote {mp4} ({mp4.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
