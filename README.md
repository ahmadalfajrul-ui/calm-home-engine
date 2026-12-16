# Calm Hearth Studio — Global Minimalist Home Engine

A **\$0-fixed-cost, strict-halal** global English (USD) content, affiliate, and digital-product engine designed for a 1–2 hour/day solo operator powered by Antigravity.

## Core Standards
- **Zero Music / Zero Musical Instruments**: Calm single-track English voice-over (`en-US-AvaNeural` or `en-GB-SoniaNeural`) mastered to `-16 LUFS` at `48kHz`.
- **Hands-Only Modesty**: Female hands only with pastel long sleeves fully covering wrists and forearms; no faces, no exposed skin above the hands.
- **Vetted Halal Monetization**: Curated household/organization Amazon Associates links (with FTC disclosures), print-ready minimalist home PDF products (Lemon Squeezy / Gumroad / Etsy), and YouTube AdSense with strict sensitive-category blocking.

## Repository Layout
- `brand.yaml` — Single source of truth for brand name, palette, voice settings, and halal guardrails.
- `.agents/skills/global-home-video/SKILL.md` — Reusable Antigravity skill for global English 60fps YouTube Shorts + Pinterest Pins.
- `pipeline/` — Smooth 60fps sub-pixel `Pillow` + `ffmpeg` video renderer, `edge-tts` voice mastering, Pinterest `1000x1500` editorial pin generator, and SEO metadata generator.
- `products/` — Programmatic HTML/CSS → 300 DPI print-ready PDF generator (`US Letter` + `A4`) for *The Calm Minimalist Home System* flagship bundle and free *15-Minute Evening Reset* lead magnet.
- `site/` — Mobile-first static storefront & link-in-bio hub auto-deployed free via GitHub Pages.
- `ops/` — Halal vetting checklist, YouTube AdSense blocking guide, and content/revenue tracker CSV.

## Quick Start

### 1. Build the Digital Product Suite (US Letter + A4 PDFs & Mockup Previews)
```bash
python3 products/build_pdf.py
```

### 2. Render a 60fps Global English Short + Pinterest Pin from a Job Spec
```bash
python3 pipeline/build_short.py --spec pipeline/examples/pantry_reset_spec.yaml --out output/pantry_reset
```

### 3. Preview the Storefront Locally
```bash
python3 -m http.server 8000 --directory site
```

### 4. Customize Your Brand & Links
Edit `brand.yaml` and `site/catalog.json` with your Lemon Squeezy product URLs and Amazon Associates affiliate links, then push to `main` to auto-deploy GitHub Pages.
