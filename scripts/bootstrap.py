"""Cross-platform OS-aware toolchain checker and installer launcher."""

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _probe(cmd: list[str]) -> str | None:
    try:
        res = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10
        )
        if res.returncode == 0:
            lines = [line.strip() for line in res.stdout.splitlines() if line.strip()]
            return lines[0] if lines else "detected"
    except Exception:
        pass
    return None


def print_status() -> bool:
    system = platform.system()
    print(f"OS: {system} ({platform.machine()})")

    deno_fallback = Path.home() / ".deno" / "bin" / ("deno.exe" if os.name == "nt" else "deno")
    uv_fallback = Path.home() / ".local" / "bin" / ("uv.exe" if os.name == "nt" else "uv")

    checks = [
        (
            "uv",
            shutil.which("uv") or (str(uv_fallback) if uv_fallback.is_file() else None),
            ["--version"],
        ),
        ("yt-dlp", shutil.which("yt-dlp"), ["--version"]),
        (
            "deno",
            shutil.which("deno") or (str(deno_fallback) if deno_fallback.is_file() else None),
            ["--version"],
        ),
        ("ffmpeg", shutil.which("ffmpeg"), ["-version"]),
        ("ffprobe", shutil.which("ffprobe"), ["-version"]),
        ("node", shutil.which("node"), ["--version"]),
    ]

    required_ok = True
    for name, path, args in checks:
        version = _probe([path, *args]) if path else None
        is_optional = name == "node"
        if version:
            print(f"  [OK]   {name:<8} -> {version} ({path})")
        else:
            tag = "OPT" if is_optional else "MISS"
            print(f"  [{tag}] {name:<8} -> not found")
            if not is_optional:
                required_ok = False
    return required_ok


def run_os_installer(with_node: bool = False) -> int:
    system = platform.system()
    scripts_dir = REPO_ROOT / "scripts"

    if system == "Windows":
        ps1 = scripts_dir / "install-tools.ps1"
        cmd = ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(ps1)]
        if with_node:
            cmd.append("-WithNode")
        return subprocess.call(cmd)

    if system in {"Linux", "Darwin"}:
        sh = scripts_dir / "install-tools.sh"
        cmd = ["bash", str(sh)]
        if with_node:
            cmd.append("--with-node")
        return subprocess.call(cmd)

    print(f"Unsupported OS: {system}")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Check or install RedlineDeck OS dependencies.")
    parser.add_argument(
        "--install", action="store_true", help="Run the OS-specific installer script"
    )
    parser.add_argument(
        "--with-node", action="store_true", help="Also install Node.js LTS for frontend builds"
    )
    args = parser.parse_args()

    ok = print_status()
    if args.install:
        return run_os_installer(with_node=args.with_node)
    if not ok:
        print("\nRun with --install to install missing dependencies automatically.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
