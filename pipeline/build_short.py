#!/usr/bin/env python3
"""
End-to-end Global Minimalist Home Short + Pinterest Pin + SEO Pack builder.
Enforces strict halal rules (zero music, single-track calm English voice-over,
FTC affiliate disclosure).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
from pathlib import Path
from typing import Any

import edge_tts
import yaml

from render_pin import render_editorial_band_pin, render_split_grid_pin
from render_video import render_60fps_video

REPO_ROOT = Path(__file__).resolve().parent.parent


def ffprobe_json(media_path: Path) -> dict[str, Any]:
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(media_path),
    ]
    out = subprocess.check_output(cmd, text=True)
    return json.loads(out)


async def _synthesize_tts(text: str, voice: str, rate: str, out_mp3: Path) -> None:
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    await communicate.save(str(out_mp3))


def master_voiceover(
    script_text: str,
    voice: str,
    rate: str,
    out_dir: Path,
    tail_pad_sec: float = 0.45,
) -> tuple[Path, float]:
    """Generate single-track continuous English VO (zero music) and master to 48kHz -16 LUFS."""
    raw_mp3 = out_dir / "vo_raw.mp3"
    master_wav = out_dir / "vo_master_48k.wav"

    asyncio.run(_synthesize_tts(script_text, voice, rate, raw_mp3))

    raw_info = ffprobe_json(raw_mp3)
    raw_dur = float(raw_info["format"]["duration"])
    target_dur = round(raw_dur + tail_pad_sec, 2)

    # Single-track audio mastering: 48kHz stereo, gentle fade-in, -16 LUFS, clean trailing pad
    af = (
        f"afade=t=in:st=0:d=0.15,"
        f"loudnorm=I=-16:TP=-1.5:LRA=11,"
        f"apad=whole_dur={target_dur}"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(raw_mp3),
        "-ar",
        "48000",
        "-ac",
        "2",
        "-af",
        af,
        "-t",
        str(target_dur),
        str(master_wav),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    return master_wav, target_dur


def enforce_halal_guardrails(spec: dict[str, Any]) -> None:
    if spec.get("background_music") or spec.get("music_path"):
        raise ValueError("Halal guardrail violation: background music is strictly prohibited.")
    script_lower = spec.get("voice_over_script", "").lower()
    banned_terms = ["gambling", "casino", "alcohol", "wine glass", "beer", "payday loan", "interest loan"]
    for term in banned_terms:
        if term in script_lower:
            raise ValueError(f"Halal guardrail violation: prohibited term '{term}' found in script.")


def write_seo_pack(brand: dict[str, Any], spec: dict[str, Any], duration_sec: float, out_path: Path) -> Path:
    b = brand["brand"]
    seo = spec.get("seo", {})
    aff_links = spec.get("affiliate_finds", [])
    tags = seo.get("tags", [])

    lines = [
        f"# SEO & Publishing Pack — {spec['title']}",
        "",
        f"- **Brand**: {b['name']} ({b['handle']})",
        f"- **Video Duration**: `{duration_sec:.2f}s` (`1080x1920`, `60fps`, `48kHz`, **Zero Music**)",
        f"- **Voice**: `{spec.get('voice', brand['voice']['default'])}`",
        "",
        "## YouTube Shorts Title",
        f"`{seo.get('youtube_title', spec['title'])}`",
        "",
        "## YouTube Shorts Description (Copy-Paste Ready)",
        "```text",
        seo.get("youtube_hook", ""),
        "",
        f"Free Printable — 15-Minute Evening Home Reset Checklist:",
        f"{b['website_url']}#free-checklist",
        "",
        f"Shop The Calm Minimalist Home System (US Letter + A4):",
        f"{b['website_url']}#digital-systems",
        "",
    ]

    if aff_links:
        lines.append("Curated Minimalist Home Finds:")
        for item in aff_links:
            lines.append(f"- {item['label']}: {item['url']}")
        lines.append("")

    lines.extend(
        [
            f"Disclosure: {b['ftc_disclosure']}",
            "",
            " ".join(f"#{t.lstrip('#')}" for t in tags[:8]),
            "```",
            "",
            "## Pinterest Pin Copy",
            f"- **Pin Title**: `{seo.get('pinterest_title', spec['pin']['headline'])}`",
            f"- **Pin Description**: {seo.get('pinterest_description', '')}",
            f"- **Destination URL**: `{b['website_url']}`",
            f"- **Alt Text**: {seo.get('pinterest_alt', 'Warm minimalist home organization with hands-only aesthetic in cream and sage tones.')}",
            "",
            "## Voice-Over Transcript",
            f"> {spec['voice_over_script']}",
            "",
        ]
    )

    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Build 60fps Global Minimalist Home Short + Pinterest Pins.")
    parser.add_argument("--spec", required=True, help="Path to YAML job specification.")
    parser.add_argument("--out", required=True, help="Output directory for MP4, pins, and SEO pack.")
    parser.add_argument("--preset", default="medium", help="FFmpeg x264 preset (fast, medium, slow).")
    args = parser.parse_args()

    brand = yaml.safe_load((REPO_ROOT / "brand.yaml").read_text(encoding="utf-8"))
    spec_path = Path(args.spec).resolve()
    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    enforce_halal_guardrails(spec)

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    voice = spec.get("voice", brand["voice"]["default"])
    rate = spec.get("rate", brand["voice"].get("rate", "+0%"))
    script = " ".join(spec["voice_over_script"].split())

    print(f"[1/4] Synthesizing & mastering zero-music English VO ({voice})...")
    master_wav, duration_sec = master_voiceover(script, voice, rate, out_dir)
    print(f"      Mastered VO duration: {duration_sec:.2f}s (48kHz stereo, -16 LUFS)")

    # Resolve scene image paths relative to spec file directory or repo root
    scene_paths: list[Path] = []
    motions: list[str] = []
    for scene in spec["scenes"]:
        img_p = Path(scene["image"])
        if not img_p.is_absolute():
            candidate = spec_path.parent / img_p
            img_p = candidate if candidate.exists() else (REPO_ROOT / img_p)
        if not img_p.exists():
            raise FileNotFoundError(f"Scene image not found: {img_p}")
        scene_paths.append(img_p)
        motions.append(scene.get("motion", "zoom_in"))

    mp4_path = out_dir / "short_1080x1920_60fps.mp4"
    print(f"[2/4] Rendering 60fps 1080x1920 video ({len(scene_paths)} scenes, {duration_sec:.2f}s)...")
    render_60fps_video(
        scene_paths=scene_paths,
        motions=motions,
        audio_path=master_wav,
        duration_sec=duration_sec,
        output_mp4=mp4_path,
        preset=args.preset,
    )

    print("[3/4] Generating 1000x1500 Pinterest Editorial Pins...")
    pin_cfg = spec.get("pin", {})
    brand_footer = brand["brand"]["name"]
    render_editorial_band_pin(
        hero_image_path=scene_paths[-1],
        kicker=pin_cfg.get("kicker", "Calm Minimalist Home"),
        headline=pin_cfg.get("headline", spec["title"]),
        subtitle=pin_cfg.get("subtitle", "Free 15-Minute Evening Reset Checklist"),
        brand_footer=brand_footer,
        output_path=out_dir / "pin_editorial.png",
    )
    render_split_grid_pin(
        image_paths=scene_paths[-2:] if len(scene_paths) >= 2 else scene_paths,
        kicker=pin_cfg.get("kicker", "Minimalist Home Reset"),
        headline=pin_cfg.get("headline", spec["title"]),
        cta_label=pin_cfg.get("cta_label", "Get Free Checklist"),
        brand_footer=brand["brand"]["website_url"].replace("https://", "").rstrip("/"),
        output_path=out_dir / "pin_split.png",
    )

    print("[4/4] Writing FTC-compliant SEO & publishing pack...")
    seo_path = write_seo_pack(brand, spec, duration_sec, out_dir / "seo_pack.md")

    print(f"\nDone! Outputs written to {out_dir}:")
    print(f"  - Video: {mp4_path}")
    print(f"  - Pins : {out_dir / 'pin_editorial.png'}, {out_dir / 'pin_split.png'}")
    print(f"  - SEO  : {seo_path}")


if __name__ == "__main__":
    main()
