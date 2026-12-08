"""External toolchain detection (yt-dlp, Deno/JS runtimes, FFmpeg/ffprobe) and DPAPI guards."""

import os
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

SUPPORTED_JS_RUNTIMES = ("deno", "node", "bun", "quickjs")

WINDOWS_CHROMIUM_DPAPI_BROWSERS = {
    "chrome",
    "edge",
    "brave",
    "chromium",
    "opera",
    "vivaldi",
    "whale",
}


@dataclass
class ToolchainInfo:
    """Snapshot of detected external binaries and versions."""

    ytdlp_path: Optional[str] = None
    ytdlp_version: Optional[str] = None
    js_runtime_name: Optional[str] = None
    js_runtime_path: Optional[str] = None
    js_runtime_version: Optional[str] = None
    ffmpeg_path: Optional[str] = None
    ffprobe_path: Optional[str] = None
    ffmpeg_version: Optional[str] = None

    @property
    def js_runtime(self) -> Optional[Tuple[str, str]]:
        if self.js_runtime_name and self.js_runtime_path:
            return (self.js_runtime_name, self.js_runtime_path)
        return None

    def to_dict(self) -> Dict[str, Optional[str]]:
        return asdict(self)


def parse_browser_name(browser_spec: str) -> str:
    """Extract base browser name from BROWSER[+KEYRING][:PROFILE][::CONTAINER]."""
    base = browser_spec.strip().lower()
    for sep in (":", "+"):
        if sep in base:
            base = base.split(sep, 1)[0]
    return base


def is_windows_chromium_browser(browser_spec: str) -> bool:
    """Return True on Windows when browser uses Chromium App-Bound Encryption."""
    return os.name == "nt" and parse_browser_name(browser_spec) in WINDOWS_CHROMIUM_DPAPI_BROWSERS


def _run_version_probe(cmd: list[str]) -> Optional[str]:
    """Run a version command safely and return its first non-empty line."""
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
            timeout=10,
        )
        lines = [line.strip() for line in res.stdout.splitlines() if line.strip()]
        return lines[0] if lines else None
    except Exception:
        return None


def detect_ytdlp() -> Optional[str]:
    """Locate the yt-dlp binary on PATH or common Windows install paths."""
    candidates = [
        shutil.which("yt-dlp"),
        r"C:\DevTools\yt-dlp\yt-dlp.exe" if os.name == "nt" else None,
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return candidate
    return shutil.which("yt-dlp")


def detect_js_runtime() -> Optional[Tuple[str, str]]:
    """Detect an available JS runtime (preferring Deno for yt-dlp EJS challenge solving)."""
    exe_suffix = ".exe" if os.name == "nt" else ""
    deno_candidates = [
        shutil.which("deno"),
        str(Path.home() / ".deno" / "bin" / f"deno{exe_suffix}"),
    ]
    for candidate in deno_candidates:
        if candidate and os.path.isfile(candidate):
            return ("deno", candidate)

    for runtime in SUPPORTED_JS_RUNTIMES[1:]:
        found = shutil.which(runtime)
        if found:
            return (runtime, found)
    return None


def detect_ffmpeg() -> Tuple[Optional[str], Optional[str]]:
    """Locate ffmpeg and ffprobe executables."""
    return (shutil.which("ffmpeg"), shutil.which("ffprobe"))


def detect_toolchain() -> ToolchainInfo:
    """Probe yt-dlp, JS runtime (Deno), and FFmpeg/ffprobe in the current environment."""
    info = ToolchainInfo()
    info.ytdlp_path = detect_ytdlp()
    if info.ytdlp_path:
        info.ytdlp_version = _run_version_probe([info.ytdlp_path, "--version"])

    js_rt = detect_js_runtime()
    if js_rt:
        info.js_runtime_name, info.js_runtime_path = js_rt
        info.js_runtime_version = _run_version_probe([info.js_runtime_path, "--version"]) or "detected"

    info.ffmpeg_path, info.ffprobe_path = detect_ffmpeg()
    if info.ffmpeg_path:
        info.ffmpeg_version = _run_version_probe([info.ffmpeg_path, "-version"]) or "detected"

    return info
