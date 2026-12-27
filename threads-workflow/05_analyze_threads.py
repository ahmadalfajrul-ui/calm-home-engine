#!/usr/bin/env python3
"""
Step 05 — Meta Threads Graph API v1.0 Account & Auto-Post Analyzer

Menarik profil, daftar postingan, per-post insights, dan account insights
dari Meta Threads Graph API, lalu menghasilkan audit performa & kesehatan
pola posting otomatis (Markdown report + JSON + CSV).

Environment variables:
  THREADS_ACCESS_TOKEN  (wajib; scope minimal: threads_basic, threads_manage_insights)
  THREADS_USER_ID       (opsional; otomatis diambil dari /v1.0/me jika kosong)

Contoh penggunaan:
  python3 05_analyze_threads.py --limit 100 --days 30 --out output/analytics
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

GRAPH_BASE = "https://graph.threads.net/v1.0"
MIN_INSIGHTS_TS = int(dt.datetime(2024, 4, 13, tzinfo=dt.timezone.utc).timestamp())

FULL_POST_FIELDS = (
    "id,media_product_type,media_type,permalink,username,text,timestamp,"
    "shortcode,is_quote_post,has_replies,topic_tag,link_attachment_url"
)
CORE_POST_FIELDS = "id,media_type,permalink,text,timestamp,is_quote_post"

CTA_PATTERN = re.compile(
    r"\b(link|bio|klik|shopee|tokopedia|checkout|cek\s+keranjang|download|gratis|promo|diskon|dm|komen|comment)\b",
    re.IGNORECASE,
)
URL_PATTERN = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
HASHTAG_PATTERN = re.compile(r"#\w+")


class ThreadsAPIError(RuntimeError):
    def __init__(self, status: int, message: str, payload: dict[str, Any] | None = None):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status
        self.payload = payload or {}


class ThreadsClient:
    def __init__(self, token: str, timeout: int = 30):
        self.token = token
        self.timeout = timeout
        self.use_query_token = False

    def _raw_get(self, path: str, params: dict[str, Any], use_query_token: bool) -> dict[str, Any]:
        query = {k: str(v) for k, v in params.items() if v is not None}
        headers = {"Accept": "application/json", "User-Agent": "calm-home-engine-threads-analyzer/1.0"}
        if use_query_token:
            query["access_token"] = self.token
        else:
            headers["Authorization"] = f"Bearer {self.token}"

        url = f"{GRAPH_BASE}/{path.lstrip('/')}?{urllib.parse.urlencode(query)}"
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
                payload = {"raw": body_text[:300]}
            err_msg = payload.get("error", {}).get("message") if isinstance(payload, dict) else None
            raise ThreadsAPIError(exc.code, err_msg or str(exc.reason), payload) from None
        except urllib.error.URLError as exc:
            safe_reason = re.sub(r"access_token=[^&\s]+", "access_token=***", str(exc.reason))
            raise ThreadsAPIError(0, f"Network error: {safe_reason}") from None

    def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        params = dict(params or {})
        try:
            return self._raw_get(path, params, use_query_token=self.use_query_token)
        except ThreadsAPIError as exc:
            if not self.use_query_token and exc.status in (400, 401):
                # Fallback ke query param jika token proxy/endpoint hanya menerima access_token query
                self.use_query_token = True
                return self._raw_get(path, params, use_query_token=True)
            raise


def fetch_profile(client: ThreadsClient, user_id: str | None = None) -> dict[str, Any]:
    targets = [user_id, "me"] if user_id else ["me"]
    last_exc: Exception | None = None
    for target in targets:
        for fields in ("id,username,name,threads_biography", "id,username"):
            try:
                return client.get(target, {"fields": fields})
            except ThreadsAPIError as exc:
                last_exc = exc
    assert last_exc is not None
    raise last_exc


def fetch_publishing_limit(client: ThreadsClient, user_id: str) -> dict[str, Any]:
    try:
        res = client.get(
            f"{user_id}/threads_publishing_limit",
            {"fields": "quota_usage,config,reply_quota_usage,reply_config"},
        )
        data = res.get("data") or []
        return data[0] if data else {}
    except ThreadsAPIError:
        return {}


def fetch_posts(client: ThreadsClient, user_id: str, limit: int) -> list[dict[str, Any]]:
    posts: list[dict[str, Any]] = []
    fields = FULL_POST_FIELDS
    after: str | None = None

    while len(posts) < limit:
        page_size = min(50, limit - len(posts))
        params: dict[str, Any] = {"fields": fields, "limit": page_size}
        if after:
            params["after"] = after

        try:
            res = client.get(f"{user_id}/threads", params)
        except ThreadsAPIError:
            if fields != CORE_POST_FIELDS:
                fields = CORE_POST_FIELDS
                continue
            raise

        batch = res.get("data") or []
        if not batch:
            break
        posts.extend(batch)

        cursors = (res.get("paging") or {}).get("cursors") or {}
        next_cursor = cursors.get("after")
        if not next_cursor or not (res.get("paging") or {}).get("next"):
            break
        after = next_cursor
        time.sleep(0.15)

    return posts[:limit]


def parse_metric_items(items: list[dict[str, Any]]) -> dict[str, Any]:
    parsed: dict[str, Any] = {}
    for item in items:
        name = item.get("name")
        if not name:
            continue
        if "total_value" in item and isinstance(item["total_value"], dict):
            parsed[name] = item["total_value"].get("value", 0)
        elif "values" in item and isinstance(item["values"], list) and item["values"]:
            values = item["values"]
            if len(values) == 1 and "end_time" not in values[0]:
                parsed[name] = values[0].get("value", 0)
            else:
                parsed[name] = {
                    "total": sum(v.get("value", 0) for v in values if isinstance(v.get("value"), (int, float))),
                    "series": values,
                }
    return parsed


def fetch_post_insights(client: ThreadsClient, post_id: str) -> tuple[dict[str, int], str | None]:
    metric_sets = [
        "views,likes,replies,reposts,quotes,shares",
        "views,likes,replies,reposts,quotes",
    ]
    last_err: str | None = None
    for metrics in metric_sets:
        try:
            res = client.get(f"{post_id}/insights", {"metric": metrics})
            raw = parse_metric_items(res.get("data") or [])
            clean: dict[str, int] = {}
            for key in ("views", "likes", "replies", "reposts", "quotes", "shares"):
                val = raw.get(key, 0)
                if isinstance(val, dict):
                    val = val.get("total", 0)
                clean[key] = int(val or 0)
            return clean, None
        except ThreadsAPIError as exc:
            last_err = str(exc)
            if exc.status in (401, 403):
                return {}, last_err
    return {}, last_err


def fetch_user_insights(client: ThreadsClient, user_id: str, days: int) -> dict[str, Any]:
    now = int(time.time())
    since = max(MIN_INSIGHTS_TS, now - days * 86400)
    result: dict[str, Any] = {"days": days, "since": since, "until": now, "metrics": {}, "errors": []}

    for metric_list in (
        "views,likes,replies,reposts,quotes,clicks",
        "views,likes,replies,reposts,quotes",
    ):
        try:
            res = client.get(
                f"{user_id}/threads_insights",
                {"metric": metric_list, "since": since, "until": now},
            )
            result["metrics"].update(parse_metric_items(res.get("data") or []))
            break
        except ThreadsAPIError as exc:
            result["errors"].append(f"range_insights({metric_list}): {exc}")

    try:
        res = client.get(f"{user_id}/threads_insights", {"metric": "followers_count"})
        result["metrics"].update(parse_metric_items(res.get("data") or []))
    except ThreadsAPIError as exc:
        result["errors"].append(f"followers_count: {exc}")

    demographics: dict[str, Any] = {}
    for breakdown in ("country", "age", "gender"):
        try:
            res = client.get(
                f"{user_id}/threads_insights",
                {"metric": "follower_demographics", "breakdown": breakdown},
            )
            data = res.get("data") or []
            if data:
                demographics[breakdown] = data[0].get("total_value", {}).get("breakdowns", [])
        except ThreadsAPIError:
            # Membutuhkan >= 100 followers; abaikan dengan tenang jika belum memenuhi syarat
            pass
    if demographics:
        result["demographics"] = demographics

    return result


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


def short_hook(text: str, max_len: int = 80) -> str:
    first_line = (text or "").strip().splitlines()[0] if (text or "").strip() else "(tanpa teks)"
    first_line = re.sub(r"\s+", " ", first_line)
    return first_line if len(first_line) <= max_len else first_line[: max_len - 1] + "…"


def build_analysis(
    profile: dict[str, Any],
    enriched_posts: list[dict[str, Any]],
    user_insights: dict[str, Any],
    tz_offset: int,
    insights_permission_error: str | None,
) -> dict[str, Any]:
    tz = dt.timezone(dt.timedelta(hours=tz_offset))
    tz_label = f"UTC{tz_offset:+d}"

    own_posts = [p for p in enriched_posts if p.get("media_type") != "REPOST_FACADE"]
    with_metrics = [p for p in own_posts if p.get("insights_ok")]

    total_views = sum(p["metrics"]["views"] for p in with_metrics)
    total_likes = sum(p["metrics"]["likes"] for p in with_metrics)
    total_replies = sum(p["metrics"]["replies"] for p in with_metrics)
    total_reposts = sum(p["metrics"]["reposts"] for p in with_metrics)
    total_quotes = sum(p["metrics"]["quotes"] for p in with_metrics)
    total_shares = sum(p["metrics"]["shares"] for p in with_metrics)
    total_eng = total_likes + total_replies + total_reposts + total_quotes + total_shares

    views_list = [p["metrics"]["views"] for p in with_metrics]
    er_list = [p["er_pct"] for p in with_metrics if p["metrics"]["views"] > 0]

    # Breakdown by media type
    by_type: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for p in with_metrics:
        by_type[p.get("media_type") or "UNKNOWN"].append(p)
    type_summary = {}
    for mtype, items in sorted(by_type.items(), key=lambda kv: -len(kv[1])):
        type_summary[mtype] = {
            "count": len(items),
            "avg_views": safe_mean([x["metrics"]["views"] for x in items]),
            "median_views": safe_median([x["metrics"]["views"] for x in items]),
            "avg_er_pct": safe_mean([x["er_pct"] for x in items if x["metrics"]["views"] > 0]),
            "avg_replies": safe_mean([x["metrics"]["replies"] for x in items]),
        }

    # Breakdown by local hour & weekday
    by_hour: dict[int, list[dict[str, Any]]] = collections.defaultdict(list)
    by_day: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    timestamps: list[dt.datetime] = []
    minutes_counter: collections.Counter[int] = collections.Counter()
    days_counter: collections.Counter[str] = collections.Counter()

    for p in own_posts:
        parsed_dt = parse_timestamp(p.get("timestamp"), tz)
        if not parsed_dt:
            continue
        timestamps.append(parsed_dt)
        minutes_counter[parsed_dt.minute] += 1
        days_counter[parsed_dt.strftime("%Y-%m-%d")] += 1
        if p.get("insights_ok"):
            by_hour[parsed_dt.hour].append(p)
            by_day[parsed_dt.strftime("%A")].append(p)

    timestamps.sort()
    gaps_min: list[float] = []
    for a, b in zip(timestamps, timestamps[1:]):
        gaps_min.append((b - a).total_seconds() / 60.0)

    burst_count = sum(1 for g in gaps_min if g < 30.0)
    top_minute, top_minute_cnt = minutes_counter.most_common(1)[0] if minutes_counter else (0, 0)
    exact_minute_ratio = round((top_minute_cnt / len(timestamps)) * 100, 1) if timestamps else 0.0

    # Caption length buckets
    buckets: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for p in with_metrics:
        length = len((p.get("text") or "").strip())
        if length == 0:
            key = "0 (tanpa teks)"
        elif length < 80:
            key = "1–79 karakter (pendek)"
        elif length < 200:
            key = "80–199 karakter (sedang)"
        elif length < 350:
            key = "200–349 karakter (panjang)"
        else:
            key = "350–500 karakter (maksimal)"
        buckets[key].append(p)

    length_summary = {
        k: {
            "count": len(v),
            "avg_views": safe_mean([x["metrics"]["views"] for x in v]),
            "avg_er_pct": safe_mean([x["er_pct"] for x in v if x["metrics"]["views"] > 0]),
        }
        for k, v in buckets.items()
    }

    # Content feature comparison (Question, URL/Link, Hashtag, CTA)
    def compare_flag(pred) -> dict[str, Any]:
        yes = [p for p in with_metrics if pred(p)]
        no = [p for p in with_metrics if not pred(p)]
        return {
            "with_count": len(yes),
            "with_avg_views": safe_mean([x["metrics"]["views"] for x in yes]),
            "with_avg_er": safe_mean([x["er_pct"] for x in yes if x["metrics"]["views"] > 0]),
            "without_count": len(no),
            "without_avg_views": safe_mean([x["metrics"]["views"] for x in no]),
            "without_avg_er": safe_mean([x["er_pct"] for x in no if x["metrics"]["views"] > 0]),
        }

    signals = {
        "has_question": compare_flag(lambda p: "?" in (p.get("text") or "")),
        "has_link": compare_flag(
            lambda p: bool(URL_PATTERN.search(p.get("text") or "") or p.get("link_attachment_url"))
        ),
        "has_hashtag": compare_flag(lambda p: bool(HASHTAG_PATTERN.search(p.get("text") or ""))),
        "has_cta": compare_flag(lambda p: bool(CTA_PATTERN.search(p.get("text") or ""))),
    }

    # Repetitive opening hook check (first 4 words normalized)
    prefix_counter: collections.Counter[str] = collections.Counter()
    for p in own_posts:
        words = re.findall(r"[a-zA-Z0-9\u00C0-\u024F]+", (p.get("text") or "").lower())
        if len(words) >= 3:
            prefix_counter[" ".join(words[:4])] += 1
    repeated_openings = [(k, v) for k, v in prefix_counter.most_common(5) if v >= 2]

    # Trend: newer half vs older half
    trend: dict[str, Any] = {}
    if len(with_metrics) >= 6:
        ordered = sorted(with_metrics, key=lambda x: x.get("timestamp") or "")
        mid = len(ordered) // 2
        older, newer = ordered[:mid], ordered[mid:]
        old_v = safe_mean([x["metrics"]["views"] for x in older])
        new_v = safe_mean([x["metrics"]["views"] for x in newer])
        old_er = safe_mean([x["er_pct"] for x in older if x["metrics"]["views"] > 0])
        new_er = safe_mean([x["er_pct"] for x in newer if x["metrics"]["views"] > 0])
        delta_v_pct = round(((new_v - old_v) / old_v) * 100, 1) if old_v > 0 else 0.0
        trend = {
            "older_count": len(older),
            "newer_count": len(newer),
            "older_avg_views": old_v,
            "newer_avg_views": new_v,
            "views_change_pct": delta_v_pct,
            "older_avg_er": old_er,
            "newer_avg_er": new_er,
        }

    # Best hours & days
    hour_summary = [
        {
            "hour": h,
            "count": len(items),
            "avg_views": safe_mean([x["metrics"]["views"] for x in items]),
            "avg_er_pct": safe_mean([x["er_pct"] for x in items if x["metrics"]["views"] > 0]),
        }
        for h, items in sorted(by_hour.items())
    ]
    day_summary = [
        {
            "day": d,
            "count": len(items),
            "avg_views": safe_mean([x["metrics"]["views"] for x in items]),
            "avg_er_pct": safe_mean([x["er_pct"] for x in items if x["metrics"]["views"] > 0]),
        }
        for d, items in by_day.items()
    ]

    top_posts = sorted(with_metrics, key=lambda x: (x["metrics"]["views"], x["engagement"]), reverse=True)[:5]
    bottom_posts = sorted(with_metrics, key=lambda x: (x["metrics"]["views"], x["engagement"]))[:5]

    return {
        "generated_at": dt.datetime.now(tz).isoformat(),
        "timezone": tz_label,
        "profile": profile,
        "insights_permission_error": insights_permission_error,
        "user_insights": user_insights,
        "counts": {
            "fetched_total": len(enriched_posts),
            "own_posts": len(own_posts),
            "reposts_skipped": len(enriched_posts) - len(own_posts),
            "posts_with_insights": len(with_metrics),
        },
        "overview": {
            "total_views": total_views,
            "avg_views": safe_mean(views_list),
            "median_views": safe_median(views_list),
            "total_likes": total_likes,
            "total_replies": total_replies,
            "total_reposts": total_reposts,
            "total_quotes": total_quotes,
            "total_shares": total_shares,
            "total_engagement": total_eng,
            "overall_er_pct": round((total_eng / total_views) * 100, 2) if total_views > 0 else 0.0,
            "avg_post_er_pct": safe_mean(er_list),
            "conversation_rate_pct": round((total_replies / total_views) * 100, 2) if total_views > 0 else 0.0,
        },
        "automation_health": {
            "active_days": len(days_counter),
            "avg_posts_per_active_day": safe_mean(list(days_counter.values())),
            "max_posts_in_a_day": max(days_counter.values()) if days_counter else 0,
            "median_gap_minutes": safe_median(gaps_min),
            "burst_posts_under_30min": burst_count,
            "most_common_minute": top_minute,
            "exact_minute_ratio_pct": exact_minute_ratio,
            "repeated_openings": repeated_openings,
        },
        "by_media_type": type_summary,
        "by_length": length_summary,
        "by_hour": hour_summary,
        "by_day": day_summary,
        "signals": signals,
        "trend": trend,
        "top_posts": top_posts,
        "bottom_posts": bottom_posts,
    }


def render_markdown(analysis: dict[str, Any], tz_offset: int) -> str:
    tz = dt.timezone(dt.timedelta(hours=tz_offset))
    prof = analysis["profile"]
    ov = analysis["overview"]
    cnt = analysis["counts"]
    ah = analysis["automation_health"]
    ui = analysis["user_insights"].get("metrics", {})
    pub_limit = analysis.get("publishing_limit") or {}

    lines: list[str] = []
    lines.append(f"# Laporan Analisis Akun Threads — @{prof.get('username', 'unknown')}")
    lines.append(f"- **Waktu Analisis**: {analysis['generated_at']} ({analysis['timezone']})")
    lines.append(f"- **User ID**: `{prof.get('id', '-')}`")
    if prof.get("threads_biography"):
        bio = prof["threads_biography"].replace("\n", " / ")
        lines.append(f"- **Bio**: {bio}")
    if "followers_count" in ui:
        lines.append(f"- **Followers**: **{ui['followers_count']:,}**")
    if pub_limit:
        q_used = pub_limit.get("quota_usage")
        q_tot = (pub_limit.get("config") or {}).get("quota_total")
        if q_used is not None and q_tot is not None:
            lines.append(f"- **Kuota API Publish 24 Jam**: `{q_used} / {q_tot}`")
    lines.append(
        f"- **Sampel Postingan**: {cnt['own_posts']} postingan asli "
        f"({cnt['posts_with_insights']} dengan data insights, {cnt['reposts_skipped']} repost dilewati)"
    )
    lines.append("")

    if analysis.get("insights_permission_error"):
        lines.append(
            f"> **Catatan Permission**: Gagal mengambil sebagian/seluruh post insights "
            f"(`{analysis['insights_permission_error']}`). Pastikan token memiliki scope `threads_manage_insights`."
        )
        lines.append("")

    # Account-level insights summary
    if ui:
        lines.append(f"## 1. Ringkasan Akun ({analysis['user_insights']['days']} Hari Terakhir)")
        lines.append("| Metrik Akun | Nilai |")
        lines.append("| --- | ---: |")
        for key in ("followers_count", "views", "likes", "replies", "reposts", "quotes", "clicks"):
            if key in ui:
                val = ui[key]["total"] if isinstance(ui[key], dict) else ui[key]
                lines.append(f"| `{key}` | {val:,} |")
        lines.append("")

    # Per-post summary
    lines.append("## 2. Ringkasan Performa Postingan")
    lines.append("| Metrik | Nilai |")
    lines.append("| --- | ---: |")
    lines.append(f"| Total Views | {ov['total_views']:,} |")
    lines.append(f"| Rata-rata Views / Post | {ov['avg_views']:,.2f} |")
    lines.append(f"| Median Views / Post | {ov['median_views']:,.2f} |")
    lines.append(f"| Total Likes / Replies / Reposts / Quotes / Shares | {ov['total_likes']:,} / {ov['total_replies']:,} / {ov['total_reposts']:,} / {ov['total_quotes']:,} / {ov['total_shares']:,} |")
    lines.append(f"| Overall Engagement Rate (ER) | {ov['overall_er_pct']:.2f}% |")
    lines.append(f"| Rata-rata ER per Post | {ov['avg_post_er_pct']:.2f}% |")
    lines.append(f"| Conversation Rate (Replies / Views) | {ov['conversation_rate_pct']:.2f}% |")
    lines.append("")

    # Trend
    trend = analysis.get("trend") or {}
    if trend:
        direction = "NAIK" if trend["views_change_pct"] >= 0 else "TURUN"
        lines.append("## 3. Tren Jangkauan (Paruh Lama vs Paruh Terbaru)")
        lines.append(
            f"- Paruh lama ({trend['older_count']} post): rata-rata **{trend['older_avg_views']:,.1f} views** (ER {trend['older_avg_er']:.2f}%)"
        )
        lines.append(
            f"- Paruh terbaru ({trend['newer_count']} post): rata-rata **{trend['newer_avg_views']:,.1f} views** (ER {trend['newer_avg_er']:.2f}%)"
        )
        lines.append(f"- Perubahan rata-rata views: **{direction} {trend['views_change_pct']:+.1f}%**")
        lines.append("")

    # Automation health
    lines.append("## 4. Audit Pola Postingan Otomatis")
    lines.append(f"- **Hari aktif**: {ah['active_days']} hari (rata-rata **{ah['avg_posts_per_active_day']} post/hari aktif**, maks **{ah['max_posts_in_a_day']} post/hari**)")
    lines.append(f"- **Median jeda antar post**: {ah['median_gap_minutes']:,.1f} menit")
    lines.append(f"- **Posting terlalu rapat (< 30 menit)**: {ah['burst_posts_under_30min']} kali")
    lines.append(
        f"- **Pola menit tetap (indikator cron kaku)**: {ah['exact_minute_ratio_pct']}% post jatuh tepat di menit `:{ah['most_common_minute']:02d}`"
    )
    if ah["repeated_openings"]:
        rep_str = ", ".join(f'"{k}" ({v}×)' for k, v in ah["repeated_openings"])
        lines.append(f"- **Kalimat pembuka berulang**: {rep_str}")
    else:
        lines.append("- **Kalimat pembuka berulang**: Tidak terdeteksi pengulangan pembuka yang berlebihan.")
    lines.append("")

    # Media type
    if analysis["by_media_type"]:
        lines.append("## 5. Performa per Format Media")
        lines.append("| Format | Jumlah | Rata-rata Views | Median Views | Rata-rata ER | Rata-rata Replies |")
        lines.append("| --- | ---: | ---: | ---: | ---: | ---: |")
        for mtype, stats in analysis["by_media_type"].items():
            lines.append(
                f"| `{mtype}` | {stats['count']} | {stats['avg_views']:,.1f} | {stats['median_views']:,.1f} | "
                f"{stats['avg_er_pct']:.2f}% | {stats['avg_replies']:.2f} |"
            )
        lines.append("")

    # Signals
    lines.append("## 6. Pengaruh Elemen Konten (Ada vs Tanpa)")
    lines.append("| Elemen | Dengan (n) | Avg Views (Dengan) | Avg ER (Dengan) | Tanpa (n) | Avg Views (Tanpa) | Avg ER (Tanpa) |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    signal_labels = {
        "has_question": "Ada Pertanyaan (`?`)",
        "has_link": "Ada Link / URL",
        "has_hashtag": "Ada Hashtag (`#`)",
        "has_cta": "Ada Kata CTA / Jualan",
    }
    for key, label in signal_labels.items():
        s = analysis["signals"][key]
        lines.append(
            f"| {label} | {s['with_count']} | {s['with_avg_views']:,.1f} | {s['with_avg_er']:.2f}% | "
            f"{s['without_count']} | {s['without_avg_views']:,.1f} | {s['without_avg_er']:.2f}% |"
        )
    lines.append("")

    # Caption length
    if analysis["by_length"]:
        lines.append("## 7. Performa Berdasarkan Panjang Teks")
        lines.append("| Panjang Teks | Jumlah | Rata-rata Views | Rata-rata ER |")
        lines.append("| --- | ---: | ---: | ---: |")
        for bucket, stats in analysis["by_length"].items():
            lines.append(f"| {bucket} | {stats['count']} | {stats['avg_views']:,.1f} | {stats['avg_er_pct']:.2f}% |")
        lines.append("")

    # Best hours & days
    if analysis["by_hour"]:
        lines.append(f"## 8. Performa Berdasarkan Jam Tayang ({analysis['timezone']})")
        lines.append("| Jam | Jumlah Post | Rata-rata Views | Rata-rata ER |")
        lines.append("| --- | ---: | ---: | ---: |")
        for row in sorted(analysis["by_hour"], key=lambda r: -r["avg_views"])[:10]:
            lines.append(
                f"| {row['hour']:02d}:00 | {row['count']} | {row['avg_views']:,.1f} | {row['avg_er_pct']:.2f}% |"
            )
        lines.append("")

    if analysis.get("by_day"):
        lines.append("## 9. Performa Berdasarkan Hari")
        lines.append("| Hari | Jumlah Post | Rata-rata Views | Rata-rata ER |")
        lines.append("| --- | ---: | ---: | ---: |")
        for row in sorted(analysis["by_day"], key=lambda r: -r["avg_views"]):
            lines.append(
                f"| {row['day']} | {row['count']} | {row['avg_views']:,.1f} | {row['avg_er_pct']:.2f}% |"
            )
        lines.append("")

    # Top & Bottom posts
    def format_post_table(title: str, posts: list[dict[str, Any]]) -> None:
        if not posts:
            return
        lines.append(f"## {title}")
        lines.append(f"| Waktu ({analysis['timezone']}) | Format | Views | Likes | Replies | Reposts | ER | Hook |")
        lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |")
        for p in posts:
            dt_obj = parse_timestamp(p.get("timestamp"), tz)
            t_str = dt_obj.strftime("%Y-%m-%d %H:%M") if dt_obj else "-"
            m = p["metrics"]
            hook = short_hook(p.get("text") or "", 65).replace("|", "\\|")
            link = p.get("permalink")
            hook_cell = f"[{hook}]({link})" if link else hook
            lines.append(
                f"| {t_str} | `{p.get('media_type', '-')}` | {m['views']:,} | {m['likes']:,} | "
                f"{m['replies']:,} | {m['reposts']:,} | {p['er_pct']:.2f}% | {hook_cell} |"
            )
        lines.append("")

    format_post_table("10. Top 5 Postingan Terbaik", analysis["top_posts"])
    format_post_table("11. Bottom 5 Postingan Terendah", analysis["bottom_posts"])

    return "\n".join(lines).strip() + "\n"


def write_csv(path: Path, posts: list[dict[str, Any]], tz_offset: int) -> None:
    tz = dt.timezone(dt.timedelta(hours=tz_offset))
    fieldnames = [
        "id",
        "timestamp_local",
        "media_type",
        "views",
        "likes",
        "replies",
        "reposts",
        "quotes",
        "shares",
        "engagement",
        "er_pct",
        "char_len",
        "has_question",
        "has_link",
        "has_cta",
        "permalink",
        "text",
    ]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for p in posts:
            dt_obj = parse_timestamp(p.get("timestamp"), tz)
            m = p.get("metrics") or {}
            text = (p.get("text") or "").strip()
            writer.writerow(
                {
                    "id": p.get("id", ""),
                    "timestamp_local": dt_obj.strftime("%Y-%m-%d %H:%M:%S") if dt_obj else "",
                    "media_type": p.get("media_type", ""),
                    "views": m.get("views", 0),
                    "likes": m.get("likes", 0),
                    "replies": m.get("replies", 0),
                    "reposts": m.get("reposts", 0),
                    "quotes": m.get("quotes", 0),
                    "shares": m.get("shares", 0),
                    "engagement": p.get("engagement", 0),
                    "er_pct": p.get("er_pct", 0.0),
                    "char_len": len(text),
                    "has_question": "?" in text,
                    "has_link": bool(URL_PATTERN.search(text) or p.get("link_attachment_url")),
                    "has_cta": bool(CTA_PATTERN.search(text)),
                    "permalink": p.get("permalink", ""),
                    "text": text.replace("\n", " "),
                }
            )


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze Meta Threads account & automated posting performance")
    parser.add_argument("--limit", type=int, default=100, help="Jumlah postingan terbaru yang dianalisis (default: 100)")
    parser.add_argument("--days", type=int, default=30, help="Rentang hari untuk account insights (default: 30)")
    parser.add_argument("--tz-offset", type=int, default=7, help="Offset zona waktu dalam jam dari UTC (default: 7 / WIB)")
    parser.add_argument("--out", type=Path, default=Path("output/analytics"), help="Folder output laporan")
    args = parser.parse_args()

    token = os.environ.get("THREADS_ACCESS_TOKEN", "").strip()
    if not token:
        print("ERROR: Env THREADS_ACCESS_TOKEN belum diset.", file=sys.stderr)
        sys.exit(1)

    client = ThreadsClient(token=token)
    env_uid = os.environ.get("THREADS_USER_ID", "").strip() or None

    print("[threads-analytics] Mengambil profil akun...", file=sys.stderr)
    profile = fetch_profile(client, env_uid)
    user_id = str(profile["id"])
    print(f"[threads-analytics] Terhubung ke @{profile.get('username', '?')} (id={user_id})", file=sys.stderr)

    print(f"[threads-analytics] Mengambil hingga {args.limit} postingan terbaru...", file=sys.stderr)
    posts = fetch_posts(client, user_id, limit=args.limit)
    print(f"[threads-analytics] Berhasil mengambil {len(posts)} item.", file=sys.stderr)

    enriched: list[dict[str, Any]] = []
    perm_error: str | None = None
    for idx, post in enumerate(posts, start=1):
        item = dict(post)
        if post.get("media_type") == "REPOST_FACADE":
            item["insights_ok"] = False
            item["metrics"] = {"views": 0, "likes": 0, "replies": 0, "reposts": 0, "quotes": 0, "shares": 0}
            item["engagement"] = 0
            item["er_pct"] = 0.0
            enriched.append(item)
            continue

        if perm_error:
            item["insights_ok"] = False
            item["metrics"] = {"views": 0, "likes": 0, "replies": 0, "reposts": 0, "quotes": 0, "shares": 0}
            item["engagement"] = 0
            item["er_pct"] = 0.0
            enriched.append(item)
            continue

        metrics, err = fetch_post_insights(client, str(post["id"]))
        if err and ("permission" in err.lower() or "403" in err or "401" in err):
            perm_error = err
            item["insights_ok"] = False
            item["metrics"] = {"views": 0, "likes": 0, "replies": 0, "reposts": 0, "quotes": 0, "shares": 0}
        elif metrics:
            item["insights_ok"] = True
            item["metrics"] = metrics
        else:
            item["insights_ok"] = False
            item["metrics"] = {"views": 0, "likes": 0, "replies": 0, "reposts": 0, "quotes": 0, "shares": 0}

        m = item["metrics"]
        eng = m["likes"] + m["replies"] + m["reposts"] + m["quotes"] + m["shares"]
        item["engagement"] = eng
        item["er_pct"] = round((eng / m["views"]) * 100, 2) if m["views"] > 0 else 0.0
        enriched.append(item)

        if idx % 20 == 0:
            print(f"[threads-analytics] Progres insights: {idx}/{len(posts)}", file=sys.stderr)
        time.sleep(0.08)

    print(f"[threads-analytics] Mengambil account insights ({args.days} hari terakhir)...", file=sys.stderr)
    user_insights = fetch_user_insights(client, user_id, days=args.days)
    pub_limit = fetch_publishing_limit(client, user_id)

    analysis = build_analysis(profile, enriched, user_insights, args.tz_offset, perm_error)
    if pub_limit:
        analysis["publishing_limit"] = pub_limit
    md = render_markdown(analysis, args.tz_offset)

    args.out.mkdir(parents=True, exist_ok=True)
    report_path = args.out / "threads_report.md"
    json_path = args.out / "threads_analytics.json"
    csv_path = args.out / "threads_posts.csv"

    report_path.write_text(md, encoding="utf-8")
    json_path.write_text(
        json.dumps({"analysis": analysis, "posts": enriched}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    write_csv(csv_path, enriched, args.tz_offset)

    print(f"[threads-analytics] Selesai! Laporan disimpan di: {report_path}", file=sys.stderr)
    print(md)


if __name__ == "__main__":
    main()
