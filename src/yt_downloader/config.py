"""Configuration management, path helpers, and URL validation."""

from __future__ import annotations

import contextlib
import json
import os
import re
from pathlib import Path
from typing import Any

import yaml

SUPPORTED_EMBED_SUBS_CONTAINERS = {"mp4", "mkv", "webm"}
SUPPORTED_EMBED_THUMBNAIL_CONTAINERS = {"mp4", "mkv", "mp3", "m4a", "opus", "flac"}
VIDEO_CONTAINERS = ("mkv", "mp4", "webm", "avi")
AUDIO_FORMATS = ("mp3", "opus", "m4a", "flac", "wav")


def is_termux() -> bool:
    """Return True when running inside Termux on Android."""
    return "TERMUX_VERSION" in os.environ or Path("/data/data/com.termux").exists()


def default_platform_download_dir() -> str:
    """Resolve sensible default download folder per platform."""
    if is_termux():
        shared_music = Path("/storage/emulated/0/Music/RedlineDeck")
        if Path("/storage/emulated/0").exists():
            return str(shared_music)
        return str(Path.home() / "Music" / "RedlineDeck")
    return str(Path.home() / "Downloads" / "YouTube")


def default_cache_dir() -> Path:
    """Resolve platform cache directory for full-length sources and manifests."""
    env_dir = os.environ.get("REDLINEDECK_CACHE_DIR")
    if env_dir:
        return Path(normalize_path(env_dir))
    return Path.home() / ".cache" / "redlinedeck"


def get_default_config() -> dict[str, Any]:
    """Return a fresh copy of the default configuration dictionary."""
    return {
        "default_download_path": default_platform_download_dir(),
        "default_audio_format": "mp3",
        "default_video_format": "mkv",
        "use_sponsorblock": False,
        "embed_thumbnails": True,
        "embed_subtitles": True,
        "include_auto_subtitles": False,
        "subtitle_langs": "en",
        "auth_mode": "none",  # "none" | "cookies_file" | "browser"
        "cookies_file": "",
        "cookies_browser": "",
        "use_rate_limit_protection": True,
        "sleep_requests": 0.75,
        "playlist_sleep_min": 3,
        "playlist_sleep_max": 8,
        "youtube_player_client": "auto",  # "auto" or e.g. "default,-tv"
        "use_remote_ejs": False,
        "cache_dir": str(default_cache_dir()),
        "profiles": {},
    }


def clean_user_input(value: str) -> str:
    """Strip whitespace and accidental wrapping quotes (e.g., Windows Copy as path)."""
    cleaned = value.strip()
    if len(cleaned) >= 2 and (
        (cleaned.startswith('"') and cleaned.endswith('"'))
        or (cleaned.startswith("'") and cleaned.endswith("'"))
    ):
        cleaned = cleaned[1:-1].strip()
    return cleaned


def normalize_path(raw_path: str) -> str:
    """Clean quotes, expand environment variables, and expand user home directory."""
    cleaned = clean_user_input(raw_path)
    if not cleaned:
        return ""
    return os.path.expandvars(os.path.expanduser(cleaned))


def is_youtube_url(url: str) -> bool:
    """Return True when the URL is a recognized YouTube URL or 11-character video ID."""
    cleaned = clean_user_input(url)
    if not cleaned:
        return False
    youtube_patterns = (
        r"^https?://(?:www\.|m\.|music\.)?youtube\.com/.+",
        r"^https?://(?:www\.)?youtube-nocookie\.com/.+",
        r"^https?://youtu\.be/.+",
    )
    if any(re.search(pattern, cleaned, re.IGNORECASE) for pattern in youtube_patterns):
        return True
    return bool(re.fullmatch(r"[A-Za-z0-9_-]{11}", cleaned))


def validate_url(url: str) -> bool:
    """Validate YouTube URLs, bare video IDs, or general HTTP(S) URLs supported by yt-dlp."""
    cleaned = clean_user_input(url)
    if not cleaned:
        return False
    if is_youtube_url(cleaned):
        return True
    return bool(re.match(r"^https?://\S+", cleaned, re.IGNORECASE))


def ensure_directory(path: str) -> bool:
    """Create a directory (and parents) if it does not already exist."""
    try:
        Path(path).mkdir(parents=True, exist_ok=True)
        return True
    except OSError:
        return False


def resolve_config_path(explicit_path: str | None = None) -> Path:
    """Resolve the persistent JSON config path in the project root."""
    if explicit_path is not None:
        return Path(explicit_path)
    project_root = Path(__file__).resolve().parents[2]
    return project_root / "ytdl_config.json"


class ConfigStore:
    """Persistent JSON configuration store."""

    def __init__(self, config_path: str | None = None):
        self.path = resolve_config_path(config_path)
        self.data: dict[str, Any] = self.load()

    def load(self) -> dict[str, Any]:
        """Load JSON or YAML configuration from disk and merge missing default keys."""
        defaults = get_default_config()
        with contextlib.suppress(Exception):
            if self.path.exists():
                text = self.path.read_text(encoding="utf-8")
                if self.path.suffix.lower() in {".yaml", ".yml"}:
                    loaded = yaml.safe_load(text)
                else:
                    loaded = json.loads(text)
                if isinstance(loaded, dict):
                    for key, value in defaults.items():
                        loaded.setdefault(key, value)
                    return loaded
        return defaults

    def save(self) -> None:
        """Persist current configuration to disk (JSON or YAML)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as handle:
            if self.path.suffix.lower() in {".yaml", ".yml"}:
                yaml.safe_dump(self.data, handle, sort_keys=False)
            else:
                json.dump(self.data, handle, indent=2)

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        """Apply partial updates for recognized keys and persist."""
        defaults = get_default_config()
        for key, value in patch.items():
            if key in defaults:
                self.data[key] = value
        self.save()
        return dict(self.data)
