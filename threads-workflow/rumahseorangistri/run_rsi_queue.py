#!/usr/bin/env python3
"""
Queue Orchestrator untuk Reels @rumahseorangistri

Alur per episode:
  1. Pilih episode pending berikutnya di queue.json (atau --episode <id>)
  2. Validasi YAML spec & caption guardrails (anti typo handle, max 3 hashtag, anti opener generik)
  3. Render audio (01_audio.py) -> stills & final 1080p MP4 (02_render.py) -> QA (03_qa.py)
  4. Opsional: salin MP4 ke site/media/rsi/<id>.mp4 (--stage-pages)
  5. Opsional: tunggu URL GitHub Pages merespons HTTP 200 (--wait-url)
  6. Opsional: publish ke Instagram via 06_publish_instagram.py (--publish / --dry-run)
  7. Perbarui queue.json dan pangkas file MP4 lama di site/media/rsi/ (--cleanup-keep)
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import yaml

RSI_DIR = Path(__file__).resolve().parent
WORKFLOW_DIR = RSI_DIR.parent
REPO_ROOT = WORKFLOW_DIR.parent
QUEUE_PATH = RSI_DIR / "queue.json"
TEMPLATE_PATH = WORKFLOW_DIR / "rumahseorangistri_renderer.html"
PAGES_MEDIA_DIR = REPO_ROOT / "site" / "media" / "rsi"
PAGES_BASE_URL = "https://ahmadalfajrul-ui.github.io/calm-home-engine/media/rsi"


def load_publish_module():
    pub_path = WORKFLOW_DIR / "06_publish_instagram.py"
    spec = importlib.util.spec_from_file_location("publish_ig", pub_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_queue() -> dict[str, Any]:
    return json.loads(QUEUE_PATH.read_text(encoding="utf-8"))


def save_queue(data: dict[str, Any]) -> None:
    QUEUE_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def run_cmd(cmd: list[str], cwd: Path = WORKFLOW_DIR) -> None:
    print(f">>> {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, cwd=cwd, check=True)


def validate_spec(entry: dict[str, Any], pub_mod) -> list[str]:
    errors: list[str] = []
    spec_path = RSI_DIR / entry["spec"]
    if not spec_path.exists():
        return [f"{entry['id']}: file spec tidak ditemukan ({spec_path})"]

    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    if not isinstance(spec, dict):
        return [f"{entry['id']}: YAML tidak valid"]

    proj = spec.get("project") or {}
    if proj.get("id") != entry["id"]:
        errors.append(f"{entry['id']}: project.id '{proj.get('id')}' tidak cocok dengan queue id")

    scenes = spec.get("scenes") or []
    if len(scenes) < 3:
        errors.append(f"{entry['id']}: minimal 3 scene (ditemukan {len(scenes)})")
    valid_types = {"quote_hook", "reflection", "doa_card", "cta_closing"}
    for sc in scenes:
        if sc.get("type") not in valid_types:
            errors.append(f"{entry['id']}: scene '{sc.get('id')}' bertipe tidak dikenal '{sc.get('type')}'")
        if not (sc.get("narration") or "").strip():
            errors.append(f"{entry['id']}: scene '{sc.get('id')}' tidak punya narration")

    ig_block = spec.get("instagram_post") or {}
    caption = (ig_block.get("caption") or "").strip()
    if not caption:
        errors.append(f"{entry['id']}: instagram_post.caption kosong")
    else:
        try:
            pub_mod.validate_caption_rules(spec, caption)
        except Exception as exc:
            errors.append(f"{entry['id']}: {exc}")

    # Pastikan funnel episode benar-benar punya cta_variant=funnel di scene terakhir
    if entry.get("cta_type") == "funnel":
        last_scene = scenes[-1] if scenes else {}
        if last_scene.get("cta_variant") != "funnel":
            errors.append(f"{entry['id']}: cta_type=funnel tetapi scene terakhir tidak memakai cta_variant: funnel")
        if "perpustakaan rumah seorang istri" not in caption.lower():
            errors.append(f"{entry['id']}: episode funnel wajib menyebut 'Perpustakaan Rumah Seorang Istri' di caption")

    return errors


def validate_all() -> None:
    queue = load_queue()
    episodes = queue.get("episodes") or []
    if not episodes:
        print("ERROR: queue.json tidak berisi episode.", file=sys.stderr)
        sys.exit(1)

    pub_mod = load_publish_module()
    all_errors: list[str] = []
    funnel_count = 0
    pillars: dict[str, int] = {}

    for ep in episodes:
        errs = validate_spec(ep, pub_mod)
        all_errors.extend(errs)
        if ep.get("cta_type") == "funnel":
            funnel_count += 1
        p = ep.get("pillar", "unknown")
        pillars[p] = pillars.get(p, 0) + 1

    if all_errors:
        print("VALIDASI GAGAL:", file=sys.stderr)
        for e in all_errors:
            print(f"  - {e}", file=sys.stderr)
        sys.exit(1)

    print(f"[rsi-queue] VALIDASI LULUS! Total {len(episodes)} episode.")
    print(f"[rsi-queue] Distribusi pilar: {json.dumps(pillars, ensure_ascii=False)}")
    print(f"[rsi-queue] Rasio Funnel CTA: {funnel_count}/{len(episodes)} episode.")


def pick_episode(queue: dict[str, Any], episode_id: str | None) -> dict[str, Any]:
    episodes = queue.get("episodes") or []
    if episode_id:
        for ep in episodes:
            if ep["id"] == episode_id:
                return ep
        raise SystemExit(f"ERROR: Episode '{episode_id}' tidak ditemukan di queue.json.")

    for ep in episodes:
        if ep.get("status") == "pending":
            return ep
    raise SystemExit("INFO: Tidak ada episode berstatus 'pending' di queue.json.")


def wait_for_public_url(url: str, timeout_sec: int = 240, interval_sec: int = 8) -> None:
    deadline = time.time() + timeout_sec
    attempt = 0
    while time.time() < deadline:
        attempt += 1
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "rsi-publisher/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                if resp.status == 200:
                    ct = resp.headers.get("Content-Type", "")
                    cl = resp.headers.get("Content-Length", "?")
                    print(f"[rsi-queue] URL siap (HTTP 200, {ct}, {cl} bytes): {url}", flush=True)
                    return
        except urllib.error.HTTPError as exc:
            print(f"[rsi-queue] Poll URL #{attempt}: HTTP {exc.code} (menunggu GitHub Pages...)", flush=True)
        except Exception as exc:
            print(f"[rsi-queue] Poll URL #{attempt}: {exc}", flush=True)
        time.sleep(interval_sec)
    raise TimeoutError(f"URL publik tidak kunjung HTTP 200 setelah {timeout_sec} detik: {url}")


def cleanup_old_staged_mp4s(queue: dict[str, Any], keep: int) -> list[str]:
    if keep < 0 or not PAGES_MEDIA_DIR.exists():
        return []
    published = [ep for ep in (queue.get("episodes") or []) if ep.get("status") == "published"]
    published.sort(key=lambda e: e.get("published_at") or "")
    to_remove = published[:-keep] if keep > 0 else published
    removed: list[str] = []
    for ep in to_remove:
        mp4 = PAGES_MEDIA_DIR / f"{ep['id']}.mp4"
        if mp4.exists():
            mp4.unlink()
            removed.append(str(mp4.relative_to(REPO_ROOT)))
    return removed


def main() -> None:
    parser = argparse.ArgumentParser(description="Orchestrate @rumahseorangistri Reels queue")
    parser.add_argument("--validate-all", action="store_true", help="Validasi semua episode & queue.json")
    parser.add_argument("--print-next", action="store_true", help="Cetak ID episode pending berikutnya")
    parser.add_argument("--episode", default="", help="Pilih episode_id spesifik (opsional)")
    parser.add_argument("--render", action="store_true", help="Jalankan audio + stills + final 1080p + QA")
    parser.add_argument("--stage-pages", action="store_true", help="Salin MP4 final ke site/media/rsi/<id>.mp4")
    parser.add_argument("--wait-url", action="store_true", help="Tunggu URL GitHub Pages HTTP 200")
    parser.add_argument("--publish", action="store_true", help="Publish ke Instagram via 06_publish_instagram.py")
    parser.add_argument("--dry-run", action="store_true", help="Validasi publish tanpa upload live")
    parser.add_argument("--cleanup-keep", type=int, default=-1, help="Hapus MP4 lama yang sudah published (sisakan N terbaru)")
    parser.add_argument("--out", type=Path, default=WORKFLOW_DIR / "output" / "rsi", help="Folder output build & QA")
    args = parser.parse_args()

    if args.validate_all:
        validate_all()
        return

    queue = load_queue()
    ep = pick_episode(queue, args.episode.strip() or None)
    ep_id = ep["id"]
    spec_path = RSI_DIR / ep["spec"]
    video_url = f"{PAGES_BASE_URL}/{ep_id}.mp4"

    if args.print_next:
        print(ep_id)
        return

    pub_mod = load_publish_module()
    errs = validate_spec(ep, pub_mod)
    if errs:
        raise SystemExit("ERROR Validasi Spec:\n" + "\n".join(errs))

    ep_out = args.out / ep_id
    build_dir = ep_out / "build"
    mp4_path = ep_out / f"{ep_id}.mp4"
    qa_dir = ep_out / "qa"
    result_json = ep_out / "publish_result.json"

    py = sys.executable

    if args.render:
        ep_out.mkdir(parents=True, exist_ok=True)
        run_cmd([py, "01_audio.py", "--spec", str(spec_path), "--out", str(build_dir)])
        run_cmd([
            py, "02_render.py",
            "--timeline", str(build_dir / "timeline.json"),
            "--template", str(TEMPLATE_PATH),
            "--mode", "stills",
            "--out", str(ep_out),
        ])
        run_cmd([
            py, "02_render.py",
            "--timeline", str(build_dir / "timeline.json"),
            "--template", str(TEMPLATE_PATH),
            "--mode", "final",
            "--output-name", f"{ep_id}.mp4",
            "--out", str(ep_out),
        ])
        run_cmd([py, "03_qa.py", "--video", str(mp4_path), "--out", str(qa_dir)])
        qa_report = json.loads((qa_dir / "qa_report.json").read_text(encoding="utf-8"))
        if not qa_report.get("all_passed"):
            raise SystemExit(f"ERROR QA gagal untuk {ep_id}: {qa_report}")
        print(f"[rsi-queue] Render & QA LULUS: {mp4_path}", flush=True)

    if args.stage_pages:
        if not mp4_path.exists():
            raise SystemExit(f"ERROR: MP4 belum ada di {mp4_path}. Jalankan --render terlebih dahulu.")
        PAGES_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
        dest = PAGES_MEDIA_DIR / f"{ep_id}.mp4"
        shutil.copy2(mp4_path, dest)
        print(f"[rsi-queue] MP4 disalin ke GitHub Pages: {dest}", flush=True)

    if args.wait_url:
        wait_for_public_url(video_url)

    if args.publish:
        cmd = [
            py, "06_publish_instagram.py",
            "--spec", str(spec_path),
            "--video-url", video_url,
            "--result-json", str(result_json),
        ]
        if args.dry_run:
            cmd.append("--dry-run")
        run_cmd(cmd)

        if not args.dry_run and result_json.exists():
            info = json.loads(result_json.read_text(encoding="utf-8"))
            ep["status"] = "published"
            ep["published_at"] = dt.datetime.now(dt.timezone(dt.timedelta(hours=7))).isoformat()
            ep["ig_media_id"] = info.get("id")
            ep["permalink"] = info.get("permalink")
            ep["video_url"] = video_url
            save_queue(queue)
            print(f"[rsi-queue] queue.json diperbarui -> {ep_id} published ({ep['permalink']})", flush=True)

    if args.cleanup_keep >= 0:
        removed = cleanup_old_staged_mp4s(queue, keep=args.cleanup_keep)
        if removed:
            print(f"[rsi-queue] Membersihkan MP4 lama: {removed}", flush=True)


if __name__ == "__main__":
    main()
