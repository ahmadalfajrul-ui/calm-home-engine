#!/usr/bin/env python3
"""
Step 03 — Automated QA & Threads Compliance Audit
Mengikuti checklist QA di PROMPT ANIMASI:
  1. Verifikasi metadata video via ffprobe (resolusi, fps, codec, pix_fmt, audio, ukuran)
  2. Ekstrak frame tiap ±3-4 detik dari MP4 final
  3. Gabungkan jadi qa_contact_sheet.png untuk pengecekan visual cepat
"""

import argparse
import json
import math
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw


def run_cmd(cmd: list[str]) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.strip()


def audit_video(video_path: Path, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    probe = json.loads(run_cmd([
        "ffprobe", "-v", "error",
        "-show_format", "-show_streams",
        "-of", "json",
        str(video_path),
    ]))

    vstream = next(s for s in probe["streams"] if s["codec_type"] == "video")
    astream = next((s for s in probe["streams"] if s["codec_type"] == "audio"), None)
    fmt = probe["format"]

    width = int(vstream["width"])
    height = int(vstream["height"])
    pix_fmt = vstream.get("pix_fmt", "")
    vcodec = vstream.get("codec_name", "")
    fps_num, fps_den = map(int, vstream.get("r_frame_rate", "30/1").split("/"))
    fps = round(fps_num / max(1, fps_den), 2)
    duration = float(fmt["duration"])
    size_mb = float(fmt["size"]) / (1024 * 1024)

    checks = {
        "resolution_1080x1920": (width == 1080 and height == 1920),
        "codec_h264": (vcodec == "h264"),
        "pix_fmt_yuv420p": (pix_fmt == "yuv420p"),
        "fps_valid_threads": (23 <= fps <= 60),
        "duration_under_5min": (duration <= 300),
        "size_under_1gb": (size_mb < 1024),
        "audio_aac_48khz": bool(astream and astream.get("codec_name") == "aac" and int(astream.get("sample_rate", 0)) == 48000),
    }

    report = {
        "video_file": str(video_path),
        "width": width,
        "height": height,
        "fps": fps,
        "vcodec": vcodec,
        "pix_fmt": pix_fmt,
        "duration_sec": round(duration, 2),
        "size_mb": round(size_mb, 2),
        "audio_codec": astream.get("codec_name") if astream else None,
        "audio_sample_rate": int(astream.get("sample_rate", 0)) if astream else None,
        "threads_checks": checks,
        "all_passed": all(checks.values()),
    }

    report_path = out_dir / "qa_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    # Extract 6 evenly spaced QA frames
    n_samples = 6
    frames_dir = out_dir / "qa_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    thumbs = []
    tw, th = 360, 640
    for i in range(n_samples):
        ts = min(duration - 0.15, max(0.3, (i + 0.5) * (duration / n_samples)))
        fp = frames_dir / f"qa_{i+1:02d}_{ts:.1f}s.png"
        run_cmd([
            "ffmpeg", "-y", "-ss", f"{ts:.2f}", "-i", str(video_path),
            "-frames:v", "1", "-q:v", "2", str(fp),
        ])
        im = Image.open(fp).convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)
        draw = ImageDraw.Draw(im)
        draw.rectangle([10, 10, 150, 44], fill=(44, 46, 42))
        draw.text((22, 20), f"t = {ts:04.1f}s", fill=(250, 247, 242))
        thumbs.append(im)

    cols, rows = 3, 2
    pad = 18
    sheet = Image.new("RGB", (cols * tw + (cols + 1) * pad, rows * th + (rows + 1) * pad), (235, 229, 217))
    for i, im in enumerate(thumbs):
        r, c = divmod(i, cols)
        sheet.paste(im, (pad + c * (tw + pad), pad + r * (th + pad)))

    sheet_path = out_dir / "qa_contact_sheet.png"
    sheet.save(sheet_path, quality=92)

    print(json.dumps(report, indent=2))
    print(f"[qa] Contact sheet -> {sheet_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Threads technical QA and generate frame contact sheet")
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("output/qa"))
    args = parser.parse_args()
    audit_video(args.video, args.out)


if __name__ == "__main__":
    main()
