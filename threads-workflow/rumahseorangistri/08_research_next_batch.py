#!/usr/bin/env python3
"""
Step 08 — Data-Driven Next-Batch Research Brief Generator untuk @rumahseorangistri

Membaca hasil instagram_analytics.json (dari 07_analyze_instagram.py) dan queue.json,
lalu menghitung metrik viralitas sesungguhnya:
  - Rewatch Ratio = views / reach (target >= 2.0x)
  - Save Rate     = saved / reach * 100%
  - Share Rate    = shares / reach * 100%
  - Funnel Check  = website_clicks pada 30 hari terakhir

Menghasilkan brief riset Markdown berisi:
  1. Topik & pola hook pemenang berdasarkan rewatch + save rate
  2. Rekomendasi komposisi pilar & layout (icons_4 / essay_bullets / doa_clean) untuk batch berikutnya
  3. Diagnosis CTA funnel & saran eksperimen A/B berikutnya
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

PILLAR_KEYWORDS = {
    "reframing_ujian": ("ujian", "sabar", "lelah", "perantara", "sempurna", "senyum", "luka", "emosi"),
    "doa_spesifik": ("doa", "yaa allah", "ya allah", "semoga allah", "aamiin", "pandangan", "rezeki", "surga"),
    "faidah_ulama": ("syaikh", "ustadz", "hadits", "hr.", "ketaatan", "ma'ruf", "syariat", "ulama", "adab", "dzikir"),
}


def detect_pillar(caption: str) -> str:
    low = (caption or "").lower()
    scores = {p: sum(1 for kw in kws if kw in low) for p, kws in PILLAR_KEYWORDS.items()}
    best = max(scores.items(), key=lambda kv: kv[1])
    return best[0] if best[1] > 0 else "umum"


def short_line(text: str, n: int = 75) -> str:
    line = re.sub(r"\s+", " ", (text or "").strip().splitlines()[0]) if (text or "").strip() else "(tanpa caption)"
    return line if len(line) <= n else line[: n - 1] + "…"


def generate_brief(analytics_path: Path, queue_path: Path | None, out_md: Path) -> str:
    raw = json.loads(analytics_path.read_text(encoding="utf-8"))
    posts = raw.get("posts") or []
    acc_metrics = ((raw.get("analysis") or {}).get("account_insights") or {}).get("metrics") or {}

    enriched: list[dict[str, Any]] = []
    for p in posts:
        reach = int(p.get("reach") or 0)
        views = int(p.get("views") or 0)
        saved = int(p.get("saved") or 0)
        shares = int(p.get("shares") or 0)
        if reach <= 0:
            continue
        rewatch = round(views / reach, 2)
        save_rate = round((saved / reach) * 100, 2)
        share_rate = round((shares / reach) * 100, 2)
        # Composite viral score weighting rewatch, saves, shares, and total views
        viral_score = round((rewatch * 25.0) + (save_rate * 8.0) + (share_rate * 6.0) + (views / 5000.0), 2)
        enriched.append({
            **p,
            "pillar": detect_pillar(p.get("caption") or ""),
            "rewatch_ratio": rewatch,
            "save_rate_pct": save_rate,
            "share_rate_pct": share_rate,
            "viral_score": viral_score,
        })

    by_pillar: dict[str, list[dict[str, Any]]] = {}
    for item in enriched:
        by_pillar.setdefault(item["pillar"], []).append(item)

    top_viral = sorted(enriched, key=lambda x: x["viral_score"], reverse=True)[:7]
    top_rewatch = sorted(enriched, key=lambda x: x["rewatch_ratio"], reverse=True)[:5]

    clicks = acc_metrics.get("website_clicks", 0)
    if isinstance(clicks, dict):
        clicks = clicks.get("total", 0)

    pending_cnt = 0
    published_cnt = 0
    if queue_path and queue_path.exists():
        q = json.loads(queue_path.read_text(encoding="utf-8"))
        eps = q.get("episodes") or []
        pending_cnt = sum(1 for e in eps if e.get("status") == "pending")
        published_cnt = sum(1 for e in eps if e.get("status") == "published")

    lines: list[str] = []
    lines.append("# Riset Data Otomatis untuk Batch Konten Berikutnya — `@rumahseorangistri`")
    lines.append("")
    lines.append(f"- **Sampel Reels Ber-Insights**: {len(enriched)} video")
    lines.append(f"- **Status Queue Saat Ini**: `{published_cnt}` published · `{pending_cnt}` pending")
    lines.append(f"- **Website Clicks (30 Hari)**: `{clicks}`")
    lines.append("")

    lines.append("## 1. Performa Pilar Berdasarkan Rewatch & Save Rate")
    lines.append("| Pilar | Jumlah | Avg Views | Avg Rewatch (Views/Reach) | Avg Save Rate | Avg Share Rate |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: |")
    pillar_rank = []
    for p_name, items in by_pillar.items():
        avg_v = sum(x["views"] for x in items) / len(items)
        avg_rw = sum(x["rewatch_ratio"] for x in items) / len(items)
        avg_sv = sum(x["save_rate_pct"] for x in items) / len(items)
        avg_sh = sum(x["share_rate_pct"] for x in items) / len(items)
        pillar_rank.append((p_name, len(items), avg_v, avg_rw, avg_sv, avg_sh))
    for p_name, n, avg_v, avg_rw, avg_sv, avg_sh in sorted(pillar_rank, key=lambda r: -r[2]):
        lines.append(f"| `{p_name}` | {n} | {avg_v:,.0f} | **{avg_rw:.2f}×** | {avg_sv:.2f}% | {avg_sh:.2f}% |")
    lines.append("")

    lines.append("## 2. Top 7 Konten Pemenang (Skor Viralitas Gabungan)")
    lines.append("| Pilar | Views | Rewatch | Save% | Share% | Hook |")
    lines.append("| --- | ---: | ---: | ---: | ---: | --- |")
    for item in top_viral:
        hook = short_line(item.get("caption") or "", 60).replace("|", "\\|")
        link = item.get("permalink")
        cell = f"[{hook}]({link})" if link else hook
        lines.append(
            f"| `{item['pillar']}` | {item['views']:,} | {item['rewatch_ratio']:.2f}× | "
            f"{item['save_rate_pct']:.2f}% | {item['share_rate_pct']:.2f}% | {cell} |"
        )
    lines.append("")

    lines.append("## 3. Top 5 Rasio Rewatch Tertinggi (Patokan Panjang Teks 6 Detik)")
    for item in top_rewatch:
        lines.append(
            f"- **{item['rewatch_ratio']:.2f}×** ({item['views']:,} views / {item['reach']:,} reach, {item['saved']:,} saves): "
            f"{short_line(item.get('caption') or '', 80)}"
        )
    lines.append("")

    lines.append("## 4. Rekomendasi Otomatis untuk Batch 12 Episode Berikutnya")
    best_pillar = sorted(pillar_rank, key=lambda r: -r[2])[0][0] if pillar_rank else "reframing_ujian"
    lines.append(f"- **Perbesar porsi pilar terkuat (`{best_pillar}`)** menjadi 5 dari 12 episode (~42%), sisanya seimbang antara 2 pilar lainnya.")
    lines.append("- **Kunci durasi 6,0 detik** (teks 100–120 kata dalam 1 halaman Sakura) untuk menjaga rasio rewatch di atas `2,0×`.")
    lines.append("- **Rotasi 3 layout Sakura asli**: `icons_4` (Reframing Ujian), `doa_clean` (Doa Spesifik), dan `essay_bullets` (Faidah Ulama / Adab).")
    if int(clicks or 0) == 0:
        lines.append(
            "- **Eksperimen Funnel (Wajib Revisi)**: `website_clicks` masih `0`. Uji CTA yang lebih konkret pada episode funnel berikutnya "
            "(sebutkan manfaat spesifik isi Perpustakaan di bio + pin komentar pertama mengarah ke bio)."
        )
    else:
        lines.append(
            f"- **Funnel Mulai Bekerja (`{clicks}` klik)**: Pertahankan rasio 1:3 funnel CTA dan replikasi sudut pandang dari episode funnel dengan save rate tertinggi."
        )

    md = "\n".join(lines).strip() + "\n"
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(md, encoding="utf-8")
    return md


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate data-driven research brief for next @rumahseorangistri Reels batch")
    parser.add_argument("--analytics", type=Path, required=True, help="Path ke instagram_analytics.json")
    parser.add_argument("--queue", type=Path, default=Path(__file__).resolve().parent / "queue.json")
    parser.add_argument("--out", type=Path, default=Path("output/ig_analytics/next_batch_research.md"))
    args = parser.parse_args()
    md = generate_brief(args.analytics, args.queue, args.out)
    print(md)


if __name__ == "__main__":
    main()
