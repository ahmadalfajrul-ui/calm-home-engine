#!/usr/bin/env python3
"""
Gemini Omni 1.2 Flash — Full AI Video Generation Pipeline
Uses the official `google-genai` SDK (>= 3.8.0) Interactions API & Files API.

Features:
  - Uploads up to 6 reference images via Files API and polls until ACTIVE
  - Natural-language reference binding (no deprecated <IMAGE_REF_N> tags)
  - --mode single   : Single 15-second generation (1 API call)
  - --mode extended : Two-part 8s + 8s continuation via previous_interaction_id
  - --edit "..."    : Turn-by-turn refinement on last_interaction.json
  - --dry-run       : Validates SDK, refs, prompts, and payload without spending API credits
  - Automatic ffprobe audit + 6-frame QA Contact Sheet + optional 9:16 Threads letterbox export
"""

import argparse
import json
import mimetypes
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import yaml
from PIL import Image, ImageDraw

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

ROOT = Path(__file__).resolve().parent


def sanitize_error(err: Exception | str) -> str:
    s = str(err)
    key = os.environ.get("GEMINI_API_KEY", "")
    if key and len(key) >= 8:
        s = s.replace(key, "[REDACTED_KEY]")
    s = re.sub(r"AIza[0-9A-Za-z_\-]{25,}", "[REDACTED_KEY]", s)
    s = re.sub(r"AQ\.[0-9A-Za-z_\-]{20,}", "[REDACTED_KEY]", s)
    return s[:600]


def detect_mime(path: Path) -> str:
    ext = path.suffix.lower()
    return {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".mp4": "video/mp4",
    }.get(ext) or (mimetypes.guess_type(str(path))[0] or "application/octet-stream")


def upload_and_wait(client, path: Path) -> dict:
    from google.genai import types

    mime = detect_mime(path)
    print(f"[files] Uploading {path.name} ({mime})...")
    fobj = client.files.upload(
        file=str(path),
        config=types.UploadFileConfig(display_name=path.name, mime_type=mime),
    )
    fname = fobj.name
    for attempt in range(1, 61):
        cur = client.files.get(name=fname)
        st = cur.state.name if hasattr(cur.state, "name") else str(cur.state)
        if st == "ACTIVE":
            uri = re.sub(r"\?.*$", "", cur.uri)
            print(f"[files] ACTIVE: {path.name} -> {uri}")
            return {"type": "image", "uri": uri, "mime_type": cur.mime_type or mime}
        if st == "FAILED":
            raise RuntimeError(f"File processing failed for {path.name}")
        time.sleep(2)
    raise TimeoutError(f"Timed out waiting for {path.name} to become ACTIVE")


def run_cmd(cmd: list[str]) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.strip()


def run_qa(video_path: Path, qa_dir: Path) -> dict:
    qa_dir.mkdir(parents=True, exist_ok=True)
    probe = json.loads(run_cmd([
        "ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(video_path)
    ]))
    vs = next(s for s in probe["streams"] if s["codec_type"] == "video")
    aus = next((s for s in probe["streams"] if s["codec_type"] == "audio"), None)
    fmt = probe["format"]
    dur = float(fmt["duration"])
    num, den = map(int, vs.get("r_frame_rate", "24/1").split("/"))
    report = {
        "video": str(video_path),
        "width": int(vs["width"]),
        "height": int(vs["height"]),
        "fps": round(num / max(1, den), 2),
        "vcodec": vs.get("codec_name"),
        "pix_fmt": vs.get("pix_fmt"),
        "duration_sec": round(dur, 2),
        "size_mb": round(float(fmt["size"]) / (1024 * 1024), 2),
        "audio_codec": aus.get("codec_name") if aus else None,
        "audio_sample_rate": int(aus.get("sample_rate", 0)) if aus else None,
    }
    (qa_dir / "qa_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    # 6-frame QA contact sheet
    fdir = qa_dir / "frames"
    fdir.mkdir(exist_ok=True)
    thumbs = []
    w, h = report["width"], report["height"]
    tw = 480 if w >= h else 320
    th = int(round(tw * h / max(1, w)))
    for i in range(6):
        ts = max(0.2, min(dur - 0.2, (i + 0.5) * (dur / 6)))
        fp = fdir / f"qa_{i+1:02d}_{ts:.1f}s.png"
        run_cmd(["ffmpeg", "-y", "-ss", f"{ts:.2f}", "-i", str(video_path), "-frames:v", "1", "-q:v", "2", str(fp)])
        im = Image.open(fp).convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)
        draw = ImageDraw.Draw(im)
        draw.rectangle([8, 8, 125, 34], fill=(16, 16, 16))
        draw.text((16, 14), f"t = {ts:04.1f}s", fill=(235, 205, 145))
        thumbs.append(im)

    cols, rows, pad = 3, 2, 16
    sheet = Image.new("RGB", (cols * tw + (cols + 1) * pad, rows * th + (rows + 1) * pad), (14, 14, 16))
    for i, im in enumerate(thumbs):
        r, c = divmod(i, cols)
        sheet.paste(im, (pad + c * (tw + pad), pad + r * (th + pad)))
    sheet_path = qa_dir / "qa_contact_sheet.png"
    sheet.save(sheet_path, quality=92)
    print(f"[qa] {json.dumps(report)}")
    print(f"[qa] Contact sheet -> {sheet_path}")
    return report


def export_threads_letterbox(src_mp4: Path, out_mp4: Path) -> None:
    """Wrap a 16:9 widescreen anime film into a 1080x1920 Threads/Reels letterboxed MP4."""
    run_cmd([
        "ffmpeg", "-y", "-i", str(src_mp4),
        "-vf", "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2:black",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-profile:v", "high", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        str(out_mp4),
    ])
    print(f"[threads] Exported 9:16 letterboxed MP4 -> {out_mp4}")


def save_interaction_state(state_path: Path, data: dict) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Gemini Omni 1.2 Flash Full AI Video Pipeline")
    parser.add_argument("--job", type=Path, default=ROOT / "jobs/mutah_fight.yaml")
    parser.add_argument("--mode", choices=["single", "extended"], default="single",
                        help="single=15s in 1 call; extended=8s+8s via previous_interaction_id")
    parser.add_argument("--resolution", choices=["360p", "720p", "1080p", "4k"], default=None)
    parser.add_argument("--aspect-ratio", choices=["16:9", "9:16"], default=None)
    parser.add_argument("--timeout", type=int, default=900, help="HTTP timeout in seconds (default 900)")
    parser.add_argument("--edit", type=str, default=None, help="Turn-by-turn edit prompt using last_interaction.json")
    parser.add_argument("--threads-letterbox", action="store_true", help="Also export 1080x1920 letterboxed MP4 for Threads")
    parser.add_argument("--dry-run", action="store_true", help="Verify SDK, refs, and payload without calling API")
    args = parser.parse_args()

    job = yaml.safe_load(args.job.read_text(encoding="utf-8"))
    proj = job["project"]
    model = proj.get("model", "gemini-omni-1.2-flash")
    aspect = args.aspect_ratio or proj.get("default_aspect_ratio", "16:9")
    res = args.resolution or proj.get("default_resolution", "720p")
    pid = proj["id"]

    ref_specs = job.get("reference_images", [])
    if len(ref_specs) > 6:
        raise ValueError(f"gemini-omni-1.2-flash supports at most 6 reference images (got {len(ref_specs)}).")

    ref_paths = []
    for r in ref_specs:
        p = (ROOT / r["path"]).resolve()
        if not p.exists():
            raise FileNotFoundError(f"Missing reference image: {p}")
        ref_paths.append(p)

    # Verify google-genai SDK is importable
    from google import genai
    from google.genai import types

    state_path = ROOT / "build/last_interaction.json"
    out_dir = ROOT / "output"
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.dry_run:
        summary = {
            "status": "DRY_RUN_OK",
            "google_genai_version": getattr(genai, "__version__", "unknown"),
            "has_gemini_api_key": bool(os.environ.get("GEMINI_API_KEY")),
            "model": model,
            "mode": "edit" if args.edit else args.mode,
            "aspect_ratio": aspect,
            "resolution": res,
            "reference_images": [f"{p.name} ({p.stat().st_size // 1024} KB)" for p in ref_paths],
            "single_duration": f"{job['single_15s']['duration']}s",
            "extended_durations": f"{job['two_part_extended']['part1_duration']}s + {job['two_part_extended']['part2_duration']}s",
            "single_prompt_chars": len(job["single_15s"]["prompt"]),
        }
        print(json.dumps(summary, indent=2))
        return

    if not os.environ.get("GEMINI_API_KEY"):
        print("ERROR: GEMINI_API_KEY belum diset di environment.", file=sys.stderr)
        sys.exit(1)

    client = genai.Client(http_options=types.HttpOptions(timeout=args.timeout * 1000))

    try:
        # Turn-by-turn edit mode
        if args.edit:
            if not state_path.exists():
                raise FileNotFoundError("build/last_interaction.json belum ada; jalankan generate dulu sebelum --edit.")
            prev = json.loads(state_path.read_text(encoding="utf-8"))
            prev_id = prev["interaction_id"]
            print(f"[omni] Turn-by-turn edit on {prev_id} ({res}, {aspect})...")
            inter = client.interactions.create(
                model=model,
                previous_interaction_id=prev_id,
                input=[{"type": "text", "text": args.edit}],
                response_format={"type": "video", "delivery": "uri", "aspect_ratio": aspect, "resolution": res},
            )
            out_mp4 = out_dir / f"{pid}_edited_{res}.mp4"
            if not inter.output_video or not inter.output_video.uri:
                raise RuntimeError("No video returned in edit interaction.")
            out_mp4.write_bytes(client.files.download(file=inter.output_video.uri))
            save_interaction_state(state_path, {"interaction_id": inter.id, "output": str(out_mp4), "mode": "edit"})
            print(f"[omni] Saved edited video -> {out_mp4} (interaction_id={inter.id})")
            run_qa(out_mp4, out_dir / "qa_edited")
            return

        # Upload reference images once via Files API
        uploaded_refs = [upload_and_wait(client, p) for p in ref_paths]

        if args.mode == "single":
            cfg = job["single_15s"]
            dur = f"{int(cfg['duration'])}s"
            print(f"\n[omni] Generating SINGLE {dur} video ({res}, {aspect}) with {len(uploaded_refs)} refs...")
            inter = client.interactions.create(
                model=model,
                input=[*uploaded_refs, {"type": "text", "text": cfg["prompt"].strip()}],
                response_format={
                    "type": "video",
                    "delivery": "uri",
                    "aspect_ratio": aspect,
                    "duration": dur,
                    "resolution": res,
                },
            )
            if not inter.output_video or not inter.output_video.uri:
                raise RuntimeError("No output_video returned by gemini-omni-1.2-flash.")
            out_mp4 = out_dir / f"{pid}_single_{dur}_{res}.mp4"
            out_mp4.write_bytes(client.files.download(file=inter.output_video.uri))
            save_interaction_state(state_path, {"interaction_id": inter.id, "output": str(out_mp4), "mode": "single"})
            print(f"[omni] Saved -> {out_mp4} (interaction_id={inter.id})")
            run_qa(out_mp4, out_dir / "qa_single")
            if args.threads_letterbox and aspect == "16:9":
                export_threads_letterbox(out_mp4, out_dir / f"{pid}_threads_9x16.mp4")

        else:
            # Two-part extended mode: Turn 1 (8s) + Turn 2 (8s continuation via previous_interaction_id)
            cfg = job["two_part_extended"]
            d1 = f"{int(cfg['part1_duration'])}s"
            d2 = f"{int(cfg['part2_duration'])}s"

            print(f"\n[omni] Turn 1/2: Generating Part 1 ({d1}, {res}, {aspect})...")
            inter1 = client.interactions.create(
                model=model,
                input=[*uploaded_refs, {"type": "text", "text": cfg["part1_prompt"].strip()}],
                response_format={
                    "type": "video",
                    "delivery": "uri",
                    "aspect_ratio": aspect,
                    "duration": d1,
                    "resolution": res,
                },
            )
            if not inter1.output_video or not inter1.output_video.uri:
                raise RuntimeError("Turn 1 returned no output_video.")
            p1_mp4 = out_dir / f"{pid}_part1_{d1}_{res}.mp4"
            p1_mp4.write_bytes(client.files.download(file=inter1.output_video.uri))
            print(f"[omni] Part 1 saved -> {p1_mp4} (interaction_id={inter1.id})")

            # Prompt-based extension omitting `task` so reference images remain supported!
            print(f"\n[omni] Turn 2/2: Extending seamlessly ({d2}, {res}) from {inter1.id}...")
            inter2 = client.interactions.create(
                model=model,
                previous_interaction_id=inter1.id,
                input=[*uploaded_refs, {"type": "text", "text": cfg["part2_prompt"].strip()}],
                response_format={
                    "type": "video",
                    "delivery": "uri",
                    "aspect_ratio": aspect,
                    "duration": d2,
                    "resolution": res,
                },
            )
            if not inter2.output_video or not inter2.output_video.uri:
                raise RuntimeError("Turn 2 extension returned no output_video.")
            out_mp4 = out_dir / f"{pid}_extended_{res}.mp4"
            out_mp4.write_bytes(client.files.download(file=inter2.output_video.uri))
            save_interaction_state(state_path, {
                "part1_interaction_id": inter1.id,
                "interaction_id": inter2.id,
                "part1_output": str(p1_mp4),
                "output": str(out_mp4),
                "mode": "extended",
            })
            print(f"[omni] Full extended video saved -> {out_mp4} (interaction_id={inter2.id})")
            run_qa(out_mp4, out_dir / "qa_extended")
            if args.threads_letterbox and aspect == "16:9":
                export_threads_letterbox(out_mp4, out_dir / f"{pid}_threads_9x16.mp4")

    except Exception as e:
        print(f"ERROR: {sanitize_error(e)}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
