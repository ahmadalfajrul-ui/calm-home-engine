#!/usr/bin/env python3
"""
Step 01 — Audio First & Timeline Locking
Mengikuti prinsip workflow Claude Labs:
  1. Generate voice-over per scene (edge-tts)
  2. Rapikan jeda hening awal/akhir (FFmpeg silenceremove)
  3. Ukur durasi eksak tiap scene -> kunci timeline.json (visual mengikuti audio!)
  4. Buat SFX non-musik prosedural (filtered air-whoosh & soft tactile tap)
  5. Campur & master ke -16 LUFS @ 48kHz stereo (master_audio.wav)
"""

import argparse
import asyncio
import json
import math
import os
import random
import struct
import subprocess
import wave
from pathlib import Path

import edge_tts
import yaml


def run_cmd(cmd: list[str]) -> str:
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return res.stdout.strip()


def probe_duration(path: Path) -> float:
    out = run_cmd([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path),
    ])
    return float(out)


def write_wav_mono(path: Path, samples: list[float], sample_rate: int = 48000) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for s in samples:
            clamped = max(-1.0, min(1.0, s))
            frames += struct.pack("<h", int(clamped * 32767))
        wf.writeframes(bytes(frames))


def generate_air_whoosh(path: Path, sample_rate: int = 48000, duration: float = 0.28) -> None:
    """Pure non-musical filtered white-noise air sweep (zero pitch/melody)."""
    rng = random.Random(42)
    n = int(sample_rate * duration)
    # 2-pole moving average with time-varying smoothing for soft airy whoosh
    prev1 = 0.0
    prev2 = 0.0
    samples = []
    for i in range(n):
        t = i / max(1, n - 1)
        # Smooth bell envelope
        env = math.sin(math.pi * t) ** 1.8
        # Varying low-pass alpha (airy sweep)
        alpha = 0.06 + 0.22 * math.sin(math.pi * t)
        noise = rng.uniform(-1.0, 1.0)
        prev1 = prev1 + alpha * (noise - prev1)
        prev2 = prev2 + alpha * (prev1 - prev2)
        samples.append(prev2 * env * 0.42)
    write_wav_mono(path, samples, sample_rate)


def generate_tactile_pop(path: Path, sample_rate: int = 48000, duration: float = 0.055) -> None:
    """Very short non-musical soft air-tap / paper-click sound (no musical tone)."""
    rng = random.Random(7)
    n = int(sample_rate * duration)
    prev = 0.0
    samples = []
    for i in range(n):
        t = i / max(1, n - 1)
        env = math.exp(-t * 9.5) * math.sin(math.pi * min(1.0, t * 6.0))
        noise = rng.uniform(-1.0, 1.0)
        prev = prev + 0.18 * (noise - prev)
        samples.append(prev * env * 0.45)
    write_wav_mono(path, samples, sample_rate)


async def synth_scene_vo(text: str, voice: str, rate: str, pitch: str, out_mp3: Path) -> None:
    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
    await comm.save(str(out_mp3))


async def build_audio(spec_path: Path, build_dir: Path) -> None:
    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    audio_cfg = spec["audio"]
    sr = int(audio_cfg.get("sample_rate", 48000))
    gap = float(audio_cfg.get("scene_gap_sec", 0.35))
    tail_pad = float(audio_cfg.get("tail_pad_sec", 0.80))
    target_lufs = float(audio_cfg.get("target_lufs", -16))

    audio_dir = build_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    # 1. Generate subtle non-musical SFX
    whoosh_wav = audio_dir / "sfx_whoosh.wav"
    pop_wav = audio_dir / "sfx_pop.wav"
    generate_air_whoosh(whoosh_wav, sr)
    generate_tactile_pop(pop_wav, sr)

    # 2. Generate & trim each scene's voice-over
    scene_entries = []
    cursor = 0.25  # brief 250ms visual breath at opening
    for idx, scene in enumerate(spec["scenes"]):
        sid = scene["id"]
        raw_mp3 = audio_dir / f"{sid}_raw.mp3"
        clean_wav = audio_dir / f"{sid}_clean.wav"

        print(f"[audio] Synthesizing {sid} ({audio_cfg['voice']})...")
        await synth_scene_vo(
            text=scene["narration"],
            voice=audio_cfg["voice"],
            rate=audio_cfg.get("rate", "+0%"),
            pitch=audio_cfg.get("pitch", "+0Hz"),
            out_mp3=raw_mp3,
        )

        # Convert to 48kHz mono WAV and trim leading/trailing silence cleanly
        run_cmd([
            "ffmpeg", "-y", "-i", str(raw_mp3),
            "-af", "silenceremove=start_periods=1:start_silence=0.05:start_threshold=-45dB,areverse,silenceremove=start_periods=1:start_silence=0.05:start_threshold=-45dB,areverse",
            "-ar", str(sr), "-ac", "1",
            str(clean_wav),
        ])

        vo_dur = probe_duration(clean_wav)
        start_sec = round(cursor, 3)
        vo_start_sec = round(cursor + (0.08 if idx == 0 else 0.12), 3)
        scene_dur = round(vo_dur + (0.45 if idx < len(spec["scenes"]) - 1 else tail_pad + 0.25), 3)
        end_sec = round(start_sec + scene_dur, 3)

        # Distribute captions proportionally by character length across the VO duration
        caps = scene.get("captions", [])
        total_chars = sum(len(c) for c in caps) or 1
        cap_cursor = vo_start_sec
        caption_timings = []
        for c_idx, c_text in enumerate(caps):
            share = len(c_text) / total_chars
            c_dur = vo_dur * share
            c_end = (vo_start_sec + vo_dur) if c_idx == len(caps) - 1 else (cap_cursor + c_dur)
            caption_timings.append({
                "text": c_text,
                "start": round(cap_cursor, 3),
                "end": round(c_end + 0.12, 3),
            })
            cap_cursor = c_end

        scene_entries.append({
            **scene,
            "index": idx,
            "start_sec": start_sec,
            "end_sec": end_sec,
            "duration_sec": scene_dur,
            "vo_start_sec": vo_start_sec,
            "vo_duration_sec": round(vo_dur, 3),
            "audio_file": str(clean_wav),
            "caption_timings": caption_timings,
        })
        cursor = end_sec + (0.0 if idx == len(spec["scenes"]) - 1 else 0.0)
        # Keep tight pacing; gap is already built into scene_dur above

    total_duration = round(scene_entries[-1]["end_sec"], 3)

    # 3. Mix all scene VOs + non-musical SFX cues on exact timeline & master to -16 LUFS
    inputs = ["-f", "lavfi", "-t", f"{total_duration:.3f}", "-i", f"anullsrc=r={sr}:cl=stereo"]
    filter_parts = []
    mix_labels = ["[0:a]"]
    input_idx = 1

    sfx_enabled = audio_cfg.get("sfx", {}).get("enabled", True)

    for entry in scene_entries:
        # Voice-over track delayed to exact vo_start_sec
        inputs += ["-i", entry["audio_file"]]
        delay_ms = int(round(entry["vo_start_sec"] * 1000))
        lbl = f"vo{entry['index']}"
        filter_parts.append(
            f"[{input_idx}:a]adelay={delay_ms}|{delay_ms},aformat=channel_layouts=stereo[{lbl}]"
        )
        mix_labels.append(f"[{lbl}]")
        input_idx += 1

        # Optional non-musical SFX cue at scene start
        if sfx_enabled:
            cue = entry.get("sfx_cue")
            sfx_file = whoosh_wav if cue == "whoosh" else (pop_wav if cue == "pop" else None)
            if sfx_file is not None:
                inputs += ["-i", str(sfx_file)]
                sfx_ms = max(0, int(round((entry["start_sec"] - 0.04) * 1000)))
                slbl = f"sfx{entry['index']}"
                gain = 0.28 if cue == "whoosh" else 0.30
                filter_parts.append(
                    f"[{input_idx}:a]volume={gain},adelay={sfx_ms}|{sfx_ms},aformat=channel_layouts=stereo[{slbl}]"
                )
                mix_labels.append(f"[{slbl}]")
                input_idx += 1

    n_mix = len(mix_labels)
    filter_parts.append(
        f"{''.join(mix_labels)}amix=inputs={n_mix}:duration=first:dropout_transition=0:normalize=0,"
        f"loudnorm=I={target_lufs}:TP=-1.5:LRA=7[outa]"
    )

    master_wav = audio_dir / "master_audio.wav"
    cmd = [
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", ";".join(filter_parts),
        "-map", "[outa]",
        "-ar", str(sr), "-ac", "2",
        str(master_wav),
    ]
    print(f"[audio] Mixing {len(scene_entries)} scenes + mastering to {target_lufs} LUFS...")
    run_cmd(cmd)

    # 4. Save locked timeline.json
    timeline = {
        "project": spec["project"],
        "palette": spec["palette"],
        "threads_post": spec.get("threads_post", {}),
        "total_duration_sec": total_duration,
        "master_audio": str(master_wav),
        "scenes": scene_entries,
    }
    timeline_path = build_dir / "timeline.json"
    timeline_path.write_text(json.dumps(timeline, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"[audio] Done! Total duration locked at {total_duration:.2f}s -> {timeline_path}")
    for s in scene_entries:
        print(f"   - {s['id']}: {s['start_sec']:.2f}s -> {s['end_sec']:.2f}s (VO {s['vo_duration_sec']:.2f}s)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build audio track and locked timeline.json")
    parser.add_argument("--spec", type=Path, default=Path("spec.yaml"))
    parser.add_argument("--out", type=Path, default=Path("build"))
    args = parser.parse_args()
    asyncio.run(build_audio(args.spec, args.out))


if __name__ == "__main__":
    main()
