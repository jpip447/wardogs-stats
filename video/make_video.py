#!/usr/bin/env python3
"""Render a weekly 9:16 WARDOGS stats video from data/wardogs.db.

Outputs an MP4, a caption file, and optional preview frames.
No auto-posting: download the files and post from your phone.

Data from WARDOGS Tracker (https://wardogstracker.gg).
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

from audio import write_beat  # noqa: E402
from render import FPS, H, W, frame_at  # noqa: E402
from stats import build_story, story_duration  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default=str(REPO / "data" / "wardogs.db"))
    p.add_argument("--out", default=str(REPO / "video" / "out"))
    p.add_argument("--fps", type=int, default=FPS)
    p.add_argument("--no-audio", action="store_true")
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
    duration = story_duration(story)
    if duration < 20 or duration > 40:
        print(f"warning: duration {duration:.1f}s is outside the 20-40s target", file=sys.stderr)

    print(f"snapshot {story.snapshot.snapshot_key}  {story.snapshot.captured_at.isoformat()}")
    print(f"history: {'%.1f days' % story.history_days if story.previous else 'single snapshot'}")
    print(f"hook: {story.hook.replace(chr(10), ' / ')}")
    print(f"beats ({len(story.beats)}): " + ", ".join(b.kind for b in story.beats))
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
        return 0

    n_frames = int(round(duration * args.fps))
    preview_dir = Path(args.preview_frames) if args.preview_frames else None
    preview_times = [0.4, 3.2, 9.0, 16.0, 23.0, max(0.5, duration - 1.2)]

    def frames():
        saved = set()
        for i in range(n_frames):
            t = i / args.fps
            img = frame_at(story, t)
            if preview_dir is not None:
                for pt in preview_times:
                    key = round(pt, 1)
                    if key not in saved and abs(t - pt) < (0.5 / args.fps):
                        preview_dir.mkdir(parents=True, exist_ok=True)
                        img.save(preview_dir / f"frame_{key:04.1f}s.png")
                        saved.add(key)
            yield img.convert("RGB")

    wav = None
    tmp = None
    if not args.no_audio:
        tmp = tempfile.TemporaryDirectory()
        wav = Path(tmp.name) / "beat.wav"
        write_beat(wav, duration + 0.2)

    mp4 = out / f"wardogs-weekly-{stamp}.mp4"
    print(f"rendering {n_frames} frames -> {mp4}")
    encode(frames(), n_frames, args.fps, wav, mp4)
    if tmp:
        tmp.cleanup()
    print(f"wrote {mp4} ({mp4.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
