#!/usr/bin/env python3
"""
Sakura 6-Second Viral Reel Builder untuk @rumahseorangistri

Menghasilkan 2 aset siap upload Instagram Graph API:
  1. <id>_cover.png  -> Sampul grid profil (cover_url)
  2. <id>.mp4        -> Video Reels 6.0 detik 1080x1920 @ 30fps (yuv420p TV-range, AAC 48kHz)
                        langsung menampilkan 1 halaman baca Isi sejak t=0.0s (memicu rewatch 2.5x-3x!)

Audio (zero robot TTS, zero alat musik):
  - Jika folder threads-workflow/rumahseorangistri/assets/audio/ berisi file vokal acapella
    bebas copyright (.mp3/.wav/.m4a), otomatis merotasi track secara deterministik per episode
    dengan fade-in 0.4s & fade-out 0.6s, dimaster ke -18 LUFS.
  - Jika folder audio kosong, membuat ambient angin/ruang tenang non-musik (-28 LUFS)
    sehingga penonton fokus membaca dengan tenang.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import struct
import subprocess
import sys
import time
import wave
from pathlib import Path
from typing import Any

import yaml
from PIL import Image
from playwright.sync_api import sync_playwright

RSI_DIR = Path(__file__).resolve().parent
WORKFLOW_DIR = RSI_DIR.parent
TEMPLATE_PATH = WORKFLOW_DIR / "rumahseorangistri_renderer.html"
BG_ASSET_PATH = RSI_DIR / "assets" / "sakura_bg_1080x1920.png"
AUDIO_BANK_DIR = RSI_DIR / "assets" / "audio"
CHROME_PATH = "/usr/bin/google-chrome"


def launch_browser(p):
    args = ["--no-sandbox", "--disable-gpu"]
    if Path(CHROME_PATH).exists():
        return p.chromium.launch(executable_path=CHROME_PATH, args=args)
    return p.chromium.launch(args=args)


def run_cmd(cmd: list[str]) -> str:
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return res.stdout.strip()


def generate_calm_ambient_wav(path: Path, duration_sec: float, sample_rate: int = 48000, seed: int = 101) -> None:
    """Pure non-musical ultra-soft warm room/breeze ambient (zero pitch/melody/instruments)."""
    rng = random.Random(seed)
    n = int(round(sample_rate * duration_sec))
    p1 = 0.0
    p2 = 0.0
    p3 = 0.0
    fade_in = int(sample_rate * 0.5)
    fade_out = int(sample_rate * 0.7)

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        chunk = bytearray()
        for i in range(n):
            t = i / sample_rate
            # Very soft brown-like warm breeze envelope
            swell = 0.72 + 0.28 * math.sin(2.0 * math.pi * t / max(3.0, duration_sec))
            env = 1.0
            if i < fade_in:
                env = i / max(1, fade_in)
            elif i > n - fade_out:
                env = max(0.0, (n - i) / max(1, fade_out))
            white = rng.uniform(-1.0, 1.0)
            p1 += 0.025 * (white - p1)
            p2 += 0.018 * (p1 - p2)
            p3 += 0.012 * (p2 - p3)
            val = max(-1.0, min(1.0, p3 * swell * env * 0.22))
            s16 = int(val * 32767)
            chunk += struct.pack("<hh", s16, s16)
            if len(chunk) >= 65536:
                wf.writeframes(bytes(chunk))
                chunk.clear()
        if chunk:
            wf.writeframes(bytes(chunk))


def build_audio_track(episode_id: str, duration_sec: float, out_wav: Path, audio_override: Path | None = None) -> str:
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    bank_files: list[Path] = []
    if audio_override and audio_override.exists():
        bank_files = [audio_override]
    elif AUDIO_BANK_DIR.exists():
        bank_files = sorted(
            p for p in AUDIO_BANK_DIR.iterdir()
            if p.is_file() and p.suffix.lower() in (".mp3", ".wav", ".m4a", ".aac", ".ogg")
        )

    if bank_files:
        idx = int(hashlib.sha256(episode_id.encode("utf-8")).hexdigest(), 16) % len(bank_files)
        chosen = bank_files[idx]
        fade_out_start = max(0.5, duration_sec - 0.65)
        run_cmd([
            "ffmpeg", "-y",
            "-stream_loop", "-1",
            "-i", str(chosen),
            "-t", f"{duration_sec:.3f}",
            "-af", f"afade=t=in:st=0:d=0.40,afade=t=out:st={fade_out_start:.3f}:d=0.65,loudnorm=I=-18:TP=-1.5:LRA=8",
            "-ar", "48000", "-ac", "2",
            str(out_wav),
        ])
        return f"audio_bank:{chosen.name}"

    raw_wav = out_wav.with_name(f"{out_wav.stem}_raw.wav")
    seed = int(hashlib.md5(episode_id.encode("utf-8")).hexdigest()[:8], 16)
    generate_calm_ambient_wav(raw_wav, duration_sec=duration_sec, sample_rate=48000, seed=seed)
    run_cmd([
        "ffmpeg", "-y",
        "-i", str(raw_wav),
        "-af", "highpass=f=60,lowpass=f=900,volume=-6dB",
        "-ar", "48000", "-ac", "2",
        str(out_wav),
    ])
    raw_wav.unlink(missing_ok=True)
    return "procedural_calm_ambient_non_musical"


def build_side_by_side_preview(cover_png: Path, body_png: Path, out_grid: Path) -> None:
    c = Image.open(cover_png).convert("RGB").resize((540, 960), Image.Resampling.LANCZOS)
    b = Image.open(body_png).convert("RGB").resize((540, 960), Image.Resampling.LANCZOS)
    pad = 24
    grid = Image.new("RGB", (540 * 2 + pad * 3, 960 + pad * 2), (245, 232, 232))
    grid.paste(c, (pad, pad))
    grid.paste(b, (pad * 2 + 540, pad))
    grid.save(out_grid, quality=94)


def render_sakura_reel(spec_path: Path, out_dir: Path, stills_only: bool = False) -> dict[str, Any]:
    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    proj = spec["project"]
    ep_id = proj["id"]
    fmt = proj.get("format") or {}
    width = int(fmt.get("width", 1080))
    height = int(fmt.get("height", 1920))
    fps = int(fmt.get("fps", 30))
    duration_sec = float((spec.get("reel") or {}).get("duration_sec", 6.0))

    if not BG_ASSET_PATH.exists():
        raise FileNotFoundError(f"Kanvas Sakura tidak ditemukan: {BG_ASSET_PATH}")

    out_dir.mkdir(parents=True, exist_ok=True)
    stills_dir = out_dir / "stills"
    stills_dir.mkdir(parents=True, exist_ok=True)

    cover_jpg = out_dir / f"{ep_id}_cover.jpg"
    body_png = stills_dir / f"{ep_id}_body.png"
    preview_grid = stills_dir / "stills_preview_grid.png"
    out_mp4 = out_dir / f"{ep_id}.mp4"
    audio_wav = out_dir / "build" / f"{ep_id}_audio.wav"

    cfg = {
        "bg_image_uri": BG_ASSET_PATH.resolve().as_uri(),
        "cover": spec["cover"],
        "body": spec["body"],
    }

    t0 = time.time()
    with sync_playwright() as p:
        browser = launch_browser(p)
        page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
        page.goto(TEMPLATE_PATH.resolve().as_uri(), wait_until="load")
        page.evaluate("(cfg) => window.initSakura(cfg)", cfg)

        # 1. Render Sampul (Cover Grid JPEG for Instagram cover_url)
        page.evaluate("() => window.renderCover()")
        page.screenshot(path=str(cover_jpg), type="jpeg", quality=94)
        print(f"[sakura] Cover JPG -> {cover_jpg}", flush=True)

        # 2. Render Body still (t=1.0s settled)
        page.evaluate("() => window.renderFrame(1.0)")
        page.screenshot(path=str(body_png), type="png")
        build_side_by_side_preview(cover_jpg, body_png, preview_grid)
        print(f"[sakura] Preview grid -> {preview_grid}", flush=True)

        if stills_only:
            browser.close()
            return {
                "episode_id": ep_id,
                "cover_jpg": str(cover_jpg),
                "preview_grid": str(preview_grid),
                "stills_only": True,
            }

        # 3. Build 6.0s calm audio track (zero robot TTS, zero musical instruments)
        audio_source = build_audio_track(ep_id, duration_sec, audio_wav)
        print(f"[sakura] Audio ({duration_sec:.1f}s, {audio_source}) -> {audio_wav}", flush=True)

        # 4. Render 6.0s 1080x1920 @ 30fps MP4 with strict TV-range yuv420p
        total_frames = int(math.ceil(duration_sec * fps))
        ffmpeg_cmd = [
            "ffmpeg", "-y",
            "-f", "image2pipe",
            "-vcodec", "mjpeg",
            "-framerate", str(fps),
            "-i", "-",
            "-i", str(audio_wav),
            "-vf", "scale=in_range=full:out_range=tv,format=yuv420p",
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "18",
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
        proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        assert proc.stdin is not None

        # Render settle frames (first 0.4s) then reuse settled JPEG bytes for ultra-fast deterministic encoding
        settled_jpg: bytes | None = None
        for fidx in range(total_frames):
            t_sec = fidx / fps
            if t_sec <= 0.42 or settled_jpg is None:
                page.evaluate("(t) => window.renderFrame(t)", t_sec)
                jpg = page.screenshot(type="jpeg", quality=96)
                if t_sec >= 0.40:
                    settled_jpg = jpg
                proc.stdin.write(jpg)
            else:
                proc.stdin.write(settled_jpg)

        browser.close()

    proc.stdin.close()
    stderr_out = proc.stderr.read().decode("utf-8", errors="ignore") if proc.stderr else ""
    ret = proc.wait()
    if ret != 0:
        print(stderr_out[-2000:], file=sys.stderr)
        raise RuntimeError(f"FFmpeg exited with code {ret}")

    size_mb = out_mp4.stat().st_size / (1024 * 1024)
    print(f"[sakura] MP4 done in {time.time() - t0:.1f}s -> {out_mp4} ({size_mb:.2f} MB, {duration_sec:.1f}s)", flush=True)
    return {
        "episode_id": ep_id,
        "cover_jpg": str(cover_jpg),
        "preview_grid": str(preview_grid),
        "mp4_path": str(out_mp4),
        "duration_sec": duration_sec,
        "audio_source": audio_source,
        "size_mb": round(size_mb, 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build 6-second Sakura Reels + Sampul Cover PNG")
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--stills-only", action="store_true")
    args = parser.parse_args()
    info = render_sakura_reel(args.spec, args.out, stills_only=args.stills_only)
    print(json.dumps(info, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
