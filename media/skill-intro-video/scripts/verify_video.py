#!/usr/bin/env python3
"""
Automated verification gates for skill-intro-video outputs:
  1. All 4 artifacts exist and are non-empty (video.mp4, video.srt, video.vtt, sheet.png).
  2. ffprobe confirms h264, yuv420p, 1920x1080, 30/1 fps, aac, 48000 Hz, 2 ch, and duration range.
  3. ffmpeg -af volumedetect confirms mean_volume in [-24, -10] dB and max_volume <= 0.0 dB.
  4. Captions (video.srt, video.vtt) contain no raw [#marker] or {display|spoken} syntax.

Usage:
  verify_video.py <video-folder> [--min-duration 110] [--max-duration 165]
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

RAW_MARKER_RE = re.compile(r"\[#[a-zA-Z0-9_-]+\]")
RAW_SPOKEN_RE = re.compile(r"\{[^|{}]+\|[^|{}]+\}")


def check_artifacts(out_dir: Path) -> list[str]:
    errors: list[str] = []
    for name in ("video.mp4", "video.srt", "video.vtt", "sheet.png"):
        path = out_dir / name
        if not path.is_file():
            errors.append(f"missing artifact: {path}")
        elif path.stat().st_size <= 0:
            errors.append(f"empty artifact: {path}")
    return errors


def check_ffprobe(video_path: Path, min_dur: float, max_dur: float) -> tuple[list[str], dict]:
    errors: list[str] = []
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,codec_name,pix_fmt,width,height,r_frame_rate,sample_rate,channels",
            "-of",
            "json",
            str(video_path),
        ],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        return [f"ffprobe failed: {res.stderr.strip()}"], {}

    data = json.loads(res.stdout)
    streams = data.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = float(data.get("format", {}).get("duration", 0.0))

    if v_stream is None:
        errors.append("no video stream found")
    else:
        if v_stream.get("codec_name") != "h264":
            errors.append(f"video codec is {v_stream.get('codec_name')!r}, expected 'h264'")
        if v_stream.get("pix_fmt") != "yuv420p":
            errors.append(f"pixel format is {v_stream.get('pix_fmt')!r}, expected 'yuv420p'")
        if (v_stream.get("width"), v_stream.get("height")) != (1920, 1080):
            errors.append(
                f"resolution is {v_stream.get('width')}x{v_stream.get('height')}, expected 1920x1080"
            )
        if v_stream.get("r_frame_rate") != "30/1":
            errors.append(f"frame rate is {v_stream.get('r_frame_rate')!r}, expected '30/1'")

    if a_stream is None:
        errors.append("no audio stream found")
    else:
        if a_stream.get("codec_name") != "aac":
            errors.append(f"audio codec is {a_stream.get('codec_name')!r}, expected 'aac'")
        if str(a_stream.get("sample_rate")) != "48000":
            errors.append(f"sample rate is {a_stream.get('sample_rate')!r}, expected '48000'")
        if a_stream.get("channels") != 2:
            errors.append(f"audio channels is {a_stream.get('channels')!r}, expected 2")

    if duration < min_dur or duration > max_dur:
        errors.append(f"duration {duration:.2f}s outside target range [{min_dur:.0f}s, {max_dur:.0f}s]")

    info = {"duration": duration, "video": v_stream, "audio": a_stream}
    return errors, info


def check_loudness(video_path: Path) -> tuple[list[str], dict]:
    errors: list[str] = []
    res = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-i",
            str(video_path),
            "-af",
            "volumedetect",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        return [f"ffmpeg volumedetect failed: {res.stderr.strip()}"], {}

    mean_m = re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", res.stderr)
    max_m = re.search(r"max_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", res.stderr)
    if not mean_m or not max_m:
        return ["could not parse mean_volume/max_volume from ffmpeg volumedetect"], {}

    mean_db = float(mean_m.group(1))
    max_db = float(max_m.group(1))
    if not (-24.0 <= mean_db <= -10.0):
        errors.append(f"mean_volume {mean_db:.1f} dB outside [-24.0, -10.0] dB")
    if max_db > 0.0:
        errors.append(f"max_volume {max_db:.1f} dB exceeds 0.0 dB")

    return errors, {"mean_volume_db": mean_db, "max_volume_db": max_db}


def check_captions(out_dir: Path) -> list[str]:
    errors: list[str] = []
    for name in ("video.srt", "video.vtt"):
        path = out_dir / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        markers = RAW_MARKER_RE.findall(text)
        if markers:
            errors.append(f"{name} contains raw marker syntax: {markers[:3]}")
        spoken = RAW_SPOKEN_RE.findall(text)
        if spoken:
            errors.append(f"{name} contains raw {{display|spoken}} syntax: {spoken[:3]}")
    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description="Run automated verification gates on a rendered skill intro video.")
    parser.add_argument("folder", type=Path, help="Path to the video folder containing out/")
    parser.add_argument("--min-duration", type=float, default=110.0, help="Minimum duration in seconds (default: 110)")
    parser.add_argument("--max-duration", type=float, default=165.0, help="Maximum duration in seconds (default: 165)")
    args = parser.parse_args()

    out_dir = args.folder.resolve() / "out"
    all_errors: list[str] = []

    art_errors = check_artifacts(out_dir)
    all_errors.extend(art_errors)
    print(f"[{'PASS' if not art_errors else 'FAIL'}] Artifacts (video.mp4, video.srt, video.vtt, sheet.png)")

    video_path = out_dir / "video.mp4"
    if video_path.is_file() and video_path.stat().st_size > 0:
        probe_errors, info = check_ffprobe(video_path, args.min_duration, args.max_duration)
        all_errors.extend(probe_errors)
        dur = info.get("duration", 0.0)
        print(f"[{'PASS' if not probe_errors else 'FAIL'}] ffprobe stream/format/duration ({dur:.2f}s)")

        loud_errors, loud = check_loudness(video_path)
        all_errors.extend(loud_errors)
        if loud:
            print(
                f"[{'PASS' if not loud_errors else 'FAIL'}] Loudness "
                f"(mean={loud['mean_volume_db']:.1f} dB, max={loud['max_volume_db']:.1f} dB)"
            )
        else:
            print("[FAIL] Loudness")

    cap_errors = check_captions(out_dir)
    all_errors.extend(cap_errors)
    print(f"[{'PASS' if not cap_errors else 'FAIL'}] Captions syntax (no raw [#marker] or {{display|spoken}})")

    if all_errors:
        for err in all_errors:
            print(f"FAIL: {err}", file=sys.stderr)
        sys.exit(1)

    print("ALL VERIFICATION GATES PASSED")


if __name__ == "__main__":
    main()
