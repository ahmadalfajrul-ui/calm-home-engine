#!/usr/bin/env python3
"""
Step 02 — Deterministic Headless Chrome (Playwright) + FFmpeg Renderer
Mendukung 3 mode sesuai workflow Claude Labs / PROMPT ANIMASI:
  --mode stills : Render 1 PNG Still Preview per scene (approval visual sebelum render video!)
  --mode test   : Render cepat 480p @ 15fps untuk cek ritme & sinkronisasi audio
  --mode final  : Render 1080x1920 @ 30fps H.264 yuv420p AAC 48kHz siap upload Threads
"""

import argparse
import json
import math
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

CHROME_PATH = "/usr/bin/google-chrome"


def launch_browser(p):
    args = ["--no-sandbox", "--disable-gpu"]
    if Path(CHROME_PATH).exists():
        return p.chromium.launch(executable_path=CHROME_PATH, args=args)
    return p.chromium.launch(args=args)


def build_stills_grid(still_paths: list[Path], out_grid: Path) -> None:
    if not still_paths:
        return
    cols = 2
    rows = math.ceil(len(still_paths) / cols)
    thumb_w, thumb_h = 540, 960
    pad = 24
    grid_w = cols * thumb_w + (cols + 1) * pad
    grid_h = rows * thumb_h + (rows + 1) * pad
    canvas = Image.new("RGB", (grid_w, grid_h), (235, 229, 217))

    for i, p in enumerate(still_paths):
        img = Image.open(p).convert("RGB").resize((thumb_w, thumb_h), Image.Resampling.LANCZOS)
        r = i // cols
        c = i % cols
        x = pad + c * (thumb_w + pad)
        y = pad + r * (thumb_h + pad)
        canvas.paste(img, (x, y))

    canvas.save(out_grid, quality=92)


def render(
    timeline_path: Path,
    template_path: Path,
    out_dir: Path,
    mode: str,
    show_safe_zone: bool = False,
    output_name: str | None = None,
) -> None:
    timeline = json.loads(timeline_path.read_text(encoding="utf-8"))
    fmt = timeline["project"]["format"]
    base_w = int(fmt.get("width", 1080))
    base_h = int(fmt.get("height", 1920))
    base_fps = int(fmt.get("fps", 30))
    total_dur = float(timeline["total_duration_sec"])
    master_audio = Path(timeline["master_audio"])
    project_id = timeline["project"]["id"]

    out_dir.mkdir(parents=True, exist_ok=True)
    template_url = template_path.resolve().as_uri()

    if mode == "stills":
        stills_dir = out_dir / "stills"
        stills_dir.mkdir(parents=True, exist_ok=True)
        still_paths = []
        with sync_playwright() as p:
            browser = launch_browser(p)
            page = browser.new_page(viewport={"width": base_w, "height": base_h}, device_scale_factor=1)
            page.goto(template_url, wait_until="load")
            page.evaluate("([data, safe]) => window.initTimeline(data, safe)", [timeline, show_safe_zone])

            for s in timeline["scenes"]:
                sample_t = round(s["start_sec"] + s["duration_sec"] * 0.68, 3)
                page.evaluate("(t) => window.renderFrame(t)", sample_t)
                out_png = stills_dir / f"{s['id']}_still.png"
                page.screenshot(path=str(out_png), type="png")
                still_paths.append(out_png)
                print(f"[stills] {s['id']} @ {sample_t:.2f}s -> {out_png}")

            browser.close()

        grid_path = stills_dir / "stills_preview_grid.png"
        build_stills_grid(still_paths, grid_path)
        print(f"[stills] Grid preview -> {grid_path}")
        return

    # Video rendering (test or final)
    if mode == "test":
        width, height, fps = 480, 854, 15
        crf = "24"
        preset = "veryfast"
        out_mp4 = out_dir / (output_name or f"{project_id}_test_480p.mp4")
    else:
        width, height, fps = base_w, base_h, base_fps
        crf = "18"
        preset = "medium"
        out_mp4 = out_dir / (output_name or f"{project_id}_threads_1080p.mp4")

    scale = width / base_w
    total_frames = int(math.ceil(total_dur * fps))
    print(f"[render:{mode}] {width}x{height} @ {fps}fps | {total_frames} frames ({total_dur:.2f}s) -> {out_mp4}")

    ffmpeg_cmd = [
        "ffmpeg", "-y",
        "-f", "image2pipe",
        "-vcodec", "mjpeg",
        "-framerate", str(fps),
        "-i", "-",
        "-i", str(master_audio),
        "-vf", "scale=in_range=full:out_range=tv,format=yuv420p",
        "-c:v", "libx264",
        "-preset", preset,
        "-crf", crf,
        "-profile:v", "high",
        "-level", "4.1",
        "-pix_fmt", "yuv420p",
        "-color_range", "tv",
        "-movflags", "+faststart",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "48000",
        "-shortest",
        str(out_mp4),
    ]

    t0 = time.time()
    proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    with sync_playwright() as p:
        browser = launch_browser(p)
        page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
        page.goto(template_url, wait_until="load")
        if abs(scale - 1.0) > 1e-4:
            page.evaluate(
                f"() => {{ document.body.style.transform = 'scale({scale:.6f})'; document.body.style.transformOrigin = 'top left'; }}"
            )
        page.evaluate("([data, safe]) => window.initTimeline(data, safe)", [timeline, show_safe_zone])

        for fidx in range(total_frames):
            t_sec = fidx / fps
            page.evaluate("(t) => window.renderFrame(t)", t_sec)
            jpg_bytes = page.screenshot(type="jpeg", quality=95)
            proc.stdin.write(jpg_bytes)
            if (fidx + 1) % max(1, fps * 2) == 0 or fidx + 1 == total_frames:
                elapsed = time.time() - t0
                pct = (fidx + 1) / total_frames * 100
                print(f"  frame {fidx + 1}/{total_frames} ({pct:5.1f}%) - {elapsed:.1f}s")

        browser.close()

    proc.stdin.close()
    stderr_out = proc.stderr.read().decode("utf-8", errors="ignore") if proc.stderr else ""
    ret = proc.wait()
    if ret != 0:
        print(stderr_out[-2000:], file=sys.stderr)
        raise RuntimeError(f"FFmpeg exited with code {ret}")

    size_mb = out_mp4.stat().st_size / (1024 * 1024)
    print(f"[render:{mode}] Done in {time.time() - t0:.1f}s -> {out_mp4} ({size_mb:.2f} MB)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Render stills, 480p test, or 1080p final video")
    parser.add_argument("--timeline", type=Path, default=Path("build/timeline.json"))
    parser.add_argument("--template", type=Path, default=Path("scene_renderer.html"))
    parser.add_argument("--out", type=Path, default=Path("output"))
    parser.add_argument("--mode", choices=["stills", "test", "final"], required=True)
    parser.add_argument("--output-name", default=None, help="Optional custom output MP4 filename")
    parser.add_argument("--safe-zone", action="store_true", help="Overlay safe-zone guide")
    args = parser.parse_args()
    render(args.timeline, args.template, args.out, args.mode, args.safe_zone, args.output_name)


if __name__ == "__main__":
    main()
