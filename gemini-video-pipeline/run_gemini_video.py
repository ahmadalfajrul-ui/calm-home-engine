#!/usr/bin/env python3
"""
Gemini Omni 1.2 Flash — Full AI Video Generation Pipeline
Uses the official `google-genai` SDK (>= 3.8.0) Interactions API & Files API.

Improvements:
  - Normalizes File API URIs (https://generativelanguage.googleapis.com/files/{id})
  - Tries `background=True` async polling first (live status every 10s, no silent TCP hangs!)
    with automatic fallback to foreground call + elapsed heartbeat + explicit timeout
  - Handles both `output_video.uri` (Files download) and `output_video.data` (base64)
  - Supports --mode single (default 15s, overrideable via --duration), --mode extended (8s+8s),
    --edit turn-by-turn refinement, --dry-run, automatic QA Contact Sheet, and 9:16 Threads letterbox
"""

import argparse
import base64
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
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
    return s[:800]


def normalize_file_uri(uri: str) -> str:
    match = re.search(r"files/([a-zA-Z0-9]+)", uri or "")
    if match:
        return f"https://generativelanguage.googleapis.com/files/{match.group(1)}"
    return re.sub(r"\?.*$", "", uri or "")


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
    for _ in range(60):
        cur = client.files.get(name=fname)
        st = cur.state.name if hasattr(cur.state, "name") else str(cur.state)
        if st == "ACTIVE":
            uri = normalize_file_uri(cur.uri)
            print(f"[files] ACTIVE: {path.name} -> {uri}")
            return {"type": "image", "uri": uri, "mime_type": cur.mime_type or mime}
        if st == "FAILED":
            raise RuntimeError(f"File processing failed for {path.name}")
        time.sleep(2)
    raise TimeoutError(f"Timed out waiting for {path.name} to become ACTIVE")


def run_interaction(client, create_kwargs: dict, timeout_s: int, use_background: bool = True):
    """Run an Omni interaction with async polling (preferred) or timed sync fallback + heartbeat."""
    t0 = time.time()

    if use_background:
        try:
            print("[omni] Submitting interaction with background=True...")
            bg_kwargs = {**create_kwargs, "background": True, "timeout": 60.0}
            inter = client.interactions.create(**bg_kwargs)
            print(f"[omni] Created interaction id={inter.id} status={getattr(inter, 'status', '?')}")
            while True:
                st = getattr(inter, "status", "")
                elapsed = int(time.time() - t0)
                if st == "completed":
                    print(f"[omni] Completed in {elapsed}s (id={inter.id})")
                    return inter
                if st in ("failed", "cancelled", "incomplete"):
                    raise RuntimeError(f"Interaction ended with status={st}: {getattr(inter, 'error', None)}")
                if elapsed > timeout_s:
                    raise TimeoutError(f"Background interaction {inter.id} exceeded {timeout_s}s (status={st})")
                print(f"[omni] Polling id={inter.id} status={st} elapsed={elapsed}s...")
                time.sleep(10)
                inter = client.interactions.get(inter.id)
        except Exception as e:
            msg = sanitize_error(e)
            # Fall back to synchronous call only if model explicitly rejects background=True
            if any(tok in msg.lower() for tok in ("background", "not supported", "invalid_argument", "400")):
                print(f"[omni] background=True not accepted ({msg}); falling back to foreground call...")
            else:
                raise

    stop_evt = threading.Event()

    def heartbeat():
        while not stop_evt.wait(20):
            print(f"[omni] Still waiting for foreground response... elapsed={int(time.time() - t0)}s")

    hb = threading.Thread(target=heartbeat, daemon=True)
    hb.start()
    try:
        fg_kwargs = {**create_kwargs, "timeout": float(timeout_s)}
        inter = client.interactions.create(**fg_kwargs)
        print(f"[omni] Foreground completed in {int(time.time() - t0)}s (id={getattr(inter, 'id', None)})")
        return inter
    finally:
        stop_evt.set()


def save_output_video(client, interaction, out_mp4: Path) -> None:
    ov = getattr(interaction, "output_video", None)
    if not ov:
        raise RuntimeError(
            f"No output_video in response (status={getattr(interaction, 'status', None)}, "
            f"output_text={getattr(interaction, 'output_text', None)!r})"
        )
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    if getattr(ov, "uri", None):
        print(f"[omni] Downloading output video from URI -> {out_mp4}")
        out_mp4.write_bytes(client.files.download(file=ov.uri))
    elif getattr(ov, "data", None):
        print(f"[omni] Decoding inline base64 output video -> {out_mp4}")
        raw = ov.data if isinstance(ov.data, bytes) else base64.b64decode(ov.data)
        out_mp4.write_bytes(raw)
    else:
        raise RuntimeError("output_video has neither uri nor data.")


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
    parser.add_argument("--mode", choices=["single", "extended"], default="single")
    parser.add_argument("--duration", type=int, default=None, help="Optional duration override in seconds (3-15)")
    parser.add_argument("--resolution", choices=["360p", "720p", "1080p", "4k"], default=None)
    parser.add_argument("--aspect-ratio", choices=["16:9", "9:16"], default=None)
    parser.add_argument("--timeout", type=int, default=480, help="Per-call timeout in seconds (default 480)")
    parser.add_argument("--no-background", action="store_true", help="Disable background=True async polling")
    parser.add_argument("--edit", type=str, default=None)
    parser.add_argument("--threads-letterbox", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    job = yaml.safe_load(args.job.read_text(encoding="utf-8"))
    proj = job["project"]
    model = proj.get("model", "gemini-omni-1.2-flash")
    aspect = args.aspect_ratio or proj.get("default_aspect_ratio", "16:9")
    res = args.resolution or proj.get("default_resolution", "720p")
    pid = proj["id"]

    ref_specs = job.get("reference_images", [])
    ref_paths = []
    for r in ref_specs:
        p = (ROOT / r["path"]).resolve()
        if not p.exists():
            raise FileNotFoundError(f"Missing reference image: {p}")
        ref_paths.append(p)

    from google import genai
    from google.genai import types

    state_path = ROOT / "build/last_interaction.json"
    out_dir = ROOT / "output"
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.dry_run:
        print(json.dumps({
            "status": "DRY_RUN_OK",
            "google_genai_version": getattr(genai, "__version__", "unknown"),
            "model": model,
            "mode": args.mode,
            "resolution": res,
            "aspect_ratio": aspect,
            "refs": [p.name for p in ref_paths],
        }, indent=2))
        return

    if not os.environ.get("GEMINI_API_KEY"):
        print("ERROR: GEMINI_API_KEY belum diset.", file=sys.stderr)
        sys.exit(1)

    # Cap client retries so a slow call never silently multiplies into a 30+ min hang
    client = genai.Client(
        http_options=types.HttpOptions(
            timeout=args.timeout * 1000,
            retry_options=types.HttpRetryOptions(attempts=1),
        )
    )
    use_bg = not args.no_background

    try:
        if args.edit:
            prev = json.loads(state_path.read_text(encoding="utf-8"))
            prev_id = prev["interaction_id"]
            print(f"[omni] Turn-by-turn edit on {prev_id} ({res}, {aspect})...")
            inter = run_interaction(client, {
                "model": model,
                "previous_interaction_id": prev_id,
                "input": [{"type": "text", "text": args.edit}],
                "response_format": {"type": "video", "delivery": "uri", "aspect_ratio": aspect, "resolution": res},
            }, args.timeout, use_bg)
            out_mp4 = out_dir / f"{pid}_edited_{res}.mp4"
            save_output_video(client, inter, out_mp4)
            save_interaction_state(state_path, {"interaction_id": inter.id, "output": str(out_mp4), "mode": "edit"})
            run_qa(out_mp4, out_dir / "qa_edited")
            return

        uploaded_refs = [upload_and_wait(client, p) for p in ref_paths]

        if args.mode == "single":
            cfg = job["single_15s"]
            dur_val = args.duration or int(cfg["duration"])
            dur = f"{dur_val}s"
            print(f"\n[omni] Generating SINGLE {dur} video ({res}, {aspect}) with {len(uploaded_refs)} refs...")
            inter = run_interaction(client, {
                "model": model,
                "input": [*uploaded_refs, {"type": "text", "text": cfg["prompt"].strip()}],
                "response_format": {
                    "type": "video",
                    "delivery": "uri",
                    "aspect_ratio": aspect,
                    "duration": dur,
                    "resolution": res,
                },
            }, args.timeout, use_bg)
            out_mp4 = out_dir / f"{pid}_single_{dur}_{res}.mp4"
            save_output_video(client, inter, out_mp4)
            save_interaction_state(state_path, {"interaction_id": inter.id, "output": str(out_mp4), "mode": "single"})
            run_qa(out_mp4, out_dir / "qa_single")
            if args.threads_letterbox and aspect == "16:9":
                export_threads_letterbox(out_mp4, out_dir / f"{pid}_threads_9x16.mp4")

        else:
            cfg = job["two_part_extended"]
            d1 = f"{int(cfg['part1_duration'])}s"
            d2 = f"{int(cfg['part2_duration'])}s"

            print(f"\n[omni] Turn 1/2: Generating Part 1 ({d1}, {res}, {aspect})...")
            inter1 = run_interaction(client, {
                "model": model,
                "input": [*uploaded_refs, {"type": "text", "text": cfg["part1_prompt"].strip()}],
                "response_format": {
                    "type": "video",
                    "delivery": "uri",
                    "aspect_ratio": aspect,
                    "duration": d1,
                    "resolution": res,
                },
            }, args.timeout, use_bg)
            p1_mp4 = out_dir / f"{pid}_part1_{d1}_{res}.mp4"
            save_output_video(client, inter1, p1_mp4)
            print(f"[omni] Part 1 saved -> {p1_mp4} (id={inter1.id})")

            print(f"\n[omni] Turn 2/2: Extending seamlessly ({d2}, {res}) from {inter1.id}...")
            inter2 = run_interaction(client, {
                "model": model,
                "previous_interaction_id": inter1.id,
                "input": [*uploaded_refs, {"type": "text", "text": cfg["part2_prompt"].strip()}],
                "response_format": {
                    "type": "video",
                    "delivery": "uri",
                    "aspect_ratio": aspect,
                    "duration": d2,
                    "resolution": res,
                },
            }, args.timeout, use_bg)
            out_mp4 = out_dir / f"{pid}_extended_{res}.mp4"
            save_output_video(client, inter2, out_mp4)
            save_interaction_state(state_path, {
                "part1_interaction_id": inter1.id,
                "interaction_id": inter2.id,
                "part1_output": str(p1_mp4),
                "output": str(out_mp4),
                "mode": "extended",
            })
            run_qa(out_mp4, out_dir / "qa_extended")
            if args.threads_letterbox and aspect == "16:9":
                export_threads_letterbox(out_mp4, out_dir / f"{pid}_threads_9x16.mp4")

    except Exception as e:
        print(f"ERROR: {sanitize_error(e)}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
