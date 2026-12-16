#!/usr/bin/env python3
"""
Silky-smooth 60fps 1080x1920 vertical video renderer using Pillow sub-pixel
Lanczos cropping piped directly into FFmpeg (avoids FFmpeg zoompan jitter).
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Sequence

from PIL import Image

WIDTH = 1080
HEIGHT = 1920
FPS = 60


def ease_in_out(t: float) -> float:
    """Smooth cubic ease-in-out curve for t in [0, 1]."""
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def load_base_image(path: Path, target_w: int = WIDTH, target_h: int = HEIGHT) -> Image.Image:
    """Load an image and cover-crop it cleanly to a high-res 9:16 canvas."""
    img = Image.open(path).convert("RGB")
    src_w, src_h = img.size
    target_ratio = target_w / target_h
    src_ratio = src_w / src_h

    # Cover-crop to exact 9:16 aspect ratio
    if src_ratio > target_ratio:
        new_w = int(round(src_h * target_ratio))
        left = (src_w - new_w) // 2
        img = img.crop((left, 0, left + new_w, src_h))
    elif src_ratio < target_ratio:
        new_h = int(round(src_w / target_ratio))
        top = (src_h - new_h) // 2
        img = img.crop((0, top, src_w, top + new_h))

    # Oversample slightly (1.25x) so zooming up to 1.15x stays razor sharp
    oversample_w = int(round(target_w * 1.25))
    oversample_h = int(round(target_h * 1.25))
    if img.size != (oversample_w, oversample_h):
        img = img.resize((oversample_w, oversample_h), Image.Resampling.LANCZOS)
    return img


def render_motion_frame(img: Image.Image, progress: float, motion: str) -> Image.Image:
    """Render a single 1080x1920 frame with sub-pixel smooth zoom and pan."""
    e = ease_in_out(progress)
    w, h = img.size

    if motion == "zoom_in":
        zoom = 1.00 + 0.08 * e
        pan_x, pan_y = 0.0, 0.0
    elif motion == "macro_pan":
        zoom = 1.02 + 0.10 * e
        pan_x = -0.02 + 0.04 * e
        pan_y = -0.015 + 0.03 * e
    elif motion == "glide_right":
        zoom = 1.08 - 0.04 * e
        pan_x = -0.03 + 0.06 * e
        pan_y = 0.0
    elif motion == "pull_back":
        zoom = 1.10 - 0.10 * e
        pan_x, pan_y = 0.0, 0.0
    else:
        zoom = 1.00 + 0.07 * e
        pan_x, pan_y = 0.0, 0.0

    crop_w = w / zoom
    crop_h = h / zoom
    max_dx = (w - crop_w) / 2.0
    max_dy = (h - crop_h) / 2.0

    cx = (w / 2.0) + max_dx * max(-1.0, min(1.0, pan_x * 10.0))
    cy = (h / 2.0) + max_dy * max(-1.0, min(1.0, pan_y * 10.0))

    left = max(0.0, min(w - crop_w, cx - crop_w / 2.0))
    top = max(0.0, min(h - crop_h, cy - crop_h / 2.0))
    box = (left, top, left + crop_w, top + crop_h)

    return img.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS, box=box)


def render_60fps_video(
    scene_paths: Sequence[Path],
    motions: Sequence[str],
    audio_path: Path,
    duration_sec: float,
    output_mp4: Path,
    crossfade_sec: float = 0.45,
    preset: str = "medium",
) -> Path:
    """Render all frames at 60fps and mux with mastered single-track voice-over."""
    if not scene_paths:
        raise ValueError("At least one scene image is required.")

    num_scenes = len(scene_paths)
    images = [load_base_image(Path(p)) for p in scene_paths]
    scene_motions = [
        motions[i] if i < len(motions) else "zoom_in" for i in range(num_scenes)
    ]

    total_frames = max(1, int(round(duration_sec * FPS)))
    xfade_frames = int(round(crossfade_sec * FPS)) if num_scenes > 1 else 0
    base_segment = total_frames / num_scenes

    # Build overlapping intervals for smooth dissolves
    intervals: list[tuple[int, int]] = []
    for i in range(num_scenes):
        start = int(round(i * base_segment)) - (xfade_frames // 2 if i > 0 else 0)
        end = int(round((i + 1) * base_segment)) + (
            xfade_frames // 2 if i < num_scenes - 1 else 0
        )
        start = max(0, start)
        end = min(total_frames, end)
        intervals.append((start, end))

    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{WIDTH}x{HEIGHT}",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-i",
        str(audio_path),
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(FPS),
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-shortest",
        "-movflags",
        "+faststart",
        str(output_mp4),
    ]

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    try:
        for f in range(total_frames):
            # Find active scenes at frame f (either 1 scene or 2 overlapping scenes)
            active: list[tuple[int, int, int]] = []
            for idx, (s, e) in enumerate(intervals):
                if s <= f < e:
                    active.append((idx, s, e))

            if not active:
                idx, s, e = num_scenes - 1, intervals[-1][0], intervals[-1][1]
                progress = (f - s) / max(1, e - s - 1)
                frame = render_motion_frame(images[idx], progress, scene_motions[idx])
            elif len(active) == 1:
                idx, s, e = active[0]
                progress = (f - s) / max(1, e - s - 1)
                frame = render_motion_frame(images[idx], progress, scene_motions[idx])
            else:
                # Crossfade between first and second active scene
                idx_a, s_a, e_a = active[0]
                idx_b, s_b, e_b = active[1]
                prog_a = (f - s_a) / max(1, e_a - s_a - 1)
                prog_b = (f - s_b) / max(1, e_b - s_b - 1)
                frame_a = render_motion_frame(images[idx_a], prog_a, scene_motions[idx_a])
                frame_b = render_motion_frame(images[idx_b], prog_b, scene_motions[idx_b])
                alpha = ease_in_out((f - s_b) / max(1, e_a - s_b))
                frame = Image.blend(frame_a, frame_b, alpha)

            proc.stdin.write(frame.tobytes())
    finally:
        proc.stdin.close()

    stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    ret = proc.wait()
    if ret != 0:
        raise RuntimeError(f"FFmpeg exited with code {ret}:\n{stderr}")

    return output_mp4
