#!/usr/bin/env python3
"""
Step 05 — YouTube Data API v3 Shorts/Video Publisher (Resumable Upload)
Mengunggah file MP4 lokal langsung ke YouTube menggunakan OAuth 2.0
(dengan auto-refresh access_token dari refresh_token).

Mendukung 2 mode autentikasi:
  1. Environment variables (cocok untuk GitHub Actions):
       YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN
  2. File lokal (chmod 600, jangan di-commit ke git):
       ~/.config/youtube/client_secret.json
       ~/.config/youtube/token.json
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import yaml

OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
YT_API_BASE = "https://www.googleapis.com/youtube/v3"
YT_UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"


def _read_error(err: urllib.error.HTTPError) -> str:
    try:
        return err.read().decode("utf-8", errors="replace")
    except Exception:
        return str(err)


def _refresh_access_token(client_id: str, client_secret: str, refresh_token: str) -> dict:
    body = urllib.parse.urlencode({
        "client_id": client_id,
        "client_secret": client_secret,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }).encode("utf-8")
    req = urllib.request.Request(OAUTH_TOKEN_URL, data=body, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Gagal refresh token (HTTP {e.code}): {_read_error(e)}") from e


def load_and_refresh_token(token_path: Path, client_secret_path: Path) -> str:
    # Mode 1: Environment variables (GitHub Actions / CI)
    env_cid = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    env_csec = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    env_rtok = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip()
    if env_cid and env_csec and env_rtok:
        refreshed = _refresh_access_token(env_cid, env_csec, env_rtok)
        print("[youtube] Access token diperoleh dari environment variables.")
        return refreshed["access_token"]

    # Mode 2: File lokal (~/.config/youtube/)
    if not token_path.exists():
        raise FileNotFoundError(
            f"Token file tidak ditemukan: {token_path} "
            "(atau set env YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN)."
        )
    token_data = json.loads(token_path.read_text(encoding="utf-8"))

    now = int(time.time())
    expires_at = int(token_data.get("expires_at", 0))
    if token_data.get("access_token") and now < expires_at - 60:
        return token_data["access_token"]

    refresh_token = token_data.get("refresh_token")
    if not refresh_token:
        raise RuntimeError("Access token kedaluwarsa dan tidak ada refresh_token di token.json.")
    if not client_secret_path.exists():
        raise FileNotFoundError(f"Client secret file tidak ditemukan: {client_secret_path}")

    sec_raw = json.loads(client_secret_path.read_text(encoding="utf-8"))
    sec = sec_raw.get("web") or sec_raw.get("installed") or next(iter(sec_raw.values()))

    refreshed = _refresh_access_token(sec["client_id"], sec["client_secret"], refresh_token)
    token_data["access_token"] = refreshed["access_token"]
    token_data["expires_at"] = now + int(refreshed.get("expires_in", 3600))
    token_path.write_text(json.dumps(token_data, indent=2), encoding="utf-8")
    os.chmod(token_path, 0o600)
    print("[youtube] Access token berhasil diperbarui otomatis.")
    return token_data["access_token"]


def build_metadata(spec: dict, privacy: str, publish_at: str | None) -> dict:
    project = spec.get("project", {}) or {}
    yt = spec.get("youtube_post", {}) or {}
    threads_caption = (spec.get("threads_post", {}) or {}).get("caption", "").strip()

    raw_title = (yt.get("title") or project.get("title") or "Untitled Short").strip()
    if "#shorts" not in raw_title.lower():
        candidate = f"{raw_title} #Shorts"
        title = candidate if len(candidate) <= 100 else raw_title[:100]
    else:
        title = raw_title[:100]

    description = (yt.get("description") or threads_caption).strip()
    if "#shorts" not in description.lower():
        description = f"{description}\n\n#Shorts".strip()

    tags = yt.get("tags")
    if not tags:
        hashtags = re.findall(r"#([A-Za-z0-9_]+)", description)
        tags = list(dict.fromkeys(hashtags + ["Shorts", "MinimalistHome", "RumahRapi"]))

    category_id = str(yt.get("category_id") or "26")  # 26 = Howto & Style
    made_for_kids = bool(yt.get("made_for_kids", False))
    effective_privacy = yt.get("privacy_status") or privacy

    status_block: dict = {
        "privacyStatus": effective_privacy,
        "selfDeclaredMadeForKids": made_for_kids,
    }
    if publish_at:
        status_block["privacyStatus"] = "private"
        status_block["publishAt"] = publish_at

    return {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags,
            "categoryId": category_id,
            "defaultLanguage": yt.get("language", "id"),
            "defaultAudioLanguage": yt.get("audio_language", "id"),
        },
        "status": status_block,
    }


def upload_video(
    spec_path: Path,
    video_path: Path,
    privacy: str,
    publish_at: str | None,
    token_path: Path,
    client_secret_path: Path,
    dry_run: bool,
) -> dict | None:
    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    metadata = build_metadata(spec, privacy=privacy, publish_at=publish_at)

    if not video_path.exists():
        raise FileNotFoundError(f"File video tidak ditemukan: {video_path}")
    file_size = video_path.stat().st_size

    print(f"[youtube] Video file : {video_path} ({file_size:,} bytes)")
    print(f"[youtube] Title      : {metadata['snippet']['title']}")
    print(f"[youtube] Privacy    : {metadata['status']['privacyStatus']}")
    print(f"[youtube] Tags       : {', '.join(metadata['snippet']['tags'])}")

    if dry_run:
        print("[youtube] DRY RUN OK. Metadata siap kirim:")
        print(json.dumps(metadata, indent=2, ensure_ascii=False))
        return None

    access_token = load_and_refresh_token(token_path, client_secret_path)

    # 1. Initiate resumable upload session
    init_url = f"{YT_UPLOAD_URL}?uploadType=resumable&part=snippet,status"
    meta_bytes = json.dumps(metadata).encode("utf-8")
    init_req = urllib.request.Request(
        init_url,
        data=meta_bytes,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(file_size),
            "X-Upload-Content-Type": "video/mp4",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(init_req, timeout=30) as resp:
            upload_session_url = resp.headers.get("Location")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Gagal memulai sesi upload (HTTP {e.code}): {_read_error(e)}") from e

    if not upload_session_url:
        raise RuntimeError("Header Location tidak ditemukan dari YouTube resumable upload init.")

    # 2. Upload MP4 bytes
    print("[youtube] Mengunggah video ke YouTube...")
    video_bytes = video_path.read_bytes()
    put_req = urllib.request.Request(
        upload_session_url,
        data=video_bytes,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "video/mp4",
            "Content-Length": str(file_size),
        },
        method="PUT",
    )
    try:
        with urllib.request.urlopen(put_req, timeout=300) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Gagal mengunggah file video (HTTP {e.code}): {_read_error(e)}") from e

    video_id = result["id"]
    print(f"[youtube] UPLOADED! Video ID: {video_id}")
    print(f"[youtube] Shorts URL : https://www.youtube.com/shorts/{video_id}")
    print(f"[youtube] Studio URL : https://studio.youtube.com/video/{video_id}/edit")
    return result


def main() -> None:
    default_cfg = Path.home() / ".config" / "youtube"
    parser = argparse.ArgumentParser(description="Upload rendered Shorts MP4 to YouTube via Data API v3")
    parser.add_argument("--spec", type=Path, default=Path("spec.yaml"))
    parser.add_argument("--video", type=Path, required=True, help="Path to local 1080p MP4 file")
    parser.add_argument("--privacy", choices=["private", "unlisted", "public"], default="private")
    parser.add_argument("--publish-at", default=None, help="Optional ISO-8601 UTC publish time (sets privacy=private)")
    parser.add_argument("--token-file", type=Path, default=default_cfg / "token.json")
    parser.add_argument("--client-secret", type=Path, default=default_cfg / "client_secret.json")
    parser.add_argument("--dry-run", action="store_true", help="Validate metadata without uploading")
    args = parser.parse_args()

    upload_video(
        spec_path=args.spec,
        video_path=args.video,
        privacy=args.privacy,
        publish_at=args.publish_at,
        token_path=args.token_file,
        client_secret_path=args.client_secret,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()
