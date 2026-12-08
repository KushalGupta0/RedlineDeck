"""Unit tests for yt_downloader core modules."""

from pathlib import Path
from unittest.mock import patch

import pytest

from yt_downloader.config import ConfigStore, clean_user_input, validate_url
from yt_downloader.diagnostics import apply_recovery_strategy, diagnose_ytdlp_output
from yt_downloader.runner import (
    _build_recommended_presets,
    build_common_args,
    build_download_args,
    format_bytes,
    format_duration,
    get_subtitle_args,
    get_video_format_args,
    parse_progress_line,
)
from yt_downloader.toolchain import ToolchainInfo, is_windows_chromium_browser, parse_browser_name


def test_clean_user_input_strips_wrapping_quotes():
    assert clean_user_input('  "C:\\temp\\cookies.txt"  ') == r"C:\temp\cookies.txt"
    assert clean_user_input("'https://youtu.be/APVCgkqWcQ4'") == "https://youtu.be/APVCgkqWcQ4"


def test_validate_url():
    assert validate_url("https://www.youtube.com/watch?v=APVCgkqWcQ4")
    assert validate_url("https://youtu.be/APVCgkqWcQ4")
    assert validate_url("https://music.youtube.com/watch?v=APVCgkqWcQ4")
    assert validate_url("APVCgkqWcQ4")
    assert not validate_url("")
    assert not validate_url("not a url")


def test_browser_dpapi_detection():
    assert parse_browser_name("chrome:Profile 1") == "chrome"
    with patch("yt_downloader.toolchain.os.name", "nt"):
        assert is_windows_chromium_browser("chrome")
        assert is_windows_chromium_browser("edge:Default")
        assert not is_windows_chromium_browser("firefox")


def test_diagnose_ytdlp_output():
    sample = (
        "WARNING: HTTP Error 429: Too Many Requests\n"
        "WARNING: No supported JavaScript runtime could be found.\n"
        "ERROR: Sign in to confirm you're not a bot.\n"
        "ERROR: Failed to decrypt with DPAPI. See https://github.com/yt-dlp/yt-dlp/issues/10927"
    )
    assert diagnose_ytdlp_output(sample) == ["dpapi", "bot_check", "rate_limit", "js_runtime"]

    sub_err = (
        "ERROR: Unable to download video subtitles for 'en': HTTP Error 429: Too Many Requests"
    )
    assert diagnose_ytdlp_output(sub_err) == ["subtitle_rate_limit", "rate_limit"]


def test_apply_recovery_strategies(tmp_path: Path):
    cookie = tmp_path / "cookies.txt"
    cookie.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")

    base = [
        "--cookies-from-browser",
        "chrome",
        "--format",
        "398+251",
        "https://youtu.be/APVCgkqWcQ4",
    ]

    c_args = apply_recovery_strategy(base, "cookies_file", cookies_file=str(cookie))
    assert "--cookies-from-browser" not in c_args
    assert "--cookies" in c_args

    s_args = apply_recovery_strategy(base, "sleep_default_no_tv")
    assert "--no-cookies-from-browser" in s_args
    assert "youtube:player_client=default,-tv" in s_args

    f_args = apply_recovery_strategy(base, "best_format")
    assert "bv*+ba/b" in f_args
    assert "398+251" not in f_args

    ns_args = apply_recovery_strategy(
        [
            "--write-subs",
            "--write-auto-subs",
            "--sub-langs",
            "en",
            "--embed-subs",
            "https://youtu.be/APVCgkqWcQ4",
        ],
        "no_subtitles",
    )
    assert "--no-write-subs" in ns_args
    assert "--no-write-auto-subs" in ns_args
    assert "--write-auto-subs" not in ns_args
    assert "--embed-subs" not in ns_args

    with pytest.raises(ValueError, match="Cookies file not found"):
        apply_recovery_strategy(base, "cookies_file", cookies_file=str(tmp_path / "missing.txt"))


def test_build_common_and_download_args(tmp_path: Path):
    store = ConfigStore(str(tmp_path / "cfg.json"))
    toolchain = ToolchainInfo(
        ytdlp_path=r"C:\DevTools\yt-dlp\yt-dlp.EXE",
        ytdlp_version="2026.12.06",
        js_runtime_name="deno",
        js_runtime_path=r"C:\Users\pccva\.deno\bin\deno.EXE",
        ffmpeg_path=r"C:\ffmpeg\bin\ffmpeg.exe",
    )

    common = build_common_args(store.data, toolchain, is_playlist_or_batch=True)
    assert "--js-runtimes" in common
    assert r"deno:C:\Users\pccva\.deno\bin\deno.EXE" in common
    assert "--ffmpeg-location" in common
    assert "--sleep-requests" in common
    assert "--sleep-interval" in common

    args = build_download_args(
        mode="section",
        url="https://www.youtube.com/watch?v=APVCgkqWcQ4",
        config=store.data,
        toolchain=toolchain,
        output_dir=str(tmp_path),
        section_start="00:10",
        section_end="00:20",
        force_keyframes=True,
    )
    assert "--download-sections" in args
    assert "*00:10-00:20" in args
    assert "--force-keyframes-at-cuts" in args
    assert any("%(section_start)s-%(section_end)s" in a for a in args)


def test_video_format_and_subtitle_args():
    assert get_video_format_args("mkv") == ["--format", "bv*+ba/b", "--merge-output-format", "mkv"]
    assert get_video_format_args("mp4") == [
        "--format",
        "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b",
        "--merge-output-format",
        "mp4",
    ]
    subs_mkv = get_subtitle_args("mkv", subtitle_langs="en", embed=True)
    assert "--write-subs" in subs_mkv
    assert "--write-auto-subs" not in subs_mkv
    assert "--embed-subs" in subs_mkv
    assert "--convert-subs" in subs_mkv

    subs_auto = get_subtitle_args("mkv", subtitle_langs="en", embed=True, include_auto=True)
    assert "--write-auto-subs" in subs_auto

    subs_webm = get_subtitle_args("webm", subtitle_langs="en", embed=True)
    assert "--convert-subs" not in subs_webm


def test_parse_progress_line():
    parsed = parse_progress_line("[download]  42.5% of ~ 120.00MiB at  3.50MiB/s ETA 00:19")
    assert parsed == {
        "stage": "downloading",
        "percent": 42.5,
        "total": "120.00MiB",
        "speed": "3.50MiB/s",
        "eta": "00:19",
    }
    merger = parse_progress_line('[Merger] Merging formats into "out.mkv"')
    assert merger is not None
    assert merger["stage"] == "merging"


def test_human_friendly_formatting_and_presets():
    assert format_duration(3665) == "1h 01m 05s"
    assert format_bytes(104857600, exact=True) == "100.0 MB"
    assert format_bytes(104857600, exact=False) == "~100.0 MB"

    raw_formats = [
        {
            "format_id": "251",
            "ext": "webm",
            "vcodec": "none",
            "acodec": "opus",
            "abr": 128,
            "filesize": 10_000_000,
        },
        {
            "format_id": "140",
            "ext": "m4a",
            "vcodec": "none",
            "acodec": "mp4a.40.2",
            "abr": 128,
            "filesize": 9_000_000,
        },
        {
            "format_id": "399",
            "ext": "mp4",
            "vcodec": "av01.0.08M.08",
            "acodec": "none",
            "height": 1080,
            "fps": 60,
            "filesize": 90_000_000,
        },
        {
            "format_id": "137",
            "ext": "mp4",
            "vcodec": "avc1.640028",
            "acodec": "none",
            "height": 1080,
            "fps": 30,
            "filesize": 110_000_000,
        },
    ]
    presets, videos, audios = _build_recommended_presets(raw_formats, duration=600)
    assert len(videos) == 2
    assert len(audios) == 2
    assert presets[0]["format_code"] == "399+251"
    assert presets[0]["video_codec"] == "AV1"
    assert presets[0]["audio_codec"] == "Opus"
    assert presets[0]["container"] == "mkv"
    assert presets[0]["size_bytes"] == 100_000_000

    compat = next(p for p in presets if p["id"] == "mp4-1080")
    assert compat["format_code"] == "137+140"
    assert compat["container"] == "mp4"


def test_playlist_items_argument(tmp_path: Path):
    store = ConfigStore(str(tmp_path / "cfg.json"))
    tc = ToolchainInfo(ytdlp_path="yt-dlp")
    args = build_download_args(
        mode="playlist",
        url="https://www.youtube.com/playlist?list=PL123",
        config=store.data,
        toolchain=tc,
        output_dir=str(tmp_path),
        playlist_items="1,3,5",
    )
    idx = args.index("--playlist-items")
    assert args[idx + 1] == "1,3,5"
