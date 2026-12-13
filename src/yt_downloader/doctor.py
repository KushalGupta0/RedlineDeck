"""Platform-aware environment and readiness diagnostics for `rld doctor`."""

from __future__ import annotations

import os
import platform
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

from yt_downloader.config import is_termux, normalize_path
from yt_downloader.models import SCHEMA_VERSION
from yt_downloader.toolchain import ToolchainInfo, detect_toolchain, is_windows_chromium_browser


def _detect_platform_label() -> str:
    if is_termux():
        return "termux"
    if platform.system() == "Linux" and "microsoft" in platform.release().lower():
        return "wsl"
    return platform.system().lower()


def _detect_install_method() -> str:
    exe = sys.executable.lower()
    if "pipx" in exe:
        return "pipx"
    if ".venv" in exe or "uv" in exe:
        return "uv/venv"
    return "pip/system"


def _check_writable(directory: Path) -> bool:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / ".rld_write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _platform_fix(tool: str, plat: str) -> str:
    fixes: dict[str, dict[str, str]] = {
        "yt-dlp": {
            "windows": "winget install yt-dlp.yt-dlp  (or run scripts\\install-tools.ps1)",
            "termux": "pip install -U 'yt-dlp[default]'  (or run scripts/install-termux.sh)",
            "darwin": "brew install yt-dlp",
        },
        "ffmpeg": {
            "windows": "winget install Gyan.FFmpeg  (or run scripts\\install-tools.ps1)",
            "termux": "pkg install ffmpeg",
            "darwin": "brew install ffmpeg",
        },
        "js_runtime": {
            "windows": "winget install DenoLand.Deno  (optional but recommended for YouTube)",
            "termux": "Optional on Android; use fallback clients if unavailable",
            "darwin": "brew install deno",
        },
    }
    tool_map = fixes.get(tool, {})
    return tool_map.get(
        plat, f"Install {tool} via your package manager or scripts/install-tools.sh"
    )


def run_doctor(
    config: dict[str, Any],
    *,
    toolchain: ToolchainInfo | None = None,
    check_network: bool = True,
) -> dict[str, Any]:
    """Run readiness diagnostics and return a structured JSON report."""
    tc = toolchain or detect_toolchain()
    plat = _detect_platform_label()
    checks: list[dict[str, Any]] = []

    # 1. Python
    checks.append(
        {
            "name": "python",
            "status": "ok" if sys.version_info >= (3, 10) else "fail",
            "detail": f"{platform.python_version()} ({_detect_install_method()})",
            "fix": "" if sys.version_info >= (3, 10) else "Upgrade to Python 3.10+",
        }
    )

    # 2. yt-dlp
    checks.append(
        {
            "name": "yt-dlp",
            "status": "ok" if tc.ytdlp_path and tc.ytdlp_version else "fail",
            "detail": f"{tc.ytdlp_version} ({tc.ytdlp_path})" if tc.ytdlp_path else "not found",
            "fix": "" if tc.ytdlp_path else _platform_fix("yt-dlp", plat),
        }
    )

    # 3. FFmpeg & ffprobe
    ff_ok = bool(tc.ffmpeg_path and tc.ffprobe_path)
    checks.append(
        {
            "name": "ffmpeg",
            "status": "ok" if ff_ok else "fail",
            "detail": tc.ffmpeg_version or "not found",
            "fix": "" if ff_ok else _platform_fix("ffmpeg", plat),
        }
    )

    # 4. JS Runtime (Optional per v2 spec!)
    checks.append(
        {
            "name": "js_runtime",
            "status": "ok" if tc.js_runtime_path else "warn",
            "detail": (
                f"{tc.js_runtime_name} ({tc.js_runtime_version})"
                if tc.js_runtime_path
                else "not found (optional, YouTube formats may be limited)"
            ),
            "fix": "" if tc.js_runtime_path else _platform_fix("js_runtime", plat),
        }
    )

    # 5. Output & cache directory writability
    out_dir = Path(normalize_path(str(config.get("default_download_path", "."))))
    cache_dir = Path(
        normalize_path(str(config.get("cache_dir", Path.home() / ".cache" / "redlinedeck")))
    )
    checks.append(
        {
            "name": "output_dir",
            "status": "ok" if _check_writable(out_dir) else "fail",
            "detail": str(out_dir),
            "fix": "" if _check_writable(out_dir) else f"Ensure write permission on {out_dir}",
        }
    )
    checks.append(
        {
            "name": "cache_dir",
            "status": "ok" if _check_writable(cache_dir) else "fail",
            "detail": str(cache_dir),
            "fix": "" if _check_writable(cache_dir) else f"Ensure write permission on {cache_dir}",
        }
    )

    # 6. Termux shared storage check
    if plat == "termux":
        shared = Path("/storage/emulated/0")
        has_storage = shared.exists() and os.access(shared, os.W_OK)
        checks.append(
            {
                "name": "termux_storage",
                "status": "ok" if has_storage else "warn",
                "detail": "granted" if has_storage else "shared storage not accessible",
                "fix": "" if has_storage else "Run: termux-setup-storage",
            }
        )

    # 7. Cookies file presence & staleness (never reads/logs contents!)
    auth_mode = str(config.get("auth_mode", "none"))
    cookies_file = normalize_path(str(config.get("cookies_file", "")))
    if auth_mode == "cookies_file" or cookies_file:
        cpath = Path(cookies_file) if cookies_file else None
        if cpath and cpath.is_file():
            age_days = (time.time() - cpath.stat().st_mtime) / 86400.0
            stale = age_days > 14.0
            checks.append(
                {
                    "name": "cookies",
                    "status": "warn" if stale else "ok",
                    "detail": f"present ({age_days:.1f} days old)",
                    "fix": "Re-export fresh cookies.txt if downloads hit bot checks"
                    if stale
                    else "",
                }
            )
        else:
            checks.append(
                {
                    "name": "cookies",
                    "status": "warn",
                    "detail": "configured cookies_file missing",
                    "fix": "Update cookies_file path or disable cookies auth",
                }
            )
    elif auth_mode == "browser":
        browser = str(config.get("cookies_browser", ""))
        dpapi = is_windows_chromium_browser(browser)
        checks.append(
            {
                "name": "cookies",
                "status": "warn" if dpapi else "ok",
                "detail": f"browser={browser}",
                "fix": "Use cookies.txt or Firefox on Windows (Chrome DPAPI #10927)"
                if dpapi
                else "",
            }
        )

    # 8. Optional YouTube network reachability check
    if check_network:
        net_ok = False
        net_detail = "unreachable"
        try:
            req = urllib.request.Request("https://www.youtube.com/generate_204", method="HEAD")
            with urllib.request.urlopen(req, timeout=4) as resp:
                net_ok = resp.status < 400
                net_detail = f"HTTP {resp.status}"
        except Exception as exc:
            net_detail = str(exc)
        checks.append(
            {
                "name": "network",
                "status": "ok" if net_ok else "warn",
                "detail": net_detail,
                "fix": "" if net_ok else "Check internet / DNS / proxy settings",
            }
        )

    required_ok = all(c["status"] != "fail" for c in checks)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": required_ok,
        "platform": plat,
        "checks": checks,
    }
