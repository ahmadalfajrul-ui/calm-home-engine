#!/usr/bin/env python3
"""
Step 04 — Meta Threads Graph API v1.0 Video Publisher
Alur resmi publikasi video ke Threads:
  1. Pastikan video MP4 dapat diakses via HTTPS publik (mis. GitHub Pages / R2 / S3 / Drive public link)
  2. POST https://graph.threads.net/v1.0/{user_id}/threads  (media_type=VIDEO, video_url, text)
  3. Poll GET https://graph.threads.net/v1.0/{creation_id}?fields=status,error_message sampai FINISHED
  4. POST https://graph.threads.net/v1.0/{user_id}/threads_publish (creation_id)

Environment variables:
  THREADS_ACCESS_TOKEN  (wajib untuk publish live)
  THREADS_USER_ID       (opsional; otomatis diambil dari /v1.0/me jika kosong)
"""

import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import yaml

GRAPH_BASE = "https://graph.threads.net/v1.0"


def http_json(url: str, data: dict | None = None) -> dict:
    if data is not None:
        encoded = urllib.parse.urlencode(data).encode("utf-8")
        req = urllib.request.Request(url, data=encoded, method="POST")
    else:
        req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_user_id(token: str) -> str:
    url = f"{GRAPH_BASE}/me?{urllib.parse.urlencode({'fields': 'id,username', 'access_token': token})}"
    res = http_json(url)
    print(f"[threads] Authenticated as @{res.get('username', '?')} (id={res['id']})")
    return str(res["id"])


def publish_video(spec_path: Path, video_url: str, dry_run: bool) -> None:
    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    caption = (spec.get("threads_post", {}).get("caption") or "").strip()

    if len(caption) > 500:
        raise ValueError(f"Caption terlalu panjang ({len(caption)} karakter; batas Threads 500 karakter).")

    print(f"[threads] Caption ({len(caption)}/500 chars):\n---\n{caption}\n---")
    print(f"[threads] Video URL: {video_url}")

    if dry_run:
        payload = {
            "endpoint_create": f"{GRAPH_BASE}/{{user_id}}/threads",
            "media_type": "VIDEO",
            "video_url": video_url,
            "text": caption,
        }
        print("[threads] DRY RUN OK. Payload siap kirim:")
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return

    token = os.environ.get("THREADS_ACCESS_TOKEN", "").strip()
    if not token:
        print("ERROR: Env THREADS_ACCESS_TOKEN belum diset.", file=sys.stderr)
        sys.exit(1)

    user_id = os.environ.get("THREADS_USER_ID", "").strip() or get_user_id(token)

    # 1. Create VIDEO media container
    create_res = http_json(f"{GRAPH_BASE}/{user_id}/threads", {
        "media_type": "VIDEO",
        "video_url": video_url,
        "text": caption,
        "access_token": token,
    })
    creation_id = create_res["id"]
    print(f"[threads] Container created: {creation_id}")

    # 2. Poll container status until FINISHED
    for attempt in range(1, 25):
        time.sleep(5)
        status_url = f"{GRAPH_BASE}/{creation_id}?{urllib.parse.urlencode({'fields': 'status,error_message', 'access_token': token})}"
        st = http_json(status_url)
        state = st.get("status", "UNKNOWN")
        print(f"[threads] Poll #{attempt}: {state}")
        if state == "FINISHED":
            break
        if state in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Threads container gagal: {st}")
    else:
        raise TimeoutError("Menunggu proses video Threads terlalu lama (>120 detik).")

    # 3. Publish container
    pub_res = http_json(f"{GRAPH_BASE}/{user_id}/threads_publish", {
        "creation_id": creation_id,
        "access_token": token,
    })
    print(f"[threads] PUBLISHED! Thread ID: {pub_res.get('id')}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Publish rendered video to Meta Threads via Graph API")
    parser.add_argument("--spec", type=Path, default=Path("spec.yaml"))
    parser.add_argument("--video-url", required=True, help="Public HTTPS URL to the rendered 1080p MP4")
    parser.add_argument("--dry-run", action="store_true", help="Validate caption & payload without posting")
    args = parser.parse_args()
    publish_video(args.spec, args.video_url, args.dry_run)


if __name__ == "__main__":
    main()
