#!/usr/bin/env python3
"""
Queue Orchestrator untuk Reels @rumahseorangistri (Sakura 6-Second Viral Format + Cover Grid)

Mendukung spec Sakura v2 (cover + body 1-halaman 6 detik, layout icons_4 / essay_bullets / doa_clean)
serta backward-compatible untuk episode lama (rsi_01 yang sudah published).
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
SAKURA_BUILDER = RSI_DIR / "build_sakura_reel.py"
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


def is_sakura_spec(spec: dict[str, Any]) -> bool:
    return isinstance(spec.get("cover"), dict) and isinstance(spec.get("body"), dict)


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

    if is_sakura_spec(spec):
        cover_lines = (spec.get("cover") or {}).get("lines") or []
        if len(cover_lines) < 3:
            errors.append(f"{entry['id']}: cover.lines minimal 3 baris")
        body = spec.get("body") or {}
        layout = body.get("layout")
        if layout not in {"icons_4", "essay_bullets", "doa_clean"}:
            errors.append(f"{entry['id']}: body.layout tidak dikenal '{layout}'")
        if not (body.get("title") or "").strip():
            errors.append(f"{entry['id']}: body.title kosong")
        if layout == "icons_4" and len(body.get("items") or []) < 3:
            errors.append(f"{entry['id']}: layout icons_4 butuh minimal 3 item")
        if layout in ("essay_bullets", "doa_clean") and not (body.get("blocks") or []):
            errors.append(f"{entry['id']}: layout {layout} butuh body.blocks")
    elif entry.get("status") == "pending":
        errors.append(f"{entry['id']}: episode pending wajib memakai format Sakura v2 (cover + body)")

    ig_block = spec.get("instagram_post") or {}
    caption = (ig_block.get("caption") or "").strip()
    if not caption:
        errors.append(f"{entry['id']}: instagram_post.caption kosong")
    else:
        try:
            pub_mod.validate_caption_rules(spec, caption)
        except Exception as exc:
            errors.append(f"{entry['id']}: {exc}")

    if entry.get("cta_type") == "funnel":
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
    layouts: dict[str, int] = {}

    for ep in episodes:
        errs = validate_spec(ep, pub_mod)
        all_errors.extend(errs)
        if ep.get("cta_type") == "funnel":
            funnel_count += 1
        p = ep.get("pillar", "unknown")
        pillars[p] = pillars.get(p, 0) + 1
        sp = yaml.safe_load((RSI_DIR / ep["spec"]).read_text(encoding="utf-8"))
        lay = (sp.get("body") or {}).get("layout") or "legacy"
        layouts[lay] = layouts.get(lay, 0) + 1

    if all_errors:
        print("VALIDASI GAGAL:", file=sys.stderr)
        for e in all_errors:
            print(f"  - {e}", file=sys.stderr)
        sys.exit(1)

    print(f"[rsi-queue] VALIDASI LULUS! Total {len(episodes)} episode.")
    print(f"[rsi-queue] Distribusi pilar : {json.dumps(pillars, ensure_ascii=False)}")
    print(f"[rsi-queue] Distribusi layout: {json.dumps(layouts, ensure_ascii=False)}")
    print(f"[rsi-queue] Rasio Funnel CTA : {funnel_count}/{len(episodes)} episode.")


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
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "rsi-publisher/2.0"})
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


def cleanup_old_staged_media(queue: dict[str, Any], keep: int) -> list[str]:
    if keep < 0 or not PAGES_MEDIA_DIR.exists():
        return []
    published = [ep for ep in (queue.get("episodes") or []) if ep.get("status") == "published"]
    published.sort(key=lambda e: e.get("published_at") or "")
    to_remove = published[:-keep] if keep > 0 else published
    removed: list[str] = []
    for ep in to_remove:
        for suffix in (".mp4", "_cover.jpg"):
            f = PAGES_MEDIA_DIR / f"{ep['id']}{suffix}"
            if f.exists():
                f.unlink()
                removed.append(str(f.relative_to(REPO_ROOT)))
    return removed


def main() -> None:
    parser = argparse.ArgumentParser(description="Orchestrate @rumahseorangistri Sakura Reels queue")
    parser.add_argument("--validate-all", action="store_true", help="Validasi semua episode & queue.json")
    parser.add_argument("--print-next", action="store_true", help="Cetak ID episode pending berikutnya")
    parser.add_argument("--episode", default="", help="Pilih episode_id spesifik (opsional)")
    parser.add_argument("--render", action="store_true", help="Render Sakura cover JPG + 6s MP4 + QA")
    parser.add_argument("--stage-pages", action="store_true", help="Salin MP4 & Cover JPG ke site/media/rsi/")
    parser.add_argument("--wait-url", action="store_true", help="Tunggu URL MP4 & Cover JPG GitHub Pages HTTP 200")
    parser.add_argument("--publish", action="store_true", help="Publish ke Instagram via 06_publish_instagram.py")
    parser.add_argument("--dry-run", action="store_true", help="Validasi publish tanpa upload live")
    parser.add_argument("--cleanup-keep", type=int, default=-1, help="Hapus media lama yang sudah published (sisakan N terbaru)")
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
    cover_url = f"{PAGES_BASE_URL}/{ep_id}_cover.jpg"

    if args.print_next:
        print(ep_id)
        return

    pub_mod = load_publish_module()
    errs = validate_spec(ep, pub_mod)
    if errs:
        raise SystemExit("ERROR Validasi Spec:\n" + "\n".join(errs))

    ep_out = args.out / ep_id
    mp4_path = ep_out / f"{ep_id}.mp4"
    cover_path = ep_out / f"{ep_id}_cover.jpg"
    qa_dir = ep_out / "qa"
    result_json = ep_out / "publish_result.json"

    py = sys.executable

    if args.render:
        ep_out.mkdir(parents=True, exist_ok=True)
        run_cmd([py, str(SAKURA_BUILDER), "--spec", str(spec_path), "--out", str(ep_out)])
        run_cmd([py, "03_qa.py", "--video", str(mp4_path), "--out", str(qa_dir)])
        qa_report = json.loads((qa_dir / "qa_report.json").read_text(encoding="utf-8"))
        if not qa_report.get("all_passed"):
            raise SystemExit(f"ERROR QA gagal untuk {ep_id}: {qa_report}")
        print(f"[rsi-queue] Render & QA LULUS: {mp4_path} + {cover_path}", flush=True)

    if args.stage_pages:
        if not mp4_path.exists() or not cover_path.exists():
            raise SystemExit(f"ERROR: MP4/Cover belum ada di {ep_out}. Jalankan --render terlebih dahulu.")
        PAGES_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(mp4_path, PAGES_MEDIA_DIR / f"{ep_id}.mp4")
        shutil.copy2(cover_path, PAGES_MEDIA_DIR / f"{ep_id}_cover.jpg")
        print(f"[rsi-queue] Staged MP4 + Cover JPG ke {PAGES_MEDIA_DIR}", flush=True)

    if args.wait_url:
        wait_for_public_url(video_url)
        wait_for_public_url(cover_url)

    if args.publish:
        cmd = [
            py, "06_publish_instagram.py",
            "--spec", str(spec_path),
            "--video-url", video_url,
            "--cover-url", cover_url,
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
            ep["cover_url"] = cover_url
            save_queue(queue)
            print(f"[rsi-queue] queue.json diperbarui -> {ep_id} published ({ep['permalink']})", flush=True)

    if args.cleanup_keep >= 0:
        removed = cleanup_old_staged_media(queue, keep=args.cleanup_keep)
        if removed:
            print(f"[rsi-queue] Membersihkan media lama: {removed}", flush=True)


if __name__ == "__main__":
    main()
