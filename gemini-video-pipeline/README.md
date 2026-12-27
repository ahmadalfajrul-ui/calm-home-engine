# Gemini Omni 1.2 Flash — Full AI Video Pipeline

Pipeline produksi video AI penuh menggunakan model resmi **`gemini-omni-1.2-flash`** via SDK **`google-genai`** (Interactions API + Files API), lengkap dengan 4 gambar referensi *cel-shaded 2D anime* siap pakai, QA otomatis (`ffprobe` + 6-frame contact sheet), revisi *turn-by-turn*, dan ekspor letterbox `9:16` siap upload ke Threads/Reels.

## Struktur Folder
- `refs/` — 4 gambar referensi bergaya *2D cel-shaded anime* (style medan Mu'tah, karakter pahlawan berwajah tertutup kain merah + celah cahaya emas tanpa pedang pinggang, barisan Sahabat, dan prajurit Romawi).
- `jobs/mutah_fight.yaml` — Prompt multi-stage yang sudah dirapikan untuk `gemini-omni-1.2-flash` dalam 2 mode (`single` 15 detik & `extended` 8s + 8s).
- `run_gemini_video.py` — Skrip utama (upload Files API → generate video → download → QA contact sheet → opsional letterbox 9:16).

## Cara Pakai (Alur Hemat Biaya & Kualitas Maksimal)

```bash
# 0. Cek validasi tanpa memakai kuota API
python3 run_gemini_video.py --dry-run

# 1. Draft cepat 720p (Mode Single 15 detik — 1 API call)
python3 run_gemini_video.py --mode single --resolution 720p --aspect-ratio 16:9 --threads-letterbox

# ATAU Mode Extended 8s + 8s (koreografi 7 stage lebih lega & presisi)
python3 run_gemini_video.py --mode extended --resolution 720p --aspect-ratio 16:9 --threads-letterbox

# 2. Revisi turn-by-turn tanpa generate ulang dari nol
python3 run_gemini_video.py --edit "Make the crimson-and-gold ink arcs bolder and keep the 12fps stepped anime pacing crisp. Keep everything else the same." --resolution 720p

# 3. Render final 1080p setelah draft disetujui
python3 run_gemini_video.py --mode extended --resolution 1080p --aspect-ratio 16:9 --threads-letterbox
```
