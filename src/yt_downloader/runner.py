"""yt-dlp command builders, human-friendly media inspection, progress parsing, and runner."""

import json
import os
import re
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from yt_downloader.config import (
    SUPPORTED_EMBED_SUBS_CONTAINERS,
    SUPPORTED_EMBED_THUMBNAIL_CONTAINERS,
    clean_user_input,
    normalize_path,
)
from yt_downloader.diagnostics import diagnose_ytdlp_output
from yt_downloader.toolchain import ToolchainInfo, is_windows_chromium_browser

PROGRESS_RE = re.compile(
    r"^\[download\]\s+(?P<percent>\d+(?:\.\d+)?)%\s+of\s+~?\s*(?P<total>\S+)"
    r"(?:\s+at\s+(?P<speed>\S+))?(?:\s+ETA\s+(?P<eta>\S+))?"
)

LANGUAGE_LABELS: dict[str, str] = {
    "en": "English",
    "en-US": "English (US)",
    "en-GB": "English (UK)",
    "hi": "Hindi",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "pt": "Portuguese",
    "ru": "Russian",
    "ja": "Japanese",
    "ko": "Korean",
    "zh-Hans": "Chinese (Simplified)",
    "zh-Hant": "Chinese (Traditional)",
    "ar": "Arabic",
    "it": "Italian",
    "nl": "Dutch",
    "tr": "Turkish",
    "vi": "Vietnamese",
    "id": "Indonesian",
}


@dataclass
class ExecutionResult:
    """Result of executing a yt-dlp subprocess."""

    returncode: int
    output_lines: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    cancelled: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.cancelled


def format_duration(seconds: float | None) -> str:
    """Format seconds into a human-friendly string like 1h 24m 10s."""
    if seconds is None:
        return "Live / Unknown"
    total = int(seconds)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}h {m:02d}m {s:02d}s"
    return f"{m}m {s:02d}s"


def format_bytes(num_bytes: int | None, *, exact: bool = True) -> str:
    """Format byte count into human-friendly MB / GB text."""
    if not num_bytes or num_bytes <= 0:
        return "Size unknown"
    prefix = "" if exact else "~"
    units = ("B", "KB", "MB", "GB", "TB")
    val = float(num_bytes)
    for unit in units:
        if val < 1024.0 or unit == units[-1]:
            if unit in {"B", "KB"}:
                return f"{prefix}{val:.0f} {unit}"
            return f"{prefix}{val:.1f} {unit}"
        val /= 1024.0
    return f"{prefix}{num_bytes} B"


def format_views(count: int | None) -> str:
    """Format view counts like 1.4M views."""
    if count is None:
        return ""
    if count >= 1_000_000_000:
        return f"{count / 1_000_000_000:.1f}B views"
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f}M views"
    if count >= 1_000:
        return f"{count / 1_000:.1f}K views"
    return f"{count} views"


def format_upload_date(raw: str | None) -> str:
    """Format YYYYMMDD into Dec 08, 2026."""
    if not raw or len(raw) != 8:
        return ""
    try:
        return datetime.strptime(raw, "%Y%m%d").strftime("%b %d, %Y")
    except ValueError:
        return raw


def friendly_vcodec(vcodec: str) -> str:
    low = (vcodec or "").lower()
    if low.startswith("av01"):
        return "AV1"
    if low.startswith(("vp9", "vp09")):
        return "VP9"
    if low.startswith(("avc1", "h264")):
        return "H.264"
    if low.startswith(("hev1", "hvc1")):
        return "HEVC"
    return "None" if low == "none" else vcodec.split(".")[0].upper()


def friendly_acodec(acodec: str) -> str:
    low = (acodec or "").lower()
    if low.startswith("opus"):
        return "Opus"
    if low.startswith(("mp4a", "aac")):
        return "AAC"
    if low.startswith("mp3"):
        return "MP3"
    if low.startswith("flac"):
        return "FLAC"
    return "None" if low == "none" else acodec.split(".")[0].upper()


def quality_tier_label(height: int) -> str:
    if height >= 4320:
        return "8K Ultra HD"
    if height >= 2160:
        return "4K Ultra HD"
    if height >= 1440:
        return "2K QHD"
    if height >= 1080:
        return "Full HD"
    if height >= 720:
        return "HD"
    if height >= 480:
        return "SD"
    return "Data Saver"


def _estimate_stream_bytes(fmt: dict[str, Any], duration: float | None) -> tuple[int | None, bool]:
    if fmt.get("filesize"):
        return (int(fmt["filesize"]), True)
    if fmt.get("filesize_approx"):
        return (int(fmt["filesize_approx"]), False)
    tbr = fmt.get("tbr") or fmt.get("abr") or fmt.get("vbr")
    if tbr and duration:
        return (int((float(tbr) * 1000.0 / 8.0) * float(duration)), False)
    return (None, False)


def parse_progress_line(line: str) -> dict[str, Any] | None:
    """Parse yt-dlp download/post-processing stdout lines into structured progress events."""
    match = PROGRESS_RE.match(line.strip())
    if match:
        return {
            "stage": "downloading",
            "percent": float(match.group("percent")),
            "total": match.group("total"),
            "speed": match.group("speed") or "",
            "eta": match.group("eta") or "",
        }
    lower = line.lower()
    if line.startswith("[Merger]"):
        return {"stage": "merging", "percent": 99.0}
    if line.startswith("[ExtractAudio]"):
        return {"stage": "extracting_audio", "percent": 99.0}
    if "embedding subtitles" in lower or line.startswith("[EmbedSubtitle]"):
        return {"stage": "embedding_subs", "percent": 99.0}
    if "embedding thumbnail" in lower or line.startswith("[EmbedThumbnail]"):
        return {"stage": "embedding_thumb", "percent": 99.0}
    if line.startswith("[Metadata]") or "adding metadata" in lower:
        return {"stage": "embedding_metadata", "percent": 99.0}
    return None


def build_common_args(
    config: dict[str, Any],
    toolchain: ToolchainInfo,
    *,
    is_playlist_or_batch: bool = False,
    include_sleep: bool = True,
    auth_override: dict[str, str] | None = None,
    player_client_override: str | None = None,
    extra_sleep: bool = False,
    force_remote_ejs: bool = False,
    skip_chromium_dpapi_guard: bool = False,
) -> list[str]:
    """Build common yt-dlp arguments aligned with installed Deno/FFmpeg/yt-dlp."""
    args: list[str] = []

    if toolchain.js_runtime:
        rt_name, rt_path = toolchain.js_runtime
        args.extend(["--js-runtimes", f"{rt_name}:{rt_path}"])

    if force_remote_ejs or config.get("use_remote_ejs", False):
        args.extend(["--remote-components", "ejs:github"])

    if toolchain.ffmpeg_path:
        args.extend(["--ffmpeg-location", str(Path(toolchain.ffmpeg_path).parent)])

    if include_sleep and config.get("use_rate_limit_protection", True):
        sleep_req = 1.5 if extra_sleep else config.get("sleep_requests", 0.75)
        args.extend(
            [
                "--sleep-requests",
                str(sleep_req),
                "--sleep-subtitles",
                "5",
                "--retries",
                "5",
                "--fragment-retries",
                "5",
                "--extractor-retries",
                "3",
                "--retry-sleep",
                "http:exp=1:20",
            ]
        )
        if is_playlist_or_batch or extra_sleep:
            s_min = 10 if extra_sleep else config.get("playlist_sleep_min", 3)
            s_max = 20 if extra_sleep else config.get("playlist_sleep_max", 8)
            args.extend(
                [
                    "--sleep-interval",
                    str(s_min),
                    "--max-sleep-interval",
                    str(s_max),
                ]
            )

    client_choice = player_client_override or config.get("youtube_player_client", "auto")
    if client_choice and client_choice != "auto":
        args.extend(["--extractor-args", f"youtube:player_client={client_choice}"])

    auth_cfg = (
        auth_override
        if auth_override is not None
        else {
            "mode": config.get("auth_mode", "none"),
            "cookies_file": config.get("cookies_file", ""),
            "cookies_browser": config.get("cookies_browser", ""),
        }
    )

    auth_mode = auth_cfg.get("mode", "none")
    cookies_file = auth_cfg.get("cookies_file", "")
    cookies_browser = auth_cfg.get("cookies_browser", "")

    if auth_mode == "cookies_file" and cookies_file:
        resolved = normalize_path(cookies_file)
        if os.path.isfile(resolved):
            args.extend(["--cookies", resolved])
    elif (
        auth_mode == "browser"
        and cookies_browser
        and (skip_chromium_dpapi_guard or not is_windows_chromium_browser(cookies_browser))
    ):
        args.extend(["--cookies-from-browser", cookies_browser])

    return args


def get_video_format_args(container: str, custom_format: str | None = None) -> list[str]:
    """Return modern yt-dlp format selector and merge container arguments."""
    fmt_container = container.lower()
    if custom_format:
        fmt = custom_format
    elif fmt_container == "mp4":
        fmt = "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b"
    else:
        fmt = "bv*+ba/b"
    return ["--format", fmt, "--merge-output-format", fmt_container]


def get_subtitle_args(
    container: str,
    *,
    subtitle_langs: str = "en",
    embed: bool = True,
    include_auto: bool = False,
) -> list[str]:
    """Return modern yt-dlp subtitle arguments (--write-subs, --sub-langs, --embed-subs)."""
    target_container = container.lower()
    args = [
        "--write-subs",
        "--sub-langs",
        subtitle_langs or "en",
    ]
    if include_auto:
        args.append("--write-auto-subs")
    if target_container in {"mkv", "mp4"}:
        args.extend(["--convert-subs", "srt"])
    if embed and target_container in SUPPORTED_EMBED_SUBS_CONTAINERS:
        args.append("--embed-subs")
    return args


def build_download_args(
    *,
    mode: str,
    url: str,
    config: dict[str, Any],
    toolchain: ToolchainInfo,
    output_dir: str | None = None,
    video_format: str | None = None,
    audio_format: str | None = None,
    custom_format: str | None = None,
    embed_subtitles: bool | None = None,
    include_auto_subtitles: bool | None = None,
    embed_thumbnails: bool | None = None,
    use_sponsorblock: bool | None = None,
    subtitle_langs: str | None = None,
    section_start: str | None = None,
    section_end: str | None = None,
    force_keyframes: bool = False,
    batch_file: str | None = None,
    playlist_items: str | None = None,
    auth_override: dict[str, str] | None = None,
    skip_chromium_dpapi_guard: bool = False,
) -> list[str]:
    """Unified yt-dlp argument builder for all CLI and Web UI download modes."""
    target_dir = normalize_path(output_dir or config.get("default_download_path", ""))
    container = (video_format or config.get("default_video_format", "mkv")).lower()
    audio_ext = (audio_format or config.get("default_audio_format", "mp3")).lower()
    do_subs = config.get("embed_subtitles", True) if embed_subtitles is None else embed_subtitles
    do_auto_subs = (
        config.get("include_auto_subtitles", False)
        if include_auto_subtitles is None
        else include_auto_subtitles
    )
    do_thumb = (
        config.get("embed_thumbnails", True) if embed_thumbnails is None else embed_thumbnails
    )
    do_sb = config.get("use_sponsorblock", False) if use_sponsorblock is None else use_sponsorblock
    sub_langs = subtitle_langs or config.get("subtitle_langs", "en")

    is_multi = mode in {"playlist", "batch"} or ("playlist?" in url or "&list=" in url)
    args = build_common_args(
        config,
        toolchain,
        is_playlist_or_batch=is_multi,
        auth_override=auth_override,
        skip_chromium_dpapi_guard=skip_chromium_dpapi_guard,
    )

    if playlist_items:
        args.extend(["--playlist-items", playlist_items.strip()])

    if mode == "audio":
        args.extend(
            [
                "--extract-audio",
                "--audio-format",
                audio_ext,
                "--audio-quality",
                "0",
                "--output",
                os.path.join(target_dir, "%(title)s.%(ext)s"),
                "--embed-metadata",
                "--ignore-errors",
            ]
        )
        if do_thumb and audio_ext in SUPPORTED_EMBED_THUMBNAIL_CONTAINERS:
            args.append("--embed-thumbnail")
        if do_sb:
            args.extend(["--sponsorblock-mark", "all"])
        args.append(clean_user_input(url))
        return args

    args.extend(get_video_format_args(container, custom_format=custom_format))

    if mode == "playlist":
        output_tmpl = os.path.join(
            target_dir, "%(playlist_title)s", "%(playlist_index)02d - %(title)s.%(ext)s"
        )
        args.append("--ignore-errors")
    elif mode == "section":
        if not section_start or not section_end:
            raise ValueError(
                "Both section_start and section_end are required for section downloads."
            )
        args.extend(["--download-sections", f"*{section_start}-{section_end}"])
        if force_keyframes:
            args.append("--force-keyframes-at-cuts")
        output_tmpl = os.path.join(
            target_dir, "%(title)s_%(section_start)s-%(section_end)s.%(ext)s"
        )
    elif mode == "resume":
        args.extend(["--continue", "--ignore-errors"])
        output_tmpl = os.path.join(target_dir, "%(title)s.%(ext)s")
    else:
        output_tmpl = os.path.join(target_dir, "%(title)s.%(ext)s")

    if mode == "batch":
        if not batch_file:
            raise ValueError("batch_file is required for batch downloads.")
        args.extend(["--batch-file", normalize_path(batch_file), "--ignore-errors"])

    args.extend(["--output", output_tmpl, "--embed-metadata"])

    if mode != "section" and do_subs:
        args.extend(
            get_subtitle_args(
                container,
                subtitle_langs=sub_langs,
                embed=True,
                include_auto=do_auto_subs,
            )
        )
    if mode != "section" and do_thumb and container in SUPPORTED_EMBED_THUMBNAIL_CONTAINERS:
        args.append("--embed-thumbnail")
    if do_sb:
        args.extend(["--sponsorblock-mark", "all"])

    if mode != "batch" and url:
        args.append(clean_user_input(url))

    return args


def _build_recommended_presets(
    raw_formats: list[dict[str, Any]],
    duration: float | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Convert raw yt-dlp format entries into human-friendly presets and sorted stream lists."""
    video_streams: list[dict[str, Any]] = []
    audio_streams: list[dict[str, Any]] = []

    for fmt in raw_formats:
        vcodec = fmt.get("vcodec") or "none"
        acodec = fmt.get("acodec") or "none"
        if vcodec == "none" and acodec == "none":
            continue

        size_bytes, size_exact = _estimate_stream_bytes(fmt, duration)
        tbr = fmt.get("tbr")

        if vcodec == "none":
            abr = fmt.get("abr") or tbr
            audio_streams.append(
                {
                    "format_id": str(fmt.get("format_id", "")),
                    "ext": fmt.get("ext", ""),
                    "acodec_label": friendly_acodec(acodec),
                    "abr": float(abr) if abr else 0.0,
                    "abr_text": f"{round(abr)} kbps" if abr else "Auto bitrate",
                    "language": fmt.get("language") or "Default",
                    "size_bytes": size_bytes,
                    "size_exact": size_exact,
                    "size_text": format_bytes(size_bytes, exact=size_exact),
                    "note": fmt.get("format_note") or "",
                }
            )
        else:
            height = int(fmt.get("height") or 0)
            fps = fmt.get("fps")
            dynamic_range = (fmt.get("dynamic_range") or "SDR").upper()
            video_streams.append(
                {
                    "format_id": str(fmt.get("format_id", "")),
                    "ext": fmt.get("ext", ""),
                    "height": height,
                    "resolution": f"{height}p" if height else (fmt.get("resolution") or "Video"),
                    "quality_label": quality_tier_label(height) if height else "Video",
                    "fps": int(fps) if fps else None,
                    "hdr": dynamic_range != "SDR",
                    "dynamic_range": dynamic_range,
                    "vcodec_label": friendly_vcodec(vcodec),
                    "acodec_label": friendly_acodec(acodec),
                    "has_audio": acodec != "none",
                    "tbr": float(tbr) if tbr else 0.0,
                    "tbr_text": f"{tbr / 1000:.1f} Mbps"
                    if tbr and tbr >= 1000
                    else (f"{round(tbr)} kbps" if tbr else ""),
                    "size_bytes": size_bytes,
                    "size_exact": size_exact,
                    "size_text": format_bytes(size_bytes, exact=size_exact),
                    "note": fmt.get("format_note") or "",
                }
            )

    video_streams.sort(key=lambda v: (v["height"], v["fps"] or 0, v["tbr"]), reverse=True)
    audio_streams.sort(key=lambda a: (a["abr"], a["size_bytes"] or 0), reverse=True)

    best_opus = next(
        (a for a in audio_streams if a["acodec_label"] == "Opus"),
        audio_streams[0] if audio_streams else None,
    )
    best_aac = next(
        (a for a in audio_streams if a["acodec_label"] == "AAC"),
        audio_streams[0] if audio_streams else None,
    )

    presets: list[dict[str, Any]] = []
    seen_heights: set[int] = set()
    heights = sorted({v["height"] for v in video_streams if v["height"] >= 360}, reverse=True)

    for h in heights:
        candidates = [v for v in video_streams if v["height"] == h]
        if not candidates:
            continue
        best_v = candidates[0]
        if h not in seen_heights:
            seen_heights.add(h)
            if best_v["has_audio"]:
                total_size = best_v["size_bytes"]
                exact = best_v["size_exact"]
                fmt_code = best_v["format_id"]
                a_label = best_v["acodec_label"]
            elif best_opus:
                total_size = (
                    (best_v["size_bytes"] + best_opus["size_bytes"])
                    if (best_v["size_bytes"] and best_opus["size_bytes"])
                    else best_v["size_bytes"]
                )
                exact = best_v["size_exact"] and best_opus["size_exact"]
                fmt_code = f"{best_v['format_id']}+{best_opus['format_id']}"
                a_label = best_opus["acodec_label"]
            else:
                total_size = best_v["size_bytes"]
                exact = best_v["size_exact"]
                fmt_code = best_v["format_id"]
                a_label = "Auto"

            fps_suffix = f" · {best_v['fps']}fps" if best_v["fps"] and best_v["fps"] > 30 else ""
            container = "mp4" if (best_v["vcodec_label"] == "H.264" and a_label == "AAC") else "mkv"
            presets.append(
                {
                    "id": f"best-{h}",
                    "mode": "single",
                    "title": f"{h}p {best_v['quality_label']}{fps_suffix}",
                    "badge": "HIGHEST QUALITY"
                    if len(presets) == 0
                    else ("HDR" if best_v["hdr"] else "BEST STREAM"),
                    "format_code": fmt_code,
                    "container": container,
                    "video_codec": best_v["vcodec_label"],
                    "audio_codec": a_label,
                    "fps": best_v["fps"],
                    "hdr": best_v["hdr"],
                    "size_bytes": total_size,
                    "size_exact": exact,
                    "size_text": format_bytes(total_size, exact=exact),
                }
            )

        # Add H.264 + AAC MP4 compatibility preset for 1080p / 720p when primary was AV1/VP9
        if h in {1080, 720} and best_v["vcodec_label"] != "H.264":
            h264_v = next((v for v in candidates if v["vcodec_label"] == "H.264"), None)
            if h264_v and best_aac:
                comb = (
                    (h264_v["size_bytes"] + best_aac["size_bytes"])
                    if (h264_v["size_bytes"] and best_aac["size_bytes"])
                    else h264_v["size_bytes"]
                )
                exact = h264_v["size_exact"] and best_aac["size_exact"]
                presets.append(
                    {
                        "id": f"mp4-{h}",
                        "mode": "single",
                        "title": f"{h}p {h264_v['quality_label']} (MP4)",
                        "badge": "UNIVERSAL MP4",
                        "format_code": f"{h264_v['format_id']}+{best_aac['format_id']}",
                        "container": "mp4",
                        "video_codec": "H.264",
                        "audio_codec": best_aac["acodec_label"],
                        "fps": h264_v["fps"],
                        "hdr": False,
                        "size_bytes": comb,
                        "size_exact": exact,
                        "size_text": format_bytes(comb, exact=exact),
                    }
                )

    if audio_streams:
        top_a = audio_streams[0]
        presets.append(
            {
                "id": "audio-best",
                "mode": "audio",
                "title": f"Audio Only ({top_a['abr_text']})",
                "badge": "AUDIO EXTRACT",
                "format_code": top_a["format_id"],
                "container": "mp3",
                "video_codec": "None",
                "audio_codec": top_a["acodec_label"],
                "fps": None,
                "hdr": False,
                "size_bytes": top_a["size_bytes"],
                "size_exact": top_a["size_exact"],
                "size_text": top_a["size_text"],
            }
        )

    return presets, video_streams, audio_streams


def _extract_subtitle_catalog(payload: dict[str, Any]) -> dict[str, list[dict[str, str]]]:
    def convert(source: dict[str, Any], is_auto: bool) -> list[dict[str, str]]:
        items: list[dict[str, str]] = []
        for code, tracks in sorted(source.items()):
            if code == "live_chat":
                continue
            track_name = ""
            if isinstance(tracks, list) and tracks and isinstance(tracks[0], dict):
                track_name = tracks[0].get("name") or ""
            label = track_name or LANGUAGE_LABELS.get(code, code.upper())
            if is_auto and "auto" not in label.lower():
                label = f"{label} (Auto)"
            items.append({"code": code, "name": label})
        return items

    return {
        "manual": convert(payload.get("subtitles") or {}, is_auto=False),
        "auto": convert(payload.get("automatic_captions") or {}, is_auto=True)[:25],
    }


def inspect_media(
    url: str,
    config: dict[str, Any],
    toolchain: ToolchainInfo,
    *,
    auth_override: dict[str, str] | None = None,
) -> dict[str, Any]:
    """
    Fetch structured, human-friendly metadata, pre-paired quality presets,
    video/audio streams, subtitles, and playlist entries in a single yt-dlp call.
    """
    executable = toolchain.ytdlp_path or "yt-dlp"
    common = build_common_args(
        config,
        toolchain,
        is_playlist_or_batch=False,
        auth_override=auth_override,
    )
    cmd = [
        executable,
        *common,
        "--dump-single-json",
        "--flat-playlist",
        "--no-warnings",
        clean_user_input(url),
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=45,
    )
    if proc.returncode != 0:
        combined = f"{proc.stdout}\n{proc.stderr}".strip()
        issues = diagnose_ytdlp_output(combined)
        raise RuntimeError(
            json.dumps(
                {
                    "message": combined.splitlines()[-1] if combined else "Failed to inspect URL",
                    "issues": issues,
                    "raw": combined,
                }
            )
        )

    payload = json.loads(proc.stdout)
    is_playlist = payload.get("_type") == "playlist" or bool(payload.get("entries"))
    duration = payload.get("duration")

    presets, video_streams, audio_streams = _build_recommended_presets(
        payload.get("formats") or [],
        duration,
    )
    subtitles_catalog = _extract_subtitle_catalog(payload)

    entries = []
    if is_playlist:
        for idx, entry in enumerate(payload.get("entries") or [], start=1):
            e_dur = entry.get("duration")
            entries.append(
                {
                    "index": idx,
                    "id": entry.get("id", ""),
                    "title": entry.get("title") or f"Item {idx}",
                    "duration": e_dur,
                    "duration_text": format_duration(e_dur),
                    "url": entry.get("url") or entry.get("webpage_url") or "",
                }
            )

    return {
        "id": payload.get("id", ""),
        "title": payload.get("title", "Untitled"),
        "uploader": payload.get("uploader") or payload.get("channel") or "Unknown",
        "duration": duration,
        "duration_text": format_duration(duration),
        "upload_date_text": format_upload_date(payload.get("upload_date")),
        "view_count": payload.get("view_count"),
        "view_count_text": format_views(payload.get("view_count")),
        "thumbnail": payload.get("thumbnail") or "",
        "webpage_url": payload.get("webpage_url") or clean_user_input(url),
        "is_playlist": is_playlist,
        "entry_count": len(entries) if is_playlist else 1,
        "entries": entries[:100],
        "recommended_presets": presets,
        "video_streams": video_streams,
        "audio_streams": audio_streams,
        "subtitles_catalog": subtitles_catalog,
    }


def execute_ytdlp(
    args: list[str],
    toolchain: ToolchainInfo,
    *,
    on_line: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> ExecutionResult:
    """Execute yt-dlp with UTF-8 streaming output and optional cancellation."""
    executable = toolchain.ytdlp_path or "yt-dlp"
    cmd = [executable, "--newline", *args]
    lines: list[str] = []

    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )

    assert process.stdout is not None
    cancelled = False
    for raw_line in process.stdout:
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
            process.terminate()
            break
        clean_line = raw_line.rstrip("\r\n")
        lines.append(clean_line)
        if on_line is not None:
            on_line(clean_line)

    returncode = process.wait()
    issues = diagnose_ytdlp_output("\n".join(lines)) if returncode != 0 else []
    return ExecutionResult(
        returncode=returncode,
        output_lines=lines,
        issues=issues,
        cancelled=cancelled,
    )
