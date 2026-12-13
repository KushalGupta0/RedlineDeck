"""Built-in configuration profiles and layered option resolution."""

from __future__ import annotations

from typing import Any

from yt_downloader.config import get_default_config
from yt_downloader.models import ValidationError

BUILTIN_PROFILES: dict[str, dict[str, Any]] = {
    "remix": {
        "audio_format": "wav",
        "sample_rate": 44100,
        "channels": 2,
        "normalize_lufs": -14.0,
        "embed_thumbnails": False,
        "embed_subtitles": False,
    },
    "podcast": {
        "audio_format": "mp3",
        "bitrate": "128k",
        "embed_chapters": True,
        "embed_thumbnails": True,
        "embed_subtitles": False,
    },
    "archive": {
        "audio_format": "flac",
        "video_format": "mkv",
        "keep_source": True,
        "embed_subtitles": True,
        "embed_thumbnails": True,
    },
}


def list_profiles(config: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return all built-in profiles merged with any user-defined profiles from config."""
    merged: dict[str, dict[str, Any]] = {k: dict(v) for k, v in BUILTIN_PROFILES.items()}
    custom = config.get("profiles") or {}
    if isinstance(custom, dict):
        for name, values in custom.items():
            if isinstance(values, dict):
                base = dict(merged.get(name, {}))
                base.update(values)
                merged[str(name)] = base
    return merged


def get_profile(name: str, config: dict[str, Any]) -> dict[str, Any]:
    """Fetch a single profile by name or raise ValidationError."""
    profiles = list_profiles(config)
    if name not in profiles:
        available = ", ".join(sorted(profiles))
        raise ValidationError(f"Unknown profile '{name}'. Available profiles: {available}")
    return profiles[name]


def resolve_effective_options(
    *,
    config: dict[str, Any],
    profile_name: str | None = None,
    job_options: dict[str, Any] | None = None,
    cli_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Resolve effective runtime options in strict precedence order:
    built-in defaults -> config file -> profile -> job file -> CLI flags.
    """
    resolved = get_default_config()

    for key, value in config.items():
        if value is not None:
            resolved[key] = value

    # Normalize config aliases into canonical option keys
    resolved.setdefault("audio_format", resolved.get("default_audio_format", "mp3"))
    resolved.setdefault("video_format", resolved.get("default_video_format", "mkv"))

    if profile_name:
        prof = get_profile(profile_name, config)
        for key, value in prof.items():
            if value is not None:
                resolved[key] = value

    if job_options:
        for key, value in job_options.items():
            if value is not None:
                resolved[key] = value

    if cli_overrides:
        for key, value in cli_overrides.items():
            if value is not None:
                resolved[key] = value

    # Keep ConfigStore keys synchronized with resolved overrides
    if "audio_format" in resolved:
        resolved["default_audio_format"] = resolved["audio_format"]
    if "video_format" in resolved:
        resolved["default_video_format"] = resolved["video_format"]

    return resolved
