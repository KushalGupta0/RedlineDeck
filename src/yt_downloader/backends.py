"""Swappable downloader backend interface and yt-dlp implementation."""

from __future__ import annotations

import subprocess
import sys
import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import Path
from typing import Any

from yt_downloader.metadata import extract_metadata as _extract_metadata
from yt_downloader.runner import ExecutionResult, execute_ytdlp, inspect_media
from yt_downloader.toolchain import ToolchainInfo, detect_toolchain


class DownloaderBackend(ABC):
    """Abstract interface isolating extraction backends (e.g., yt-dlp) from orchestrators."""

    name: str = "abstract"

    @abstractmethod
    def version(self) -> str | None:
        """Return the installed backend version string."""

    @abstractmethod
    def capabilities(self) -> dict[str, Any]:
        """Return backend capabilities and runtime dependencies."""

    @abstractmethod
    def inspect(self, url: str, config: dict[str, Any]) -> dict[str, Any]:
        """Inspect a source URL and return structured metadata."""

    @abstractmethod
    def download(
        self,
        args: list[str],
        *,
        on_line: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> ExecutionResult:
        """Execute a download using backend-specific argument list."""

    @abstractmethod
    def update(self, pin: str | None = None) -> tuple[bool, str]:
        """Upgrade or pin the backend version."""


class YtDlpBackend(DownloaderBackend):
    """yt-dlp backend wrapping ToolchainInfo, inspect_media, and execute_ytdlp."""

    name = "yt-dlp"

    def __init__(self, toolchain: ToolchainInfo | None = None):
        self.toolchain = toolchain or detect_toolchain()

    def refresh_toolchain(self) -> ToolchainInfo:
        self.toolchain = detect_toolchain()
        return self.toolchain

    def version(self) -> str | None:
        return self.toolchain.ytdlp_version

    def capabilities(self) -> dict[str, Any]:
        return {
            "backend": self.name,
            "version": self.toolchain.ytdlp_version,
            "executable": self.toolchain.ytdlp_path,
            "js_runtime": self.toolchain.js_runtime_name,
            "js_runtime_version": self.toolchain.js_runtime_version,
            "ffmpeg": self.toolchain.ffmpeg_path is not None,
            "ffprobe": self.toolchain.ffprobe_path is not None,
        }

    def inspect(self, url: str, config: dict[str, Any]) -> dict[str, Any]:
        return inspect_media(url, config, self.toolchain)

    def extract_metadata(
        self,
        url: str,
        config: dict[str, Any],
        *,
        deep: bool = True,
        include_thumbnails: bool = False,
        embed_thumbnails_base64: bool = False,
        output_dir: str | Path | None = None,
        playlist_items: str | None = None,
    ) -> dict[str, Any]:
        return _extract_metadata(
            url,
            config,
            self.toolchain,
            deep=deep,
            include_thumbnails=include_thumbnails,
            embed_thumbnails_base64=embed_thumbnails_base64,
            output_dir=output_dir,
            playlist_items=playlist_items,
        )

    def download(
        self,
        args: list[str],
        *,
        on_line: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> ExecutionResult:
        return execute_ytdlp(args, self.toolchain, on_line=on_line, cancel_event=cancel_event)

    def update(self, pin: str | None = None) -> tuple[bool, str]:
        exe = self.toolchain.ytdlp_path
        if not exe:
            return (False, "yt-dlp executable not found.")

        cmd = [exe, "--update-to", pin] if pin else [exe, "-U"]

        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        combined = f"{res.stdout}\n{res.stderr}".strip()
        if res.returncode == 0:
            self.refresh_toolchain()
            return (True, combined or f"yt-dlp updated ({self.version()})")

        # Fallback for pip-installed yt-dlp when self-update says use pip
        if "pip" in combined.lower() or "installed" in combined.lower():
            pkg = f"yt-dlp=={pin}" if pin else "yt-dlp[default]"
            pip_res = subprocess.run(
                [sys.executable, "-m", "pip", "install", "--upgrade", pkg],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if pip_res.returncode == 0:
                self.refresh_toolchain()
                return (True, f"Updated via pip ({self.version()})")
            return (False, pip_res.stderr.strip() or combined)

        return (False, combined or "yt-dlp update failed")
