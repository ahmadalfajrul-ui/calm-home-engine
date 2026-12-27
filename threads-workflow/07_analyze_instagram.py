#!/usr/bin/env python3
"""
Step 07 — Instagram Graph API v22.0 Account & Business Discovery Analyzer

Menganalisis akun Instagram Professional (Business/Creator):
  - Jika --target-username kosong atau sama dengan akun pemilik token:
    tarik profil, daftar media (Reels/Feed/Carousel), per-post insights
    (views, reach, saved, shares, likes, comments, total_interactions),
    serta account insights 30 hari terakhir.
  - Jika --target-username berbeda dari akun pemilik token:
    gunakan Meta Instagram Business Discovery API untuk menarik profil,
    bio, website, jumlah followers, dan media publik akun target.

Environment variables:
  INSTAGRAM_ACCESS_TOKEN  (wajib)
  INSTAGRAM_USER_ID       (wajib)
  INSTAGRAM_GRAPH_BASE    (opsional; auto-deteksi graph.facebook.com/v22.0 vs graph.instagram.com/v22.0)

Contoh penggunaan:
  python3 07_analyze_instagram.py --target-username rumahseorangistri --limit 50 --days 30 --out output/ig_analytics
"""

from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import json
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

FB_GRAPH_BASE = "https://graph.facebook.com/v22.0"
IG_GRAPH_BASE = "https://graph.instagram.com/v22.0"

HASHTAG_PATTERN = re.compile(r"#[\w\u00C0-\u024F]+")
URL_PATTERN = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
CTA_PATTERN = re.compile(
    r"\b(link|bio|klik|shopee|tokopedia|checkout|spill|komen|comment|dm|save|simpan|share|follow|gratis|promo|diskon|keranjang|cek)\b",
    re.IGNORECASE,
)


class InstagramAPIError(RuntimeError):
    def __init__(self, status: int, message: str, payload: dict[str, Any] | None = None):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status
        self.payload = payload or {}


class InstagramClient:
    def __init__(self, token: str, base_url: str, timeout: int = 30):
        self.token = token
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        query = {k: str(v) for k, v in (params or {}).items() if v is not None}
        url = f"{self.base_url}/{path.lstrip('/')}"
        if query:
            url = f"{url}?{urllib.parse.urlencode(query)}"
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
            "User-Agent": "calm-home-engine-ig-analyzer/1.0",
        }
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body_text = ""
            try:
                body_text = exc.read().decode("utf-8", errors="replace")
                payload = json.loads(body_text)
            except Exception:
                payload = {"raw": body_text[:400]}
            err_msg = payload.get("error", {}).get("message") if isinstance(payload, dict) else None
            raise InstagramAPIError(exc.code, err_msg or str(exc.reason), payload) from None
        except urllib.error.URLError as exc:
            safe_reason = re.sub(r"access_token=[^&\s]+", "access_token=***", str(exc.reason))
            raise InstagramAPIError(0, f"Network error: {safe_reason}") from None


def detect_client_and_profile(token: str, user_id: str, explicit_base: str | None) -> tuple[InstagramClient, dict[str, Any]]:
    candidates: list[str] = []
    if explicit_base:
        candidates.append(explicit_base.rstrip("/"))
    elif token.startswith("IG"):
        candidates.extend([IG_GRAPH_BASE, FB_GRAPH_BASE])
    else:
        candidates.extend([FB_GRAPH_BASE, IG_GRAPH_BASE])

    profile_fields_options = [
        "id,username,name,biography,website,followers_count,follows_count,media_count",
        "id,username,name,biography,followers_count,follows_count,media_count",
        "id,username,name,account_type,media_count",
        "id,username",
    ]
    last_exc: Exception | None = None
    for base in candidates:
        client = InstagramClient(token=token, base_url=base)
        for target in (user_id, "me"):
            for fields in profile_fields_options:
                try:
                    prof = client.get(target, {"fields": fields})
                    if prof.get("id") or prof.get("username"):
                        return client, prof
                except InstagramAPIError as exc:
                    last_exc = exc
                    # Jika host salah / token tidak valid di host ini, langsung coba host berikutnya
                    if "cannot parse access token" in str(exc).lower() or "invalid oauth" in str(exc).lower():
                        break
    assert last_exc is not None
    raise last_exc


def fetch_own_media(client: InstagramClient, user_id: str, limit: int) -> list[dict[str, Any]]:
    media_items: list[dict[str, Any]] = []
    fields = "id,caption,media_type,media_product_type,permalink,timestamp,like_count,comments_count"
    fallback_fields = "id,caption,media_type,permalink,timestamp,like_count,comments_count"
    after: str | None = None

    while len(media_items) < limit:
        page_size = min(50, limit - len(media_items))
        params: dict[str, Any] = {"fields": fields, "limit": page_size}
        if after:
            params["after"] = after
        try:
            res = client.get(f"{user_id}/media", params)
        except InstagramAPIError:
            if fields != fallback_fields:
                fields = fallback_fields
                continue
            raise
        batch = res.get("data") or []
        if not batch:
            break
        media_items.extend(batch)
        cursors = (res.get("paging") or {}).get("cursors") or {}
        next_cursor = cursors.get("after")
        if not next_cursor or not (res.get("paging") or {}).get("next"):
            break
        after = next_cursor
        time.sleep(0.15)

    return media_items[:limit]


def parse_ig_insight_data(items: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for item in items:
        name = item.get("name")
        if not name:
            continue
        if isinstance(item.get("total_value"), dict) and "value" in item["total_value"]:
            out[name] = item["total_value"]["value"]
        elif isinstance(item.get("values"), list) and item["values"]:
            vals = item["values"]
            if len(vals) == 1 and "end_time" not in vals[0]:
                out[name] = vals[0].get("value", 0)
            else:
                numeric = [v.get("value", 0) for v in vals if isinstance(v.get("value"), (int, float))]
                out[name] = {"total": sum(numeric), "series": vals}
    return out


def fetch_media_insights(client: InstagramClient, media_id: str, is_reel: bool) -> tuple[dict[str, Any], str | None]:
    metric_sets = []
    if is_reel:
        metric_sets.append("views,reach,saved,shares,likes,comments,total_interactions,ig_reels_avg_watch_time")
    metric_sets.extend(
        [
            "views,reach,saved,shares,likes,comments,total_interactions",
            "views,reach,saved,shares,likes,comments",
            "reach,saved,likes,comments",
        ]
    )
    last_err: str | None = None
    for metrics in metric_sets:
        try:
            res = client.get(f"{media_id}/insights", {"metric": metrics})
            parsed = parse_ig_insight_data(res.get("data") or [])
            return parsed, None
        except InstagramAPIError as exc:
            last_err = str(exc)
            if exc.status in (401, 403):
                return {}, last_err
    return {}, last_err


def fetch_account_insights(client: InstagramClient, user_id: str, days: int) -> dict[str, Any]:
    now = int(time.time())
    since = now - days * 86400
    result: dict[str, Any] = {"days": days, "since": since, "until": now, "metrics": {}, "errors": []}

    # Metric total_value (Instagram Graph API v22.0+)
    for metric in ("views", "reach", "accounts_engaged", "total_interactions", "profile_views", "website_clicks"):
        try:
            res = client.get(
                f"{user_id}/insights",
                {
                    "metric": metric,
                    "period": "day",
                    "metric_type": "total_value",
                    "since": since,
                    "until": now,
                },
            )
            result["metrics"].update(parse_ig_insight_data(res.get("data") or []))
        except InstagramAPIError as exc:
            # Fallback time_series untuk reach jika total_value ditolak
            if metric == "reach":
                try:
                    res = client.get(
                        f"{user_id}/insights",
                        {"metric": "reach", "period": "day", "since": since, "until": now},
                    )
                    result["metrics"].update(parse_ig_insight_data(res.get("data") or []))
                    continue
                except InstagramAPIError:
                    pass
            result["errors"].append(f"{metric}: {exc}")

    return result


def fetch_business_discovery(
    client: InstagramClient, own_user_id: str, target_username: str, limit: int
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    uname = target_username.lstrip("@").strip()
    media_fields = "id,caption,media_type,media_product_type,permalink,timestamp,like_count,comments_count"
    fallback_media_fields = "id,caption,media_type,permalink,timestamp,like_count,comments_count"

    posts: list[dict[str, Any]] = []
    profile: dict[str, Any] = {}
    after: str | None = None

    while len(posts) < limit:
        page_size = min(25, limit - len(posts))
        media_edge = f"media.limit({page_size})"
        if after:
            media_edge = f"media.after({after}).limit({page_size})"

        field_expr = (
            f"business_discovery.username({uname})"
            f"{{id,username,name,biography,website,followers_count,follows_count,media_count,"
            f"{media_edge}{{{media_fields}}}}}"
        )
        try:
            res = client.get(own_user_id, {"fields": field_expr})
        except InstagramAPIError:
            if media_fields != fallback_media_fields:
                media_fields = fallback_media_fields
                continue
            raise

        bd = res.get("business_discovery") or {}
        if not profile:
            profile = {k: v for k, v in bd.items() if k != "media"}
        media_block = bd.get("media") or {}
        batch = media_block.get("data") or []
        if not batch:
            break
        posts.extend(batch)
        cursors = (media_block.get("paging") or {}).get("cursors") or {}
        after = cursors.get("after")
        if not after or not (media_block.get("paging") or {}).get("next"):
            break
        time.sleep(0.15)

    return profile, posts[:limit]


def parse_timestamp(ts: str | None, tz: dt.timezone) -> dt.datetime | None:
    if not ts:
        return None
    normalized = ts.replace("Z", "+00:00")
    if re.search(r"[+-]\d{4}$", normalized):
        normalized = normalized[:-2] + ":" + normalized[-2:]
    try:
        return dt.datetime.fromisoformat(normalized).astimezone(tz)
    except ValueError:
        return None


def safe_mean(nums: list[float]) -> float:
    return round(statistics.mean(nums), 2) if nums else 0.0


def safe_median(nums: list[float]) -> float:
    return round(statistics.median(nums), 2) if nums else 0.0


def short_hook(text: str, max_len: int = 75) -> str:
    cleaned = (text or "").strip()
    if not cleaned:
        return "(tanpa caption)"
    first_line = cleaned.splitlines()[0]
    first_line = re.sub(r"\s+", " ", first_line)
    return first_line if len(first_line) <= max_len else first_line[: max_len - 1] + "…"


def classify_format(post: dict[str, Any]) -> str:
    mpt = (post.get("media_product_type") or "").upper()
    mt = (post.get("media_type") or "").upper()
    if mpt == "REELS":
        return "REELS"
    if mt == "CAROUSEL_ALBUM":
        return "CAROUSEL"
    if mt == "VIDEO":
        return "VIDEO"
    if mt == "IMAGE":
        return "IMAGE"
    return mt or mpt or "UNKNOWN"


def build_analysis(
    mode: str,
    graph_base: str,
    own_profile: dict[str, Any],
    profile: dict[str, Any],
    posts: list[dict[str, Any]],
    account_insights: dict[str, Any] | None,
    tz_offset: int,
    insights_error: str | None,
) -> dict[str, Any]:
    tz = dt.timezone(dt.timedelta(hours=tz_offset))
    tz_label = f"UTC{tz_offset:+d}"
    followers = int(profile.get("followers_count") or 0)

    total_likes = sum(p["likes"] for p in posts)
    total_comments = sum(p["comments"] for p in posts)
    total_views = sum(p["views"] for p in posts)
    total_reach = sum(p["reach"] for p in posts)
    total_saved = sum(p["saved"] for p in posts)
    total_shares = sum(p["shares"] for p in posts)
    has_private_insights = any(p.get("insights_ok") for p in posts)

    # Breakdown by format
    by_format_raw: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    by_hour_raw: dict[int, list[dict[str, Any]]] = collections.defaultdict(list)
    by_day_raw: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    timestamps: list[dt.datetime] = []
    days_counter: collections.Counter[str] = collections.Counter()
    hashtag_counter: collections.Counter[str] = collections.Counter()
    hashtag_counts_per_post: list[int] = []
    prefix_counter: collections.Counter[str] = collections.Counter()

    for p in posts:
        fmt = p["format"]
        by_format_raw[fmt].append(p)
        dt_obj = parse_timestamp(p.get("timestamp"), tz)
        if dt_obj:
            timestamps.append(dt_obj)
            days_counter[dt_obj.strftime("%Y-%m-%d")] += 1
            by_hour_raw[dt_obj.hour].append(p)
            by_day_raw[dt_obj.strftime("%A")].append(p)

        cap = (p.get("caption") or "").strip()
        tags = [t.lower() for t in HASHTAG_PATTERN.findall(cap)]
        hashtag_counts_per_post.append(len(tags))
        for t in tags:
            hashtag_counter[t] += 1

        words = re.findall(r"[a-zA-Z0-9\u00C0-\u024F]+", cap.lower())
        if len(words) >= 3:
            prefix_counter[" ".join(words[:4])] += 1

    timestamps.sort()
    gaps_hours: list[float] = []
    for a, b in zip(timestamps, timestamps[1:]):
        gaps_hours.append((b - a).total_seconds() / 3600.0)

    span_days = max(1.0, (timestamps[-1] - timestamps[0]).total_seconds() / 86400.0) if len(timestamps) >= 2 else 1.0
    posts_per_week = round((len(posts) / span_days) * 7.0, 2) if posts else 0.0

    def summarize_group(items: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "count": len(items),
            "avg_likes": safe_mean([x["likes"] for x in items]),
            "median_likes": safe_median([x["likes"] for x in items]),
            "avg_comments": safe_mean([x["comments"] for x in items]),
            "avg_views": safe_mean([x["views"] for x in items]) if has_private_insights else None,
            "avg_saved": safe_mean([x["saved"] for x in items]) if has_private_insights else None,
            "avg_shares": safe_mean([x["shares"] for x in items]) if has_private_insights else None,
            "avg_er_followers_pct": safe_mean([x["er_followers_pct"] for x in items]),
        }

    by_format = {
        k: summarize_group(v)
        for k, v in sorted(by_format_raw.items(), key=lambda kv: -len(kv[1]))
    }
    by_hour = [
        {"hour": h, **summarize_group(v)}
        for h, v in sorted(by_hour_raw.items())
    ]
    by_day = [
        {"day": d, **summarize_group(v)}
        for d, v in by_day_raw.items()
    ]

    # Signals
    def compare_flag(pred) -> dict[str, Any]:
        yes = [p for p in posts if pred(p)]
        no = [p for p in posts if not pred(p)]
        return {
            "with_count": len(yes),
            "with_avg_eng": safe_mean([x["public_engagement"] for x in yes]),
            "with_avg_views": safe_mean([x["views"] for x in yes]) if has_private_insights else None,
            "without_count": len(no),
            "without_avg_eng": safe_mean([x["public_engagement"] for x in no]),
            "without_avg_views": safe_mean([x["views"] for x in no]) if has_private_insights else None,
        }

    signals = {
        "has_question": compare_flag(lambda p: "?" in (p.get("caption") or "")),
        "has_cta": compare_flag(lambda p: bool(CTA_PATTERN.search(p.get("caption") or ""))),
        "has_hashtag": compare_flag(lambda p: bool(HASHTAG_PATTERN.search(p.get("caption") or ""))),
    }

    # Trend (older half vs newer half)
    trend: dict[str, Any] = {}
    if len(posts) >= 6:
        ordered = sorted(posts, key=lambda x: x.get("timestamp") or "")
        mid = len(ordered) // 2
        older, newer = ordered[:mid], ordered[mid:]
        old_eng = safe_mean([x["public_engagement"] for x in older])
        new_eng = safe_mean([x["public_engagement"] for x in newer])
        delta_pct = round(((new_eng - old_eng) / old_eng) * 100, 1) if old_eng > 0 else 0.0
        trend = {
            "older_count": len(older),
            "newer_count": len(newer),
            "older_avg_eng": old_eng,
            "newer_avg_eng": new_eng,
            "eng_change_pct": delta_pct,
        }
        if has_private_insights:
            old_v = safe_mean([x["views"] for x in older])
            new_v = safe_mean([x["views"] for x in newer])
            trend["older_avg_views"] = old_v
            trend["newer_avg_views"] = new_v
            trend["views_change_pct"] = round(((new_v - old_v) / old_v) * 100, 1) if old_v > 0 else 0.0

    sort_key = (
        (lambda x: (x["views"], x["public_engagement"]))
        if has_private_insights
        else (lambda x: (x["public_engagement"], x["comments"]))
    )
    top_posts = sorted(posts, key=sort_key, reverse=True)[:10]
    bottom_posts = sorted(posts, key=sort_key)[:5]

    return {
        "generated_at": dt.datetime.now(tz).isoformat(),
        "timezone": tz_label,
        "mode": mode,
        "graph_base": graph_base,
        "authenticated_account": {
            "id": own_profile.get("id"),
            "username": own_profile.get("username"),
        },
        "profile": profile,
        "has_private_insights": has_private_insights,
        "insights_error": insights_error,
        "account_insights": account_insights,
        "overview": {
            "sample_posts": len(posts),
            "followers_count": followers,
            "follows_count": int(profile.get("follows_count") or 0),
            "total_media_count": int(profile.get("media_count") or len(posts)),
            "total_likes": total_likes,
            "total_comments": total_comments,
            "avg_likes": safe_mean([p["likes"] for p in posts]),
            "median_likes": safe_median([p["likes"] for p in posts]),
            "avg_comments": safe_mean([p["comments"] for p in posts]),
            "median_comments": safe_median([p["comments"] for p in posts]),
            "avg_public_eng": safe_mean([p["public_engagement"] for p in posts]),
            "avg_er_followers_pct": safe_mean([p["er_followers_pct"] for p in posts]),
            "comment_to_like_ratio_pct": round((total_comments / total_likes) * 100, 2) if total_likes > 0 else 0.0,
            "total_views": total_views if has_private_insights else None,
            "avg_views": safe_mean([p["views"] for p in posts]) if has_private_insights else None,
            "median_views": safe_median([p["views"] for p in posts]) if has_private_insights else None,
            "total_reach": total_reach if has_private_insights else None,
            "total_saved": total_saved if has_private_insights else None,
            "total_shares": total_shares if has_private_insights else None,
        },
        "cadence": {
            "date_range_start": timestamps[0].strftime("%Y-%m-%d") if timestamps else None,
            "date_range_end": timestamps[-1].strftime("%Y-%m-%d") if timestamps else None,
            "active_days": len(days_counter),
            "posts_per_week": posts_per_week,
            "median_gap_hours": safe_median(gaps_hours),
            "avg_hashtags_per_post": safe_mean(hashtag_counts_per_post),
            "top_hashtags": hashtag_counter.most_common(12),
            "repeated_openings": [(k, v) for k, v in prefix_counter.most_common(5) if v >= 2],
        },
        "by_format": by_format,
        "by_hour": by_hour,
        "by_day": by_day,
        "signals": signals,
        "trend": trend,
        "top_posts": top_posts,
        "bottom_posts": bottom_posts,
    }


def render_markdown(analysis: dict[str, Any], tz_offset: int) -> str:
    tz = dt.timezone(dt.timedelta(hours=tz_offset))
    prof = analysis["profile"]
    ov = analysis["overview"]
    cad = analysis["cadence"]
    has_priv = analysis["has_private_insights"]

    lines: list[str] = []
    lines.append(f"# Laporan Analisis Akun Instagram — @{prof.get('username', 'unknown')}")
    lines.append(f"- **Waktu Analisis**: {analysis['generated_at']} ({analysis['timezone']})")
    lines.append(f"- **Mode API**: `{analysis['mode']}` (`{analysis['graph_base']}`)")
    if prof.get("name"):
        lines.append(f"- **Nama Profil**: {prof['name']}")
    if prof.get("biography"):
        bio = prof["biography"].replace("\n", " | ")
        lines.append(f"- **Bio**: {bio}")
    if prof.get("website"):
        lines.append(f"- **Link Bio**: {prof['website']}")
    lines.append(
        f"- **Followers / Following / Total Post**: **{ov['followers_count']:,}** / "
        f"{ov['follows_count']:,} / {ov['total_media_count']:,}"
    )
    lines.append(
        f"- **Sampel Dianalisis**: {ov['sample_posts']} postingan terbaru "
        f"({cad['date_range_start'] or '-'} s.d. {cad['date_range_end'] or '-'})"
    )
    lines.append("")

    if analysis.get("insights_error"):
        lines.append(f"> **Catatan Insights**: `{analysis['insights_error']}`")
        lines.append("")

    # Account insights if owned
    acc = (analysis.get("account_insights") or {}).get("metrics") or {}
    if acc:
        lines.append(f"## 1. Account Insights ({analysis['account_insights']['days']} Hari Terakhir)")
        lines.append("| Metrik | Nilai |")
        lines.append("| --- | ---: |")
        for k, v in acc.items():
            val = v["total"] if isinstance(v, dict) else v
            lines.append(f"| `{k}` | {val:,} |")
        lines.append("")

    lines.append("## 2. Ringkasan Performa Konten")
    lines.append("| Metrik | Nilai |")
    lines.append("| --- | ---: |")
    lines.append(f"| Rata-rata Likes / Post | {ov['avg_likes']:,.1f} (median {ov['median_likes']:,.1f}) |")
    lines.append(f"| Rata-rata Comments / Post | {ov['avg_comments']:,.1f} (median {ov['median_comments']:,.1f}) |")
    lines.append(f"| Rasio Comment / Like | {ov['comment_to_like_ratio_pct']:.2f}% |")
    lines.append(f"| Rata-rata Engagement Rate (vs Followers) | {ov['avg_er_followers_pct']:.2f}% |")
    if has_priv:
        lines.append(f"| Total / Rata-rata / Median Views | {ov['total_views']:,} / {ov['avg_views']:,.1f} / {ov['median_views']:,.1f} |")
        lines.append(f"| Total Reach / Saved / Shares | {ov['total_reach']:,} / {ov['total_saved']:,} / {ov['total_shares']:,} |")
    lines.append("")

    # Cadence & style
    lines.append("## 3. Pola Posting & Strategi Caption")
    lines.append(f"- **Frekuensi**: ~**{cad['posts_per_week']} post/minggu** (median jeda **{cad['median_gap_hours']} jam**)")
    lines.append(f"- **Rata-rata hashtag per post**: {cad['avg_hashtags_per_post']}")
    if cad["top_hashtags"]:
        top_tags = ", ".join(f"`{t}` ({c}×)" for t, c in cad["top_hashtags"][:10])
        lines.append(f"- **Top Hashtags**: {top_tags}")
    if cad["repeated_openings"]:
        rep = ", ".join(f'"{k}" ({v}×)' for k, v in cad["repeated_openings"])
        lines.append(f"- **Pembuka caption berulang**: {rep}")
    lines.append("")

    # Trend
    trend = analysis.get("trend") or {}
    if trend:
        lines.append("## 4. Tren Performa (Paruh Lama vs Paruh Terbaru)")
        lines.append(
            f"- Engagement publik (Likes+Comments): **{trend['older_avg_eng']:,.1f}** → "
            f"**{trend['newer_avg_eng']:,.1f}** ({trend['eng_change_pct']:+.1f}%)"
        )
        if "older_avg_views" in trend:
            lines.append(
                f"- Views: **{trend['older_avg_views']:,.1f}** → "
                f"**{trend['newer_avg_views']:,.1f}** ({trend['views_change_pct']:+.1f}%)"
            )
        lines.append("")

    # Format
    if analysis["by_format"]:
        lines.append("## 5. Performa per Format Konten")
        if has_priv:
            lines.append("| Format | Jumlah | Avg Views | Avg Likes | Avg Comments | Avg Saved | Avg Shares | Avg ER% |")
            lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
            for fmt, s in analysis["by_format"].items():
                lines.append(
                    f"| `{fmt}` | {s['count']} | {s['avg_views']:,.1f} | {s['avg_likes']:,.1f} | "
                    f"{s['avg_comments']:,.1f} | {s['avg_saved']:,.1f} | {s['avg_shares']:,.1f} | {s['avg_er_followers_pct']:.2f}% |"
                )
        else:
            lines.append("| Format | Jumlah | Avg Likes | Median Likes | Avg Comments | Avg ER (vs Followers) |")
            lines.append("| --- | ---: | ---: | ---: | ---: | ---: |")
            for fmt, s in analysis["by_format"].items():
                lines.append(
                    f"| `{fmt}` | {s['count']} | {s['avg_likes']:,.1f} | {s['median_likes']:,.1f} | "
                    f"{s['avg_comments']:,.1f} | {s['avg_er_followers_pct']:.2f}% |"
                )
        lines.append("")

    # Signals
    lines.append("## 6. Pengaruh Elemen Caption")
    lines.append("| Elemen | Dengan (n) | Avg Likes+Comments (Dengan) | Tanpa (n) | Avg Likes+Comments (Tanpa) |")
    lines.append("| --- | ---: | ---: | ---: | ---: |")
    labels = {
        "has_question": "Ada Pertanyaan (`?`)",
        "has_cta": "Ada CTA (link/bio/komen/save/spill)",
        "has_hashtag": "Ada Hashtag (`#`)",
    }
    for k, lbl in labels.items():
        s = analysis["signals"][k]
        lines.append(
            f"| {lbl} | {s['with_count']} | {s['with_avg_eng']:,.1f} | "
            f"{s['without_count']} | {s['without_avg_eng']:,.1f} |"
        )
    lines.append("")

    # Best hours & days
    if analysis["by_hour"]:
        lines.append(f"## 7. Jam Tayang Terbaik ({analysis['timezone']})")
        lines.append("| Jam | Jumlah Post | Avg Likes | Avg Comments | Avg ER% |")
        lines.append("| --- | ---: | ---: | ---: | ---: |")
        for row in sorted(analysis["by_hour"], key=lambda r: -(r["avg_likes"] + r["avg_comments"]))[:8]:
            lines.append(
                f"| {row['hour']:02d}:00 | {row['count']} | {row['avg_likes']:,.1f} | "
                f"{row['avg_comments']:,.1f} | {row['avg_er_followers_pct']:.2f}% |"
            )
        lines.append("")

    # Top posts
    def post_table(title: str, items: list[dict[str, Any]]) -> None:
        if not items:
            return
        lines.append(f"## {title}")
        if has_priv:
            lines.append(f"| Waktu ({analysis['timezone']}) | Format | Views | Likes | Comments | Saved | Shares | Hook Caption |")
            lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |")
            for p in items:
                d = parse_timestamp(p.get("timestamp"), tz)
                t_str = d.strftime("%Y-%m-%d %H:%M") if d else "-"
                hook = short_hook(p.get("caption") or "", 60).replace("|", "\\|")
                link = p.get("permalink")
                cell = f"[{hook}]({link})" if link else hook
                lines.append(
                    f"| {t_str} | `{p['format']}` | {p['views']:,} | {p['likes']:,} | "
                    f"{p['comments']:,} | {p['saved']:,} | {p['shares']:,} | {cell} |"
                )
        else:
            lines.append(f"| Waktu ({analysis['timezone']}) | Format | Likes | Comments | ER% | Hook Caption |")
            lines.append("| --- | --- | ---: | ---: | ---: | --- |")
            for p in items:
                d = parse_timestamp(p.get("timestamp"), tz)
                t_str = d.strftime("%Y-%m-%d %H:%M") if d else "-"
                hook = short_hook(p.get("caption") or "", 65).replace("|", "\\|")
                link = p.get("permalink")
                cell = f"[{hook}]({link})" if link else hook
                lines.append(
                    f"| {t_str} | `{p['format']}` | {p['likes']:,} | {p['comments']:,} | "
                    f"{p['er_followers_pct']:.2f}% | {cell} |"
                )
        lines.append("")

    post_table("8. Top Postingan Terbaik", analysis["top_posts"])
    post_table("9. Bottom 5 Postingan Terendah", analysis["bottom_posts"])

    return "\n".join(lines).strip() + "\n"


def write_csv(path: Path, posts: list[dict[str, Any]], tz_offset: int) -> None:
    tz = dt.timezone(dt.timedelta(hours=tz_offset))
    fieldnames = [
        "id",
        "timestamp_local",
        "format",
        "media_type",
        "media_product_type",
        "views",
        "reach",
        "likes",
        "comments",
        "saved",
        "shares",
        "er_followers_pct",
        "char_len",
        "hashtag_count",
        "permalink",
        "caption",
    ]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for p in posts:
            d = parse_timestamp(p.get("timestamp"), tz)
            cap = (p.get("caption") or "").strip()
            writer.writerow(
                {
                    "id": p.get("id", ""),
                    "timestamp_local": d.strftime("%Y-%m-%d %H:%M:%S") if d else "",
                    "format": p.get("format", ""),
                    "media_type": p.get("media_type", ""),
                    "media_product_type": p.get("media_product_type", ""),
                    "views": p.get("views", 0),
                    "reach": p.get("reach", 0),
                    "likes": p.get("likes", 0),
                    "comments": p.get("comments", 0),
                    "saved": p.get("saved", 0),
                    "shares": p.get("shares", 0),
                    "er_followers_pct": p.get("er_followers_pct", 0.0),
                    "char_len": len(cap),
                    "hashtag_count": len(HASHTAG_PATTERN.findall(cap)),
                    "permalink": p.get("permalink", ""),
                    "caption": cap.replace("\n", " "),
                }
            )


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze Instagram account via Meta Instagram Graph API v22.0")
    parser.add_argument(
        "--target-username",
        default="",
        help="Username Instagram target (kosongkan untuk akun pemilik token; jika beda, pakai Business Discovery)",
    )
    parser.add_argument("--limit", type=int, default=50, help="Jumlah postingan terbaru yang dianalisis (default: 50)")
    parser.add_argument("--days", type=int, default=30, help="Rentang hari account insights untuk akun sendiri (default: 30)")
    parser.add_argument("--tz-offset", type=int, default=7, help="Offset zona waktu dalam jam dari UTC (default: 7 / WIB)")
    parser.add_argument("--out", type=Path, default=Path("output/ig_analytics"), help="Folder output laporan")
    args = parser.parse_args()

    token = os.environ.get("INSTAGRAM_ACCESS_TOKEN", "").strip()
    user_id = os.environ.get("INSTAGRAM_USER_ID", "").strip()
    explicit_base = os.environ.get("INSTAGRAM_GRAPH_BASE", "").strip() or None

    if not token:
        print("ERROR: Env INSTAGRAM_ACCESS_TOKEN belum diset.", file=sys.stderr)
        sys.exit(1)
    if not user_id:
        print("ERROR: Env INSTAGRAM_USER_ID belum diset.", file=sys.stderr)
        sys.exit(1)

    print("[ig-analytics] Mendeteksi host Graph API & profil pemilik token...", file=sys.stderr)
    client, own_profile = detect_client_and_profile(token, user_id, explicit_base)
    own_uid = str(own_profile.get("id") or user_id)
    own_username = (own_profile.get("username") or "").strip().lower()
    target = args.target_username.lstrip("@").strip().lower()
    print(f"[ig-analytics] Terhubung ke @{own_username or '?'} (id={own_uid}) via {client.base_url}", file=sys.stderr)

    insights_error: str | None = None
    account_insights: dict[str, Any] | None = None

    if not target or target == own_username:
        mode = "owned_account"
        profile = own_profile
        print(f"[ig-analytics] Mode: Akun Sendiri (@{own_username}). Mengambil hingga {args.limit} media...", file=sys.stderr)
        raw_posts = fetch_own_media(client, own_uid, limit=args.limit)
        followers = int(profile.get("followers_count") or 0)

        enriched: list[dict[str, Any]] = []
        perm_error: str | None = None
        for idx, p in enumerate(raw_posts, start=1):
            item = dict(p)
            fmt = classify_format(p)
            item["format"] = fmt
            likes = int(p.get("like_count") or 0)
            comments = int(p.get("comments_count") or 0)
            item["likes"] = likes
            item["comments"] = comments
            item["public_engagement"] = likes + comments
            item["er_followers_pct"] = round(((likes + comments) / followers) * 100, 2) if followers > 0 else 0.0
            item["views"] = 0
            item["reach"] = 0
            item["saved"] = 0
            item["shares"] = 0
            item["insights_ok"] = False

            if not perm_error:
                ins, err = fetch_media_insights(client, str(p["id"]), is_reel=(fmt == "REELS"))
                if err and ("permission" in err.lower() or "403" in err or "401" in err):
                    perm_error = err
                    insights_error = err
                elif ins:
                    item["insights_ok"] = True
                    item["raw_insights"] = ins
                    item["views"] = int(ins.get("views", 0) or 0)
                    item["reach"] = int(ins.get("reach", 0) or 0)
                    item["saved"] = int(ins.get("saved", 0) or 0)
                    item["shares"] = int(ins.get("shares", 0) or 0)
                    if "likes" in ins and not likes:
                        item["likes"] = int(ins["likes"] or 0)
                    if "comments" in ins and not comments:
                        item["comments"] = int(ins["comments"] or 0)
                    item["public_engagement"] = item["likes"] + item["comments"]
                    if followers > 0:
                        item["er_followers_pct"] = round((item["public_engagement"] / followers) * 100, 2)

            enriched.append(item)
            if idx % 15 == 0:
                print(f"[ig-analytics] Progres media insights: {idx}/{len(raw_posts)}", file=sys.stderr)
            time.sleep(0.08)

        print(f"[ig-analytics] Mengambil account insights ({args.days} hari terakhir)...", file=sys.stderr)
        account_insights = fetch_account_insights(client, own_uid, days=args.days)
    else:
        mode = "business_discovery"
        print(f"[ig-analytics] Mode: Business Discovery untuk @{target}...", file=sys.stderr)
        profile, raw_posts = fetch_business_discovery(client, own_uid, target, limit=args.limit)
        followers = int(profile.get("followers_count") or 0)
        enriched = []
        for p in raw_posts:
            item = dict(p)
            item["format"] = classify_format(p)
            likes = int(p.get("like_count") or 0)
            comments = int(p.get("comments_count") or 0)
            item["likes"] = likes
            item["comments"] = comments
            item["public_engagement"] = likes + comments
            item["er_followers_pct"] = round(((likes + comments) / followers) * 100, 2) if followers > 0 else 0.0
            item["views"] = 0
            item["reach"] = 0
            item["saved"] = 0
            item["shares"] = 0
            item["insights_ok"] = False
            enriched.append(item)

    analysis = build_analysis(
        mode=mode,
        graph_base=client.base_url,
        own_profile=own_profile,
        profile=profile,
        posts=enriched,
        account_insights=account_insights,
        tz_offset=args.tz_offset,
        insights_error=insights_error,
    )
    md = render_markdown(analysis, args.tz_offset)

    args.out.mkdir(parents=True, exist_ok=True)
    report_path = args.out / "instagram_report.md"
    json_path = args.out / "instagram_analytics.json"
    csv_path = args.out / "instagram_posts.csv"

    report_path.write_text(md, encoding="utf-8")
    json_path.write_text(
        json.dumps({"analysis": analysis, "posts": enriched}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    write_csv(csv_path, enriched, args.tz_offset)

    print(f"[ig-analytics] Selesai! Laporan disimpan di: {report_path}", file=sys.stderr)
    print(md)


if __name__ == "__main__":
    main()
