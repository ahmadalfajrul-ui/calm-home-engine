#!/usr/bin/env python3
"""
Step 06 — Instagram Graph API Reels / Image Publisher
Alur resmi publikasi Reels/Foto ke Instagram Professional Account:
  1. Pastikan video MP4 / gambar dapat diakses via HTTPS publik (mis. GitHub Pages)
  2. POST /{ig_user_id}/media          (media_type=REELS, video_url, caption, share_to_feed=true)
  3. Poll GET /{creation_id}?fields=status_code,status sampai FINISHED
  4. POST /{ig_user_id}/media_publish  (creation_id)

Mendukung 2 mode autentikasi:
  1. Environment variables (cocok untuk GitHub Actions):
       INSTAGRAM_ACCESS_TOKEN, INSTAGRAM_USER_ID
       (opsional: INSTAGRAM_GRAPH_BASE, default https://graph.facebook.com/v22.0)
  2. File lokal (chmod 600, jangan di-commit ke git):
       ~/.config/instagram/credentials.json
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import yaml

DEFAULT_GRAPH_BASE = "https://graph.facebook.com/v22.0"


def _read_error(err: urllib.error.HTTPError) -> str:
    try:
        return err.read().decode("utf-8", errors="replace")
    except Exception:
        return str(err)


def http_json(url: str, token: str, data: dict | None = None) -> dict:
    headers = {"Authorization": f"Bearer {token}"}
    if data is not None:
        encoded = urllib.parse.urlencode(data).encode("utf-8")
        req = urllib.request.Request(url, data=encoded, headers=headers, method="POST")
    else:
        req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Instagram API HTTP {e.code}: {_read_error(e)}") from e


def load_credentials(creds_path: Path) -> tuple[str, str, str]:
    env_token = os.environ.get("INSTAGRAM_ACCESS_TOKEN", "").strip()
    env_uid = os.environ.get("INSTAGRAM_USER_ID", "").strip()
    env_base = os.environ.get("INSTAGRAM_GRAPH_BASE", "").strip()
    if env_token and env_uid:
        return env_token, env_uid, (env_base or DEFAULT_GRAPH_BASE)

    if not creds_path.exists():
        raise FileNotFoundError(
            f"Credentials file tidak ditemukan: {creds_path} "
            "(atau set env INSTAGRAM_ACCESS_TOKEN dan INSTAGRAM_USER_ID)."
        )
    data = json.loads(creds_path.read_text(encoding="utf-8"))
    token = (data.get("access_token") or "").strip()
    uid = str(data.get("ig_user_id") or "").strip()
    base = (env_base or data.get("graph_host") or DEFAULT_GRAPH_BASE).rstrip("/")
    if not token or not uid:
        raise RuntimeError("access_token atau ig_user_id kosong di credentials.json.")
    return token, uid, base


import re

HASHTAG_RE = re.compile(r"#[\w\u00C0-\u024F]+")
MENTION_RE = re.compile(r"@[A-Za-z0-9._]+")
GENERIC_BISMILLAH_RE = re.compile(r"^\s*(﷽|bismillahirrahmanirrahim\b)", re.IGNORECASE)


def validate_caption_rules(spec: dict, caption: str) -> None:
    if len(caption) > 2200:
        raise ValueError(f"Caption terlalu panjang ({len(caption)} karakter; batas Instagram 2.200 karakter).")

    ig_block = spec.get("instagram_post") or {}
    rules = ig_block.get("caption_rules") or {}
    if not rules:
        return

    first_line = (caption.splitlines()[0] if caption.splitlines() else "").strip()
    if rules.get("forbid_generic_bismillah_opener") and GENERIC_BISMILLAH_RE.match(first_line):
        raise ValueError("Caption ditolak guardrail: baris pertama tidak boleh memakai pembuka generik Bismillah.")

    max_hashtags = rules.get("max_hashtags")
    if max_hashtags is not None:
        tags = HASHTAG_RE.findall(caption)
        if len(tags) > int(max_hashtags):
            raise ValueError(f"Caption ditolak guardrail: jumlah hashtag {len(tags)} melebihi batas {max_hashtags}.")

    expected_handle = (rules.get("expected_handle") or "").strip().lower()
    if expected_handle:
        if expected_handle not in caption.lower():
            raise ValueError(f"Caption ditolak guardrail: handle wajib '{expected_handle}' tidak ditemukan.")
        # Deteksi typo mirip handle utama (mis. @rumahseorsngistri)
        allowed_mentions = {m.lower() for m in rules.get("allowed_mentions") or []}
        allowed_mentions.add(expected_handle)
        for m in MENTION_RE.findall(caption):
            ml = m.rstrip(".").lower()
            if ml not in allowed_mentions and expected_handle[1:6] in ml:
                raise ValueError(f"Caption ditolak guardrail: kemungkinan typo handle '{m.rstrip('.')}' (seharusnya '{expected_handle}').")

    required_substrings = rules.get("required_substrings") or []
    for req in required_substrings:
        if req.lower() not in caption.lower():
            raise ValueError(f"Caption ditolak guardrail: frasa wajib '{req}' tidak ditemukan.")


def publish_instagram(
    spec_path: Path,
    video_url: str | None,
    image_url: str | None,
    share_to_feed: bool,
    creds_path: Path,
    dry_run: bool,
    cover_url: str | None = None,
    result_json: Path | None = None,
) -> dict | None:
    if not video_url and not image_url:
        raise ValueError("Wajib isi --video-url (untuk Reels) atau --image-url (untuk Foto).")
    if video_url and image_url:
        raise ValueError("Pilih salah satu saja: --video-url atau --image-url.")

    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    ig_block = spec.get("instagram_post") or {}
    caption = (ig_block.get("caption") or (spec.get("threads_post") or {}).get("caption") or "").strip()

    validate_caption_rules(spec, caption)

    if video_url:
        payload = {
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
            "share_to_feed": "true" if share_to_feed else "false",
        }
        if cover_url:
            payload["cover_url"] = cover_url
    else:
        payload = {
            "image_url": image_url,
            "caption": caption,
        }

    print(f"[instagram] Caption ({len(caption)}/2200 chars):\n---\n{caption}\n---")
    print(f"[instagram] Media URL: {video_url or image_url}")
    if cover_url:
        print(f"[instagram] Cover URL: {cover_url}")

    if dry_run:
        print("[instagram] DRY RUN OK (caption guardrails passed). Payload siap kirim:")
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        if result_json:
            result_json.parent.mkdir(parents=True, exist_ok=True)
            result_json.write_text(
                json.dumps({"dry_run": True, "payload": payload}, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        return None

    token, ig_user_id, graph_base = load_credentials(creds_path)

    # 1. Create media container
    create_res = http_json(f"{graph_base}/{ig_user_id}/media", token, payload)
    creation_id = create_res["id"]
    print(f"[instagram] Container created: {creation_id}")

    # 2. Poll container status until FINISHED
    for attempt in range(1, 37):
        time.sleep(5)
        st = http_json(f"{graph_base}/{creation_id}?fields=status_code,status", token)
        state = st.get("status_code", "UNKNOWN")
        print(f"[instagram] Poll #{attempt}: {state}")
        if state == "FINISHED":
            break
        if state in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram container gagal: {st}")
    else:
        raise TimeoutError("Menunggu pemrosesan media Instagram terlalu lama (>180 detik).")

    # 3. Publish container
    pub_res = http_json(
        f"{graph_base}/{ig_user_id}/media_publish",
        token,
        {"creation_id": creation_id},
    )
    media_id = pub_res["id"]
    info = http_json(f"{graph_base}/{media_id}?fields=id,permalink,media_type,timestamp,username", token)
    print(f"[instagram] PUBLISHED! Media ID: {media_id}")
    print(f"[instagram] Permalink : {info.get('permalink')}")
    if result_json:
        result_json.parent.mkdir(parents=True, exist_ok=True)
        result_json.write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")
    return info


def main() -> None:
    default_creds = Path.home() / ".config" / "instagram" / "credentials.json"
    parser = argparse.ArgumentParser(description="Publish Reels or Image to Instagram via Graph API")
    parser.add_argument("--spec", type=Path, default=Path("spec.yaml"))
    parser.add_argument("--video-url", default=None, help="Public HTTPS URL to 9:16 MP4 video (Reels)")
    parser.add_argument("--cover-url", default=None, help="Optional public HTTPS URL to Reels cover JPEG (Sampul)")
    parser.add_argument("--image-url", default=None, help="Public HTTPS URL to JPEG/PNG image")
    parser.add_argument("--no-feed", action="store_true", help="Do not share Reel to main profile grid")
    parser.add_argument("--creds-file", type=Path, default=default_creds)
    parser.add_argument("--result-json", type=Path, default=None, help="Optional path to save publish result JSON")
    parser.add_argument("--dry-run", action="store_true", help="Validate caption & payload without posting")
    args = parser.parse_args()

    publish_instagram(
        spec_path=args.spec,
        video_url=args.video_url,
        image_url=args.image_url,
        share_to_feed=not args.no_feed,
        creds_path=args.creds_file,
        dry_run=args.dry_run,
        cover_url=args.cover_url,
        result_json=args.result_json,
    )


if __name__ == "__main__":
    main()
