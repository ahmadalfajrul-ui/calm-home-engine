# Threads Video Workflow (Antigravity + Playwright + FFmpeg)

Starter project modular untuk mempelajari dan mengembangkan **AI Code-Driven Video Workflow** (seperti di modul *Claude Labs* / *PROMPT ANIMASI*) sepenuhnya di Antigravity — dari 1 file `spec.yaml` menjadi video vertikal `1080×1920` siap upload ke **Meta Threads**.

## Arsitektur Pipeline (Audio-First → Visual Approval → Render → QA → Publish)

```text
spec.yaml
  ├── 01_audio.py            → edge-tts (VO Indonesia) + silence trim + SFX non-musik + -16 LUFS → build/timeline.json
  ├── 02_render.py (stills)  → Playwright + scene_renderer.html → output/stills/stills_preview_grid.png (Approval Visual!)
  ├── 02_render.py (test)    → Render cepat 480p @ 15fps → cek ritme & sync audio
  ├── 02_render.py (final)   → Render 1080×1920 @ 30fps H.264 yuv420p + AAC 48kHz → output/*_threads_1080p.mp4
  ├── 03_qa.py               → ffprobe Threads compliance check + 6-frame qa_contact_sheet.png
  ├── 04_publish_threads.py   → Upload ke Meta Threads via Graph API v1.0
  ├── 05_publish_youtube.py   → Upload MP4 lokal ke YouTube Shorts via Data API v3
  └── 06_publish_instagram.py → Upload Reels/Foto ke Instagram via Graph API
```

## Cara Menjalankan

```bash
# 1. Generate audio & kunci timeline berdasarkan durasi suara asli
python3 01_audio.py --spec spec.yaml --out build

# 2. Buat Still Preview (cek visual sebelum render berat!)
python3 02_render.py --timeline build/timeline.json --mode stills --out output

# 3. Render test 480p (opsional, super cepat)
python3 02_render.py --timeline build/timeline.json --mode test --out output

# 4. Render final 1080p siap upload Threads, YouTube Shorts & Instagram Reels
python3 02_render.py --timeline build/timeline.json --mode final --out output

# 5. Jalankan QA otomatis & buat contact sheet
python3 03_qa.py --video output/reset_15_menit_threads_1080p.mp4 --out output/qa

# 6. Uji payload Threads (dry-run) atau publish live
python3 04_publish_threads.py --spec spec.yaml --video-url "https://<url-publik-mp4>" --dry-run

# 7. Uji payload YouTube Shorts (dry-run) atau upload sebagai Private
python3 05_publish_youtube.py --spec spec.yaml --video ../site/media/reset_15_menit_threads_1080p.mp4 --privacy private --dry-run

# 8. Uji payload Instagram Reels (dry-run) atau publish live
python3 06_publish_instagram.py --spec spec.yaml --video-url "https://<url-publik-mp4>" --dry-run
```

## Cara Mengembangkan untuk Monetisasi Jangka Panjang
1. **Duplikasi `spec.yaml`** per episode (mis. `specs/ep02_dapur_tenang.yaml`) — ubah naskah & poin saja, tanpa menulis ulang kode.
2. **Standar Halal & Brand Konsisten**: Zero musik (hanya VO + SFX udara/klik non-musik), ilustrasi flat-vector SVG tanpa wajah/makhluk hidup, palet & font terkunci.
3. **Funnel CTA di Scene Terakhir**: Arahkan penonton ke lead magnet PDF gratis / produk digital / katalog link-in-bio (seperti storefront `calm-home-engine`).
4. **Automasi Batch**: Jalankan `run_workflow.py` untuk memproduksi 5–7 video per minggu sekaligus.
