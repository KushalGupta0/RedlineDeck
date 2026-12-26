"""Rich video and playlist metadata extraction for analysers, length calculators, and AI."""

from __future__ import annotations

import base64
import csv
import io
import json
import re
import subprocess
import urllib.request
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from yt_downloader.config import clean_user_input
from yt_downloader.diagnostics import diagnose_ytdlp_output
from yt_downloader.models import SCHEMA_VERSION
from yt_downloader.runner import (
    build_common_args,
    format_duration,
    format_upload_date,
    format_views,
)
from yt_downloader.toolchain import ToolchainInfo

SPEED_PRESETS: tuple[float, ...] = (1.25, 1.5, 1.75, 2.0)

_EXT_FROM_MIME: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}

_YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def format_duration_hms(seconds: float | int | None) -> str:
    """Format seconds as H:MM:SS (or M:SS when under one hour)."""
    if seconds is None:
        return ""
    total = max(0, round(float(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _format_upload_date_iso(raw: str | None) -> str:
    if not raw or len(raw) != 8:
        return ""
    try:
        return datetime.strptime(raw, "%Y%m%d").strftime("%Y-%m-%d")
    except ValueError:
        return raw


def _slugify(value: str, fallback: str = "metadata") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", value.strip()).strip("_").lower()
    return (cleaned[:64] or fallback).strip("_") or fallback


def _pick_best_thumbnail(raw: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """Select the highest-resolution thumbnail URL plus a compact normalized list."""
    raw_thumbs = raw.get("thumbnails") or []
    normalized: list[dict[str, Any]] = []
    for thumb in raw_thumbs:
        if not isinstance(thumb, dict):
            continue
        url = str(thumb.get("url") or "").strip()
        if not url:
            continue
        normalized.append(
            {
                "url": url,
                "width": thumb.get("width"),
                "height": thumb.get("height"),
                "preference": thumb.get("preference"),
            }
        )

    best_url = str(raw.get("thumbnail") or "").strip()
    if normalized:
        ranked = sorted(
            normalized,
            key=lambda t: (
                int(t["width"] or 0) * int(t["height"] or 0),
                int(t["preference"] or 0),
            ),
            reverse=True,
        )
        best_url = best_url or ranked[0]["url"]

    video_id = str(raw.get("id") or "")
    if not best_url and _YT_ID_RE.match(video_id):
        best_url = f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"

    return best_url, normalized


def _normalize_chapters(raw_chapters: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_chapters, list):
        return []
    chapters: list[dict[str, Any]] = []
    for ch in raw_chapters:
        if not isinstance(ch, dict):
            continue
        start = ch.get("start_time")
        end = ch.get("end_time")
        dur = None
        if isinstance(start, int | float) and isinstance(end, int | float) and end >= start:
            dur = round(float(end) - float(start), 3)
        chapters.append(
            {
                "title": str(ch.get("title") or "").strip(),
                "start_time": start,
                "end_time": end,
                "start_text": format_duration_hms(start),
                "end_text": format_duration_hms(end),
                "duration_seconds": dur,
            }
        )
    return chapters


def normalize_video_entry(
    raw: dict[str, Any],
    *,
    index: int | None = None,
) -> dict[str, Any]:
    """Normalize a single yt-dlp video info dict into an analyser- and AI-friendly schema."""
    duration = raw.get("duration")
    dur_val = float(duration) if isinstance(duration, int | float) else None
    upload_date = str(raw.get("upload_date") or "")
    view_count = raw.get("view_count")
    best_thumb, thumb_list = _pick_best_thumbnail(raw)

    video_id = str(raw.get("id") or "")
    webpage_url = str(raw.get("webpage_url") or raw.get("url") or "").strip()
    if webpage_url and not webpage_url.startswith(("http://", "https://")) and video_id:
        webpage_url = f"https://www.youtube.com/watch?v={video_id}"

    manual_subs = sorted(k for k in (raw.get("subtitles") or {}) if k != "live_chat")
    auto_subs = sorted(k for k in (raw.get("automatic_captions") or {}) if k != "live_chat")

    entry: dict[str, Any] = {
        "id": video_id,
        "title": str(raw.get("title") or "Untitled"),
        "description": str(raw.get("description") or ""),
        "webpage_url": webpage_url,
        "uploader": str(raw.get("uploader") or raw.get("channel") or "Unknown"),
        "uploader_id": str(raw.get("uploader_id") or ""),
        "uploader_url": str(raw.get("uploader_url") or ""),
        "channel": str(raw.get("channel") or raw.get("uploader") or "Unknown"),
        "channel_id": str(raw.get("channel_id") or ""),
        "channel_url": str(raw.get("channel_url") or ""),
        "channel_follower_count": raw.get("channel_follower_count"),
        "duration_seconds": dur_val,
        "duration_text": format_duration(dur_val),
        "duration_hms": format_duration_hms(dur_val),
        "upload_date": upload_date,
        "upload_date_iso": _format_upload_date_iso(upload_date),
        "upload_date_text": format_upload_date(upload_date),
        "timestamp": raw.get("timestamp"),
        "view_count": view_count,
        "view_count_text": format_views(view_count) if isinstance(view_count, int) else "",
        "like_count": raw.get("like_count"),
        "comment_count": raw.get("comment_count"),
        "categories": [str(c) for c in (raw.get("categories") or [])],
        "tags": [str(t) for t in (raw.get("tags") or [])],
        "language": str(raw.get("language") or ""),
        "age_limit": raw.get("age_limit"),
        "availability": str(raw.get("availability") or ""),
        "live_status": str(raw.get("live_status") or ""),
        "was_live": bool(raw.get("was_live", False)),
        "chapters": _normalize_chapters(raw.get("chapters")),
        "thumbnail_url": best_thumb,
        "thumbnails": thumb_list,
        "thumbnail_path": "",
        "thumbnail_data_uri": "",
        "subtitles_available": {
            "manual": manual_subs,
            "auto": auto_subs,
        },
        "has_captions": bool(manual_subs or auto_subs),
    }
    if index is not None:
        entry["index"] = index
    return entry


def compute_playlist_stats(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute playlist length calculator metrics and aggregate engagement stats."""
    total_videos = len(entries)
    with_duration = [e for e in entries if isinstance(e.get("duration_seconds"), int | float)]
    available_count = len(with_duration)
    unavailable_count = total_videos - available_count

    total_seconds = sum(float(e["duration_seconds"]) for e in with_duration)
    avg_seconds = (total_seconds / available_count) if available_count else 0.0

    shortest_info: dict[str, Any] | None = None
    longest_info: dict[str, Any] | None = None
    if with_duration:
        shortest = min(with_duration, key=lambda e: float(e["duration_seconds"]))
        longest = max(with_duration, key=lambda e: float(e["duration_seconds"]))
        shortest_info = {
            "index": shortest.get("index"),
            "id": shortest.get("id", ""),
            "title": shortest.get("title", ""),
            "duration_seconds": shortest["duration_seconds"],
            "duration_text": shortest["duration_text"],
        }
        longest_info = {
            "index": longest.get("index"),
            "id": longest.get("id", ""),
            "title": longest.get("title", ""),
            "duration_seconds": longest["duration_seconds"],
            "duration_text": longest["duration_text"],
        }

    duration_at_speed = {
        f"{speed:g}x": {
            "seconds": round(total_seconds / speed, 2),
            "text": format_duration(total_seconds / speed),
            "hms": format_duration_hms(total_seconds / speed),
        }
        for speed in SPEED_PRESETS
    }

    views = [int(e["view_count"]) for e in entries if isinstance(e.get("view_count"), int)]
    likes = [int(e["like_count"]) for e in entries if isinstance(e.get("like_count"), int)]
    total_views = sum(views) if views else None
    total_likes = sum(likes) if likes else None

    return {
        "total_videos": total_videos,
        "available_videos": available_count,
        "unavailable_videos": unavailable_count,
        "total_duration_seconds": round(total_seconds, 2),
        "total_duration_text": format_duration(total_seconds),
        "total_duration_hms": format_duration_hms(total_seconds),
        "average_duration_seconds": round(avg_seconds, 2),
        "average_duration_text": format_duration(avg_seconds),
        "shortest_video": shortest_info,
        "longest_video": longest_info,
        "duration_at_speed": duration_at_speed,
        "total_views": total_views,
        "total_views_text": format_views(total_views) if total_views is not None else "",
        "total_likes": total_likes,
    }


def normalize_metadata_payload(
    payload: dict[str, Any],
    source_url: str,
    *,
    deep: bool = True,
) -> dict[str, Any]:
    """Convert raw yt-dlp JSON (video or playlist) into a structured v2 metadata document."""
    extracted_at = datetime.now(timezone.utc).isoformat()
    is_playlist = payload.get("_type") == "playlist" or isinstance(payload.get("entries"), list)

    if not is_playlist:
        video = normalize_video_entry(payload)
        return {
            "schema_version": SCHEMA_VERSION,
            "kind": "video",
            "extracted_at": extracted_at,
            "source_url": clean_user_input(source_url),
            "deep": deep,
            "video": video,
            "thumbnails_downloaded": 0,
        }

    raw_entries = payload.get("entries") or []
    videos: list[dict[str, Any]] = []
    for idx, entry in enumerate(raw_entries, start=1):
        if not isinstance(entry, dict):
            videos.append(
                {
                    "index": idx,
                    "id": "",
                    "title": "[Unavailable video]",
                    "description": "",
                    "webpage_url": "",
                    "uploader": "Unknown",
                    "channel": "Unknown",
                    "duration_seconds": None,
                    "duration_text": "Unavailable",
                    "duration_hms": "",
                    "upload_date": "",
                    "upload_date_iso": "",
                    "upload_date_text": "",
                    "view_count": None,
                    "view_count_text": "",
                    "like_count": None,
                    "comment_count": None,
                    "categories": [],
                    "tags": [],
                    "chapters": [],
                    "thumbnail_url": "",
                    "thumbnails": [],
                    "thumbnail_path": "",
                    "thumbnail_data_uri": "",
                    "subtitles_available": {"manual": [], "auto": []},
                    "has_captions": False,
                }
            )
            continue
        videos.append(normalize_video_entry(entry, index=idx))

    best_cover, cover_list = _pick_best_thumbnail(payload)
    if not best_cover and videos:
        best_cover = next((v["thumbnail_url"] for v in videos if v["thumbnail_url"]), "")

    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "playlist",
        "extracted_at": extracted_at,
        "source_url": clean_user_input(source_url),
        "deep": deep,
        "playlist": {
            "id": str(payload.get("id") or ""),
            "title": str(payload.get("title") or "Untitled Playlist"),
            "description": str(payload.get("description") or ""),
            "webpage_url": str(payload.get("webpage_url") or clean_user_input(source_url)),
            "uploader": str(payload.get("uploader") or payload.get("channel") or "Unknown"),
            "uploader_id": str(payload.get("uploader_id") or ""),
            "uploader_url": str(payload.get("uploader_url") or ""),
            "channel": str(payload.get("channel") or payload.get("uploader") or "Unknown"),
            "channel_id": str(payload.get("channel_id") or ""),
            "channel_url": str(payload.get("channel_url") or ""),
            "availability": str(payload.get("availability") or ""),
            "modified_date": _format_upload_date_iso(str(payload.get("modified_date") or "")),
            "view_count": payload.get("view_count"),
            "thumbnail_url": best_cover,
            "thumbnails": cover_list,
            "thumbnail_path": "",
            "thumbnail_data_uri": "",
        },
        "summary": compute_playlist_stats(videos),
        "videos": videos,
        "thumbnails_downloaded": 0,
    }


def _guess_image_ext(url: str, content_type: str) -> str:
    mime = content_type.split(";", 1)[0].strip().lower()
    if mime in _EXT_FROM_MIME:
        return _EXT_FROM_MIME[mime]
    lower_url = url.split("?", 1)[0].lower()
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        if lower_url.endswith(ext):
            return ".jpg" if ext == ".jpeg" else ext
    return ".jpg"


def _default_fetch_bytes(url: str) -> tuple[bytes, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "RedlineDeck/2.0"})
    with urllib.request.urlopen(req, timeout=12) as resp:
        content_type = str(resp.headers.get("Content-Type") or "image/jpeg")
        return resp.read(), content_type


def download_thumbnails(
    data: dict[str, Any],
    output_dir: str | Path | None = None,
    *,
    embed_base64: bool = False,
    fetcher: Callable[[str], tuple[bytes, str]] | None = None,
) -> dict[str, Any]:
    """
    Download and attach thumbnail file paths (and optional base64 data URIs)
    to a normalized video or playlist metadata dict. Per-item failures are ignored.
    """
    fetch = fetcher or _default_fetch_bytes
    thumbs_dir: Path | None = None
    if output_dir is not None:
        thumbs_dir = Path(output_dir) / "thumbnails"
        thumbs_dir.mkdir(parents=True, exist_ok=True)

    downloaded = 0

    def _attach(target: dict[str, Any], filename_stem: str) -> None:
        nonlocal downloaded
        url = str(target.get("thumbnail_url") or "").strip()
        if not url:
            return
        try:
            raw_bytes, content_type = fetch(url)
        except Exception:
            return
        if not raw_bytes:
            return

        ext = _guess_image_ext(url, content_type)
        if thumbs_dir is not None:
            dest = thumbs_dir / f"{filename_stem}{ext}"
            dest.write_bytes(raw_bytes)
            target["thumbnail_path"] = str(dest)
        if embed_base64:
            mime = content_type.split(";", 1)[0].strip() or "image/jpeg"
            encoded = base64.b64encode(raw_bytes).decode("ascii")
            target["thumbnail_data_uri"] = f"data:{mime};base64,{encoded}"
        downloaded += 1

    if data.get("kind") == "video":
        video = data.get("video") or {}
        vid_id = _slugify(str(video.get("id") or "video"))
        _attach(video, vid_id)
    elif data.get("kind") == "playlist":
        playlist = data.get("playlist") or {}
        _attach(playlist, "playlist_cover")
        for video in data.get("videos") or []:
            idx = int(video.get("index") or 0)
            vid_id = _slugify(str(video.get("id") or f"item_{idx}"))
            _attach(video, f"{idx:03d}_{vid_id}")

    data["thumbnails_downloaded"] = downloaded
    return data


def _build_metadata_command(
    url: str,
    config: dict[str, Any],
    toolchain: ToolchainInfo,
    *,
    deep: bool = True,
    playlist_items: str | None = None,
    auth_override: dict[str, str] | None = None,
) -> list[str]:
    executable = toolchain.ytdlp_path or "yt-dlp"
    common = build_common_args(
        config,
        toolchain,
        is_playlist_or_batch=deep,
        auth_override=auth_override,
    )
    cmd = [executable, *common, "--dump-single-json", "--skip-download", "--no-warnings"]
    if deep:
        cmd.append("--ignore-errors")
    else:
        cmd.append("--flat-playlist")
    if playlist_items:
        cmd.extend(["--playlist-items", playlist_items.strip()])
    cmd.append(clean_user_input(url))
    return cmd


def plan_metadata_command(
    url: str,
    config: dict[str, Any],
    toolchain: ToolchainInfo,
    *,
    deep: bool = True,
    playlist_items: str | None = None,
) -> list[str]:
    """Return the planned yt-dlp command for --dry-run inspection."""
    return _build_metadata_command(
        url,
        config,
        toolchain,
        deep=deep,
        playlist_items=playlist_items,
    )


def extract_metadata(
    url: str,
    config: dict[str, Any],
    toolchain: ToolchainInfo,
    *,
    deep: bool = True,
    include_thumbnails: bool = False,
    embed_thumbnails_base64: bool = False,
    output_dir: str | Path | None = None,
    playlist_items: str | None = None,
    auth_override: dict[str, str] | None = None,
    timeout: int = 180,
) -> dict[str, Any]:
    """
    Extract complete metadata (title, description, tags, chapters, stats, thumbnails)
    for a video or playlist, ready for analysers, length calculators, or AI prompts.
    """
    cmd = _build_metadata_command(
        url,
        config,
        toolchain,
        deep=deep,
        playlist_items=playlist_items,
        auth_override=auth_override,
    )
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    stdout_text = proc.stdout.strip()
    if proc.returncode != 0 and not stdout_text.startswith("{"):
        combined = f"{proc.stdout}\n{proc.stderr}".strip()
        issues = diagnose_ytdlp_output(combined)
        raise RuntimeError(
            json.dumps(
                {
                    "message": combined.splitlines()[-1]
                    if combined
                    else "Failed to extract metadata",
                    "issues": issues,
                    "raw": combined,
                }
            )
        )

    payload = json.loads(stdout_text)
    doc = normalize_metadata_payload(payload, url, deep=deep)

    if include_thumbnails or embed_thumbnails_base64:
        download_thumbnails(
            doc,
            output_dir=output_dir if include_thumbnails else None,
            embed_base64=embed_thumbnails_base64,
        )

    return doc


def _thumb_markdown(item: dict[str, Any], alt: str) -> str:
    local_path = str(item.get("thumbnail_path") or "").strip()
    url = str(item.get("thumbnail_url") or "").strip()
    if local_path:
        return f"![{alt}]({local_path})"
    if url:
        return f"![{alt}]({url})"
    return ""


def render_metadata_markdown(data: dict[str, Any]) -> str:
    """Render normalized metadata as a clean, AI-ready Markdown report."""
    lines: list[str] = []

    if data.get("kind") == "video":
        v = data.get("video") or {}
        lines.append(f"# {v.get('title', 'Untitled')}")
        lines.append("")
        thumb_md = _thumb_markdown(v, str(v.get("title") or "Thumbnail"))
        if thumb_md:
            lines.extend([thumb_md, ""])
        lines.extend(
            [
                f"- **URL**: {v.get('webpage_url', '')}",
                f"- **Video ID**: `{v.get('id', '')}`",
                f"- **Channel**: {v.get('channel', 'Unknown')}",
                f"- **Duration**: {v.get('duration_text', '')} ({v.get('duration_hms', '')})",
                f"- **Uploaded**: {v.get('upload_date_text') or v.get('upload_date_iso', '')}",
            ]
        )
        if v.get("view_count_text"):
            lines.append(f"- **Views**: {v['view_count_text']}")
        if v.get("like_count") is not None:
            lines.append(f"- **Likes**: {v['like_count']}")
        if v.get("categories"):
            lines.append(f"- **Categories**: {', '.join(v['categories'])}")
        if v.get("tags"):
            lines.append(f"- **Tags**: {', '.join(v['tags'][:25])}")
        if v.get("description"):
            lines.extend(["", "## Description", "", v["description"].strip()])
        chapters = v.get("chapters") or []
        if chapters:
            lines.extend(["", "## Chapters", ""])
            for ch in chapters:
                lines.append(f"- `{ch['start_text']}` — {ch['title']}")
        return "\n".join(lines).strip() + "\n"

    pl = data.get("playlist") or {}
    summary = data.get("summary") or {}
    videos = data.get("videos") or []

    lines.append(f"# Playlist: {pl.get('title', 'Untitled Playlist')}")
    lines.append("")
    cover_md = _thumb_markdown(pl, str(pl.get("title") or "Playlist cover"))
    if cover_md:
        lines.extend([cover_md, ""])
    lines.extend(
        [
            f"- **URL**: {pl.get('webpage_url', '')}",
            f"- **Channel**: {pl.get('channel', 'Unknown')}",
            f"- **Videos**: {summary.get('total_videos', 0)} "
            f"({summary.get('available_videos', 0)} available, "
            f"{summary.get('unavailable_videos', 0)} unavailable)",
            f"- **Total Length**: {summary.get('total_duration_text', '')} "
            f"(`{summary.get('total_duration_hms', '')}`)",
            f"- **Average Length**: {summary.get('average_duration_text', '')}",
        ]
    )
    if summary.get("total_views_text"):
        lines.append(f"- **Total Views**: {summary['total_views_text']}")

    speeds = summary.get("duration_at_speed") or {}
    if speeds:
        lines.extend(["", "## Playback Speed Calculator", ""])
        lines.append("| Speed | Duration | H:MM:SS |")
        lines.append("| :--- | :--- | :--- |")
        for speed_label, info in speeds.items():
            lines.append(f"| {speed_label} | {info['text']} | `{info['hms']}` |")

    shortest = summary.get("shortest_video")
    longest = summary.get("longest_video")
    if shortest or longest:
        lines.extend(["", "## Extremes", ""])
        if shortest:
            lines.append(f"- **Shortest**: {shortest['title']} ({shortest['duration_text']})")
        if longest:
            lines.append(f"- **Longest**: {longest['title']} ({longest['duration_text']})")

    if pl.get("description"):
        lines.extend(["", "## Playlist Description", "", pl["description"].strip()])

    lines.extend(["", "## Videos", ""])
    for v in videos:
        idx = v.get("index", "")
        lines.append(f"### {idx}. {v.get('title', 'Untitled')}")
        v_thumb = _thumb_markdown(v, str(v.get("title") or f"Video {idx}"))
        if v_thumb:
            lines.append(v_thumb)
        meta_bits = [
            f"`{v.get('duration_hms') or v.get('duration_text', '')}`",
            str(v.get("channel") or "Unknown"),
        ]
        if v.get("view_count_text"):
            meta_bits.append(v["view_count_text"])
        if v.get("upload_date_iso"):
            meta_bits.append(v["upload_date_iso"])
        lines.append(" · ".join(bit for bit in meta_bits if bit))
        if v.get("webpage_url"):
            lines.append(f"URL: {v['webpage_url']}")
        if v.get("tags"):
            lines.append(f"Tags: {', '.join(v['tags'][:15])}")
        if v.get("description"):
            lines.extend(["", v["description"].strip()])
        chapters = v.get("chapters") or []
        if chapters:
            lines.extend(["", "Chapters:"])
            for ch in chapters:
                lines.append(f"- `{ch['start_text']}` — {ch['title']}")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def render_metadata_csv(data: dict[str, Any]) -> str:
    """Render normalized video or playlist metadata as CSV."""
    buf = io.StringIO()
    fieldnames = [
        "index",
        "id",
        "title",
        "url",
        "channel",
        "duration_seconds",
        "duration_hms",
        "upload_date",
        "view_count",
        "like_count",
        "comment_count",
        "categories",
        "tags",
        "thumbnail_url",
        "thumbnail_path",
        "description",
    ]
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()

    items = [data["video"]] if data.get("kind") == "video" else (data.get("videos") or [])
    for idx, v in enumerate(items, start=1):
        writer.writerow(
            {
                "index": v.get("index", idx),
                "id": v.get("id", ""),
                "title": v.get("title", ""),
                "url": v.get("webpage_url", ""),
                "channel": v.get("channel", ""),
                "duration_seconds": v.get("duration_seconds")
                if v.get("duration_seconds") is not None
                else "",
                "duration_hms": v.get("duration_hms", ""),
                "upload_date": v.get("upload_date_iso", ""),
                "view_count": v.get("view_count") if v.get("view_count") is not None else "",
                "like_count": v.get("like_count") if v.get("like_count") is not None else "",
                "comment_count": v.get("comment_count")
                if v.get("comment_count") is not None
                else "",
                "categories": "; ".join(v.get("categories") or []),
                "tags": "; ".join(v.get("tags") or []),
                "thumbnail_url": v.get("thumbnail_url", ""),
                "thumbnail_path": v.get("thumbnail_path", ""),
                "description": v.get("description", ""),
            }
        )
    return buf.getvalue()


def render_metadata_text(data: dict[str, Any]) -> str:
    """Render normalized metadata as a compact plain-text digest."""
    if data.get("kind") == "video":
        v = data.get("video") or {}
        parts = [
            f"TITLE: {v.get('title', 'Untitled')}",
            f"URL: {v.get('webpage_url', '')}",
            f"CHANNEL: {v.get('channel', 'Unknown')}",
            f"DURATION: {v.get('duration_text', '')} ({v.get('duration_hms', '')})",
        ]
        if v.get("view_count_text"):
            parts.append(f"VIEWS: {v['view_count_text']}")
        if v.get("upload_date_iso"):
            parts.append(f"UPLOADED: {v['upload_date_iso']}")
        if v.get("tags"):
            parts.append(f"TAGS: {', '.join(v['tags'][:20])}")
        if v.get("description"):
            parts.extend(["", "DESCRIPTION:", v["description"].strip()])
        return "\n".join(parts).strip() + "\n"

    pl = data.get("playlist") or {}
    summary = data.get("summary") or {}
    lines = [
        f"PLAYLIST: {pl.get('title', 'Untitled Playlist')}",
        f"URL: {pl.get('webpage_url', '')}",
        f"VIDEOS: {summary.get('total_videos', 0)} "
        f"({summary.get('available_videos', 0)} available)",
        f"TOTAL LENGTH: {summary.get('total_duration_text', '')} "
        f"({summary.get('total_duration_hms', '')})",
        f"AVERAGE: {summary.get('average_duration_text', '')}",
    ]
    speeds = summary.get("duration_at_speed") or {}
    if speeds:
        speed_line = " | ".join(f"{k}: {v['hms']}" for k, v in speeds.items())
        lines.append(f"AT SPEED: {speed_line}")
    if pl.get("description"):
        lines.extend(["", pl["description"].strip()])
    lines.append("")
    for v in data.get("videos") or []:
        lines.append(
            f"{v.get('index', '')}. {v.get('title', 'Untitled')} "
            f"[{v.get('duration_hms') or 'N/A'}] - {v.get('webpage_url', '')}"
        )
        if v.get("thumbnail_path") or v.get("thumbnail_url"):
            lines.append(f"   Thumbnail: {v.get('thumbnail_path') or v.get('thumbnail_url')}")
    return "\n".join(lines).strip() + "\n"


def export_metadata(
    data: dict[str, Any],
    output_dir: str | Path,
    *,
    formats: tuple[str, ...] = ("json",),
    name: str | None = None,
) -> list[str]:
    """Write normalized metadata to disk in one or more formats (json, markdown, csv, text)."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if name:
        stem = _slugify(name)
    elif data.get("kind") == "playlist":
        stem = _slugify(str((data.get("playlist") or {}).get("title") or "playlist"))
    else:
        stem = _slugify(str((data.get("video") or {}).get("title") or "video"))

    normalized_formats: list[str] = []
    for fmt in formats:
        low = fmt.lower()
        if low == "all":
            normalized_formats.extend(["json", "markdown", "csv", "text"])
        elif low == "md":
            normalized_formats.append("markdown")
        elif low in {"json", "markdown", "csv", "text"}:
            normalized_formats.append(low)

    written: list[str] = []
    for fmt in dict.fromkeys(normalized_formats):
        if fmt == "json":
            target = out_dir / f"{stem}.metadata.json"
            target.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        elif fmt == "markdown":
            target = out_dir / f"{stem}.metadata.md"
            target.write_text(render_metadata_markdown(data), encoding="utf-8")
        elif fmt == "csv":
            target = out_dir / f"{stem}.metadata.csv"
            target.write_text(render_metadata_csv(data), encoding="utf-8")
        else:
            target = out_dir / f"{stem}.metadata.txt"
            target.write_text(render_metadata_text(data), encoding="utf-8")
        written.append(str(target))

    return written
