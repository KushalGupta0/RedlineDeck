"""Provenance sidecar writer for processed media outputs."""

from __future__ import annotations

import json
import platform
import time
from pathlib import Path
from typing import Any

from yt_downloader.models import SCHEMA_VERSION
from yt_downloader.toolchain import ToolchainInfo


def sidecar_path_for(output_path: Path) -> Path:
    """Return the sidecar provenance JSON path next to an output file."""
    return output_path.with_name(f"{output_path.stem}.redline.json")


def write_sidecar(
    output_path: Path,
    *,
    sources: list[dict[str, Any]],
    toolchain: ToolchainInfo,
    profile: str | None,
    stages: list[str],
) -> Path:
    """
    Write a secrets-free provenance sidecar next to output_path recording
    source URLs, video IDs, time ranges, tool versions, profile, and stages.
    """
    target = sidecar_path_for(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "created_at": time.time(),
        "output_file": str(output_path),
        "sources": sources,
        "profile": profile,
        "stages_applied": stages,
        "tool_versions": {
            "python": platform.python_version(),
            "yt_dlp": toolchain.ytdlp_version,
            "ffmpeg": toolchain.ffmpeg_version,
            "js_runtime": toolchain.js_runtime_name,
            "js_runtime_version": toolchain.js_runtime_version,
        },
    }
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return target
