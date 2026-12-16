---
name: global-home-video
description: Generate a 15-25 second vertical (9:16, 1080x1920, 60fps) global English minimalist home video (YouTube Shorts & Pinterest Video Pin), matching 1000x1500 editorial Pinterest static pins, 1-track calm voice-over (zero music), and FTC-compliant SEO metadata following strict hands-only modesty and halal rules.
---
# Global Minimalist Home Video & Pinterest Pin Skill

Use this skill whenever the user provides a household/minimalist home topic, product idea, or reference photo and asks to produce global English (US/UK) content for YouTube Shorts and Pinterest.

## 1. Non-Negotiable Halal & Production Standards

Always enforce these rules unless the user explicitly changes brand settings in `brand.yaml`:

- **Video Format**: `9:16` vertical, `1080x1920`, **60fps**, target duration `15–25 seconds` (optimal for YouTube Shorts retention and Pinterest Video Pins).
- **Pinterest Static Pin Format**: `1000x1500` (`2:3`), crisp editorial typography (`EB Garamond` + `Lato`) in the warm cream & sage palette.
- **Visual Style**: Warm minimalist editorial home aesthetic — soft warm cream (`#FAF7F2`), soft oat (`#EFE9DD`), pastel sage green (`#8C9F86`), deep sage (`#4E614B`), natural oak/linen textures, morning daylight. **No embedded text or watermarks inside AI-generated scene images.**
- **Character & Modesty Rules (STRICT)**:
  - `human_visibility`: Female hands and fingers ONLY (or calm empty room/object macro shots).
  - `sleeve_length`: Long-sleeve pastel clothing (cream, sage green, or soft oatmeal) that **completely covers wrists and forearms** (`no exposed wrists`, `no exposed forearms`, `no exposed arms`, `no human face`, `no full body`).
- **Audio Rules (STRICT — ZERO MUSIC)**:
  - **NO background music**, **NO musical instruments**, **NO musical jingles**.
  - **1-Track Continuous English VO**: Generate the entire narration as **one continuous audio track** using `edge-tts` (`--voice en-US-AvaNeural` by default, or `en-GB-SoniaNeural` when UK accent is requested; `--rate=+0%` to `+4%`).
  - Word count target: **38–58 English words** (~15–23 seconds at a calm, unhurried pace with natural commas/periods).
  - Master audio via `ffmpeg` to `48000 Hz` stereo, `afade=t=in:st=0:d=0.15`, `loudnorm=I=-16:TP=-1.5:LRA=11`, padded cleanly with `0.35s` calm trailing tail.
- **Halal Product Vetting**:
  - Never feature or link alcohol, pork/non-halal consumables, gambling, riba/interest-based financial apps, statues/figurines of living creatures, or immodest items.
  - Always include a transparent **FTC Affiliate Disclosure** in YouTube descriptions when linking Amazon Associates products.
- **Negative Prompt (Always Include in `generate_image`)**:
  `exposed wrists, exposed forearms, exposed arms, male hands, human face, full body, cluttered messy room, harsh dark shadows, neon colors, distorted fingers, extra fingers, text, subtitles, watermark, logo, statues, figurines`

## 2. Four-Beat Narrative Structure (15–25 Seconds)

1. **Hook (`0–3.5s`)** — Relatable everyday clutter/stress pain point in a calm home setting (subtle zoom-in `1.00 -> 1.08`).
2. **Shift / Method (`3.5–10s`)** — Female hands in wrist-covering pastel long sleeves neatly organizing or demonstrating the minimalist method/tool (smooth macro zoom + gentle pan `1.02 -> 1.12`).
3. **Calm Transformation (`10–16s`)** — Peaceful, sunlit, organized shelf/pantry/desk result showing visual relief (slow horizontal glide `1.08 -> 1.02`).
4. **Soft CTA (`16–22s`)** — Invite viewers to grab the free *15-Minute Evening Home Reset Checklist* or curated minimalist home finds via the storefront link in bio/description (gentle pull-back `1.10 -> 1.00`).

## 3. Execution Workflow

1. **Draft Spec YAML**: Create a spec YAML file matching `pipeline/examples/pantry_reset_spec.yaml` (title, voice, script, 3–4 scene definitions, pin headline/subtitle, curated halal Amazon search/product links).
2. **Generate 3–4 Consistent `9:16` Keyframe Images**: Call `generate_image` (`AspectRatio: "9:16"`) enforcing the strict modesty & warm cream/sage visual rules and zero embedded text.
3. **Run the Automated Pipeline**:
   ```bash
   python3 /home/antigravity/ahmadalfajrul-ui/calm-home-engine/pipeline/build_short.py \
     --spec <path_to_spec.yaml> \
     --out <output_dir>
   ```
   This script automatically:
   - Synthesizes single-track calm English voice-over (`edge-tts`) and masters to `-16 LUFS` `48kHz`.
   - Renders silky-smooth `1080x1920` **60fps** video via sub-pixel `Pillow` Lanczos easing + `ffmpeg` `libx264` (`-crf 18`, `-movflags +faststart`).
   - Generates `1000x1500` editorial Pinterest static pins (`pin_1.png`, `pin_2.png`).
   - Writes `seo_pack.md` containing YouTube Shorts title, FTC-compliant description, tags, and Pinterest pin copy.
4. **Verify Outputs**: Confirm `ffprobe` reports `1080x1920`, `60 fps`, `48000 Hz`, and visually inspect all keyframe/pin images for zero modesty violations before presenting to the user.
