"""Interactive terminal CLI for yt-downloader."""

import argparse
import contextlib
import io
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from yt_downloader.config import (
    AUDIO_FORMATS,
    VIDEO_CONTAINERS,
    ConfigStore,
    clean_user_input,
    ensure_directory,
    normalize_path,
    validate_url,
)
from yt_downloader.diagnostics import ISSUE_DETAILS, apply_recovery_strategy
from yt_downloader.metadata import export_metadata, extract_metadata
from yt_downloader.runner import build_common_args, build_download_args, execute_ytdlp
from yt_downloader.toolchain import ToolchainInfo, detect_toolchain, is_windows_chromium_browser

for _stream in (sys.stdout, sys.stderr):
    if isinstance(_stream, io.TextIOWrapper):
        with contextlib.suppress(Exception):
            _stream.reconfigure(encoding="utf-8", errors="replace")

try:
    from colorama import Fore, Style, init

    init(autoreset=True)
    COLORS_AVAILABLE = True
except ImportError:

    class _MockColor:
        def __getattr__(self, _name: str) -> str:
            return ""

    Fore = Style = _MockColor()
    COLORS_AVAILABLE = False


class YouTubeDownloaderCLI:
    """Thin interactive CLI menu over the modular yt_downloader core."""

    def __init__(self, config_path: str | None = None, check_tools_on_init: bool = True):
        self.store = ConfigStore(config_path)
        self.config: dict[str, Any] = self.store.data
        self.toolchain: ToolchainInfo = ToolchainInfo()
        if check_tools_on_init:
            self.check_environment()

    def check_environment(self) -> None:
        self.toolchain = detect_toolchain()
        if not self.toolchain.ytdlp_path or not self.toolchain.ytdlp_version:
            self.print_error(
                'yt-dlp not found! Install via winget or: pip install "yt-dlp[default]"'
            )
            sys.exit(1)
        self.print_success(
            f"yt-dlp found: {self.toolchain.ytdlp_version} ({self.toolchain.ytdlp_path})"
        )

        if self.toolchain.js_runtime:
            self.print_success(
                f"JS runtime ({self.toolchain.js_runtime_name}): "
                f"{self.toolchain.js_runtime_version} ({self.toolchain.js_runtime_path})"
            )
        else:
            self.print_warning(
                "No JavaScript runtime found; YouTube EJS extraction may drop formats."
            )

        if self.toolchain.ffmpeg_path:
            ffprobe_ok = "ok" if self.toolchain.ffprobe_path else "missing"
            self.print_success(f"FFmpeg: {self.toolchain.ffmpeg_version} | ffprobe: {ffprobe_ok}")
        else:
            self.print_warning("FFmpeg not found on PATH; merging and embedding may fail.")

    def print_header(self, text: str) -> None:
        bar = "=" * 64
        if COLORS_AVAILABLE:
            print(f"\n{Fore.CYAN}{Style.BRIGHT}{bar}\n{text:^64}\n{bar}{Style.RESET_ALL}")
        else:
            print(f"\n{bar}\n{text:^64}\n{bar}")

    def print_success(self, text: str) -> None:
        print(f"{Fore.GREEN}✓ {text}{Style.RESET_ALL}" if COLORS_AVAILABLE else f"✓ {text}")

    def print_error(self, text: str) -> None:
        print(f"{Fore.RED}✗ {text}{Style.RESET_ALL}" if COLORS_AVAILABLE else f"✗ {text}")

    def print_warning(self, text: str) -> None:
        print(f"{Fore.YELLOW}⚠ {text}{Style.RESET_ALL}" if COLORS_AVAILABLE else f"⚠ {text}")

    def print_info(self, text: str) -> None:
        prefix = "\u2139"
        print(
            f"{Fore.BLUE}{prefix} {text}{Style.RESET_ALL}"
            if COLORS_AVAILABLE
            else f"{prefix} {text}"
        )

    def get_input(self, prompt: str) -> str:
        if COLORS_AVAILABLE:
            return input(f"{Fore.YELLOW}> {prompt}: {Style.RESET_ALL}").strip()
        return input(f"> {prompt}: ").strip()

    def get_clean_input(self, prompt: str) -> str:
        return clean_user_input(self.get_input(prompt))

    def get_path_input(self, prompt: str, default: str = "") -> str:
        raw = self.get_input(prompt)
        return normalize_path(raw) if raw else default

    def _guard_chromium_auth(self, browser: str) -> dict[str, str] | None:
        """Handle Windows Chromium DPAPI warning interactively."""
        if not is_windows_chromium_browser(browser):
            return {"mode": "browser", "cookies_file": "", "cookies_browser": browser}

        self.print_warning(
            f"'{browser}' on Windows uses Chromium App-Bound Encryption "
            "(DPAPI error, yt-dlp #10927)."
        )
        print(
            "  1. Use an exported cookies.txt file\n"
            "  2. Use Firefox (--cookies-from-browser firefox)\n"
            "  3. Skip cookies\n"
            "  4. Try anyway"
        )
        choice = self.get_input("Choose (1-4, default: 1)") or "1"
        if choice == "1":
            path = self.get_path_input("Enter path to cookies.txt")
            if path and os.path.isfile(path):
                return {"mode": "cookies_file", "cookies_file": path, "cookies_browser": ""}
            return None
        if choice == "2":
            return {"mode": "browser", "cookies_file": "", "cookies_browser": "firefox"}
        if choice == "3":
            return {"mode": "none", "cookies_file": "", "cookies_browser": ""}
        return {"mode": "browser", "cookies_file": "", "cookies_browser": browser}

    def _offer_recovery(self, args: list[str], issues: list[str]) -> list[str] | None:
        print()
        for code in issues:
            info = ISSUE_DETAILS.get(code)
            if info:
                self.print_error(f"{info['title']}: {info['message']}")

        print("\nRecovery options:")
        print("  1. Retry with cookies.txt file")
        print("  2. Retry with Firefox cookies")
        print("  3. Retry with strong sleep (-t sleep) & 'default,-tv' client")
        print("  4. Retry with fallback automatic best format (bv*+ba/b)")
        print("  5. Retry with remote EJS components (ejs:github)")
        print("  6. Retry without subtitles (skips timedtext 429)")
        print("  0. Cancel")

        choice = self.get_input("Select recovery action (0-6)")
        if choice == "1":
            path = self.get_path_input("Enter path to cookies.txt")
            if not path or not os.path.isfile(path):
                self.print_error(f"Cookies file not found: {path}")
                return None
            if (
                self.get_input("Save cookies.txt to default settings? (y/n, default: y)").lower()
                != "n"
            ):
                self.store.update({"auth_mode": "cookies_file", "cookies_file": path})
            return apply_recovery_strategy(args, "cookies_file", cookies_file=path)
        strategy_map = {
            "2": "firefox",
            "3": "sleep_default_no_tv",
            "4": "best_format",
            "5": "remote_ejs",
            "6": "no_subtitles",
        }
        strategy = strategy_map.get(choice)
        return apply_recovery_strategy(args, strategy) if strategy else None

    def run_ytdlp(
        self, args: list[str], success_message: str = "Completed!", allow_recovery: bool = True
    ) -> bool:
        current = list(args)
        while True:
            exe = self.toolchain.ytdlp_path or "yt-dlp"
            cmd_str = (
                subprocess.list2cmdline([exe, *current])
                if os.name == "nt"
                else " ".join([exe, *current])
            )
            self.print_info(f"Executing: {cmd_str}\n")
            res = execute_ytdlp(current, self.toolchain, on_line=print)
            if res.ok:
                self.print_success(success_message)
                return True

            self.print_error(f"yt-dlp failed with exit code {res.returncode}")
            if not allow_recovery or not res.issues:
                return False
            retry_args = self._offer_recovery(current, res.issues)
            if retry_args is None:
                return False
            current = retry_args

    def _prompt_output_dir(self) -> str | None:
        out = self.get_path_input(
            f"Output folder (default: {self.config['default_download_path']})",
            self.config["default_download_path"],
        )
        if not ensure_directory(out):
            self.print_error(f"Failed to create directory: {out}")
            return None
        return out

    def _active_auth_override(self) -> dict[str, str] | None:
        if self.config.get("auth_mode") == "browser" and is_windows_chromium_browser(
            self.config.get("cookies_browser", "")
        ):
            return self._guard_chromium_auth(self.config["cookies_browser"])
        return None

    def show_main_menu(self) -> None:
        self.print_header("🎬 YouTube Video Downloader CLI")
        items = [
            "📥 Download Full Playlist (Highest Quality + Subtitles + Thumbnail)",
            "🎚️ Download Playlist in Custom Quality",
            "🎞️ Download Single Video (Highest or Custom Quality)",
            "🎧 Download Audio Only (MP3/Opus/M4A/FLAC)",
            "📄 List All Available Formats & Subtitles",
            "📂 Batch Download from Text File",
            "🔐 Download / Configure Cookies Authentication",
            "⏲️ Download Specific Time Range",
            "🧠 Advanced Options",
            "🔁 Resume Incomplete Downloads",
            "🌐 Launch Local Neobrutalism Web UI",
            "📝 Extract Video / Playlist Metadata Report (AI & Analyser)",
        ]
        for idx, label in enumerate(items, start=1):
            print(f"{idx:2d}. {label}")
        exit_prefix = Fore.RED if COLORS_AVAILABLE else ""
        exit_suffix = Style.RESET_ALL if COLORS_AVAILABLE else ""
        print(f"{exit_prefix} 0. ❌ Exit{exit_suffix}\n")

        rt = (
            f"{self.toolchain.js_runtime_name} ({self.toolchain.js_runtime_version})"
            if self.toolchain.js_runtime
            else "none"
        )
        guard_label = "ON" if self.config.get("use_rate_limit_protection", True) else "OFF"
        print(
            f"  Path: {self.config['default_download_path']} | "
            f"Video: {self.config['default_video_format']} | "
            f"Audio: {self.config['default_audio_format']}"
        )
        print(
            f"  JS runtime: {rt} | Auth: {self.config.get('auth_mode', 'none')} | "
            f"429 Guard: {guard_label}"
        )

    def download_playlist(self, custom: bool = False) -> None:
        self.print_header("🎚️ Playlist Custom Quality" if custom else "📥 Download Full Playlist")
        url = self.get_clean_input("Enter playlist URL")
        if not validate_url(url):
            self.print_error("Invalid URL!")
            return

        custom_fmt = None
        if custom:
            probe = build_common_args(
                self.config, self.toolchain, auth_override=self._active_auth_override()
            )
            if not self.run_ytdlp([*probe, "-F", "--playlist-items", "1", url], "Formats fetched."):
                return
            custom_fmt = self.get_clean_input("Enter format code (e.g., 398+251)")
            if not custom_fmt:
                self.print_error("Format code required!")
                return

        out = self._prompt_output_dir()
        if not out:
            return
        embed_subs = (
            self.get_input("Embed subtitles? (y/n, default: y)").lower() != "n" if custom else None
        )
        args = build_download_args(
            mode="playlist",
            url=url,
            config=self.config,
            toolchain=self.toolchain,
            output_dir=out,
            custom_format=custom_fmt,
            embed_subtitles=embed_subs,
            auth_override=self._active_auth_override(),
            skip_chromium_dpapi_guard=True,
        )
        self.run_ytdlp(args, "Playlist download completed!")

    def download_single(self) -> None:
        self.print_header("🎞️ Download Single Video")
        url = self.get_clean_input("Enter video URL")
        if not validate_url(url):
            self.print_error("Invalid URL!")
            return

        custom_fmt = None
        if self.get_input("Choose quality: (1) Highest (2) Custom [default: 1]") == "2":
            probe = build_common_args(
                self.config, self.toolchain, auth_override=self._active_auth_override()
            )
            if not self.run_ytdlp([*probe, "-F", url], "Formats fetched."):
                return
            custom_fmt = self.get_clean_input("Enter format code (e.g., 398+251)")
            if not custom_fmt:
                self.print_error("Format code required!")
                return

        out = self._prompt_output_dir()
        if not out:
            return
        args = build_download_args(
            mode="single",
            url=url,
            config=self.config,
            toolchain=self.toolchain,
            output_dir=out,
            custom_format=custom_fmt,
            auth_override=self._active_auth_override(),
            skip_chromium_dpapi_guard=True,
        )
        self.run_ytdlp(args, "Video download completed!")

    def download_audio(self) -> None:
        self.print_header("🎧 Download Audio Only")
        url = self.get_clean_input("Enter video or playlist URL")
        if not validate_url(url):
            self.print_error("Invalid URL!")
            return
        default_audio = self.config["default_audio_format"]
        choice = (
            self.get_input(f"Format ({'/'.join(AUDIO_FORMATS)}, default: {default_audio})").lower()
            or default_audio
        )
        out = self._prompt_output_dir()
        if not out:
            return
        args = build_download_args(
            mode="audio",
            url=url,
            config=self.config,
            toolchain=self.toolchain,
            output_dir=out,
            audio_format=choice,
            auth_override=self._active_auth_override(),
            skip_chromium_dpapi_guard=True,
        )
        self.run_ytdlp(args, "Audio download completed!")

    def list_formats(self) -> None:
        self.print_header("📄 List Formats & Subtitles")
        url = self.get_clean_input("Enter video URL")
        if not validate_url(url):
            self.print_error("Invalid URL!")
            return
        common = build_common_args(
            self.config,
            self.toolchain,
            auth_override=self._active_auth_override(),
            skip_chromium_dpapi_guard=True,
        )
        self.run_ytdlp([*common, "-F", "--list-subs", url], "Formats and subtitles listed.")

    def batch_download(self) -> None:
        self.print_header("📂 Batch Download")
        file_path = self.get_path_input("Enter path to text file with URLs")
        if not file_path or not os.path.isfile(file_path):
            self.print_error(f"File not found: {file_path}")
            return
        out = self._prompt_output_dir()
        if not out:
            return
        q = self.get_input("(1) Best video (2) Audio only (3) Custom format [default: 1]") or "1"
        mode = "audio" if q == "2" else "batch"
        custom_fmt = self.get_clean_input("Enter format code") if q == "3" else None
        args = build_download_args(
            mode=mode,
            url="",
            config=self.config,
            toolchain=self.toolchain,
            output_dir=out,
            custom_format=custom_fmt,
            batch_file=file_path,
            auth_override=self._active_auth_override(),
            skip_chromium_dpapi_guard=True,
        )
        if q == "2":
            args = [a for a in args if a]
            args.extend(["--batch-file", file_path])
        self.run_ytdlp(args, "Batch download completed!")

    def download_with_cookies(self) -> None:
        self.print_header("🔐 Authenticated Download")
        url = self.get_clean_input("Enter video URL")
        if not validate_url(url):
            self.print_error("Invalid URL!")
            return
        method = self.get_input("(1) cookies.txt file (2) Browser cookies [default: 1]") or "1"
        auth: dict[str, str] | None = None
        if method == "2":
            browser = self.get_clean_input("Browser (firefox/chrome/edge)").lower() or "firefox"
            auth = self._guard_chromium_auth(browser)
        else:
            path = self.get_path_input("Path to cookies.txt", self.config.get("cookies_file", ""))
            if not path or not os.path.isfile(path):
                self.print_error(f"Cookies file not found: {path}")
                return
            auth = {"mode": "cookies_file", "cookies_file": path, "cookies_browser": ""}
        if (
            auth
            and auth["mode"] != "none"
            and self.get_input("Save as default auth? (y/n, default: n)").lower() == "y"
        ):
            self.store.update(
                {
                    "auth_mode": auth["mode"],
                    "cookies_file": auth["cookies_file"],
                    "cookies_browser": auth["cookies_browser"],
                }
            )
        out = self._prompt_output_dir()
        if not out:
            return
        args = build_download_args(
            mode="single",
            url=url,
            config=self.config,
            toolchain=self.toolchain,
            output_dir=out,
            auth_override=auth,
            skip_chromium_dpapi_guard=True,
        )
        self.run_ytdlp(args, "Authenticated download completed!")

    def download_section(self) -> None:
        self.print_header("⏲️ Download Specific Section")
        url = self.get_clean_input("Enter video URL")
        if not validate_url(url):
            self.print_error("Invalid URL!")
            return
        start = self.get_clean_input("Start time (HH:MM:SS or MM:SS)")
        end = self.get_clean_input("End time (HH:MM:SS, MM:SS, or inf)")
        if not start or not end:
            self.print_error("Start and end times are required!")
            return
        keyframes = self.get_input("Force keyframes at cuts? (y/n, default: n)").lower() == "y"
        out = self._prompt_output_dir()
        if not out:
            return
        args = build_download_args(
            mode="section",
            url=url,
            config=self.config,
            toolchain=self.toolchain,
            output_dir=out,
            section_start=start,
            section_end=end,
            force_keyframes=keyframes,
            auth_override=self._active_auth_override(),
            skip_chromium_dpapi_guard=True,
        )
        self.run_ytdlp(args, "Section download completed!")

    def advanced_options(self) -> None:
        self.print_header("🧠 Advanced Options")
        print(
            "  1. Toggle SponsorBlock\n"
            "  2. Toggle Thumbnail Embedding\n"
            "  3. Toggle Subtitle Embedding"
        )
        print("  4. Change Default Path\n  5. Change Audio Format\n  6. Change Video Format")
        print(
            "  7. Toggle 429 Rate-Limit Protection\n"
            "  8. Set Subtitle Languages\n"
            "  9. Set YouTube Player Client\n"
            "  0. Back"
        )
        choice = self.get_input("Select (0-9)")
        patch: dict[str, Any] = {}
        if choice == "1":
            patch["use_sponsorblock"] = not self.config["use_sponsorblock"]
        elif choice == "2":
            patch["embed_thumbnails"] = not self.config["embed_thumbnails"]
        elif choice == "3":
            patch["embed_subtitles"] = not self.config["embed_subtitles"]
        elif choice == "4":
            val = self.get_path_input("New default path")
            if val:
                patch["default_download_path"] = val
        elif choice == "5":
            val = self.get_clean_input(f"Audio format ({'/'.join(AUDIO_FORMATS)})").lower()
            if val:
                patch["default_audio_format"] = val
        elif choice == "6":
            val = self.get_clean_input(f"Video format ({'/'.join(VIDEO_CONTAINERS)})").lower()
            if val:
                patch["default_video_format"] = val
        elif choice == "7":
            patch["use_rate_limit_protection"] = not self.config["use_rate_limit_protection"]
        elif choice == "8":
            val = self.get_clean_input("Subtitle languages (e.g., en, en.*,hi)")
            if val:
                patch["subtitle_langs"] = val
        elif choice == "9":
            val = self.get_clean_input("YouTube player_client (auto / default,-tv)")
            if val:
                patch["youtube_player_client"] = val
        if patch:
            self.config = self.store.update(patch)
            self.print_success("Settings saved!")

    def resume_downloads(self) -> None:
        self.print_header("🔁 Resume Incomplete Downloads")
        out = self._prompt_output_dir()
        if not out:
            return
        parts = list(Path(out).rglob("*.part"))
        self.print_info(f"Found {len(parts)} partial (.part) file(s) in {out}.")
        url = self.get_clean_input("Enter URL to resume")
        if not validate_url(url):
            self.print_error("Valid URL required to resume.")
            return
        args = build_download_args(
            mode="resume",
            url=url,
            config=self.config,
            toolchain=self.toolchain,
            output_dir=out,
            auth_override=self._active_auth_override(),
            skip_chromium_dpapi_guard=True,
        )
        self.run_ytdlp(args, "Resume completed!")

    def extract_metadata_report(self) -> None:
        self.print_header("📝 Extract Metadata Report (AI & Analyser)")
        url = self.get_clean_input("Enter video or playlist URL")
        if not validate_url(url):
            self.print_error("Invalid URL!")
            return
        deep = self.get_input("Include full descriptions/tags/chapters? (y/n, default: y)") != "n"
        want_thumbs = self.get_input("Download & attach thumbnails? (y/n, default: n)") == "y"
        items = self.get_clean_input("Playlist items subset (optional, e.g., 1-10)") or None
        out = self._prompt_output_dir()
        if not out:
            return
        self.print_info("Extracting metadata...")
        try:
            doc = extract_metadata(
                url,
                self.config,
                self.toolchain,
                deep=deep,
                include_thumbnails=want_thumbs,
                output_dir=out,
                playlist_items=items,
                auth_override=self._active_auth_override(),
            )
            written = export_metadata(doc, out, formats=("all",))
            self.print_success(f"Exported {len(written)} report file(s):")
            for path_str in written:
                print(f"  - {path_str}")
            if want_thumbs:
                self.print_info(f"Thumbnails downloaded: {doc.get('thumbnails_downloaded', 0)}")
        except Exception as exc:
            self.print_error(f"Metadata extraction failed: {exc}")

    def run(self) -> None:
        actions = {
            "1": lambda: self.download_playlist(custom=False),
            "2": lambda: self.download_playlist(custom=True),
            "3": self.download_single,
            "4": self.download_audio,
            "5": self.list_formats,
            "6": self.batch_download,
            "7": self.download_with_cookies,
            "8": self.download_section,
            "9": self.advanced_options,
            "10": self.resume_downloads,
            "12": self.extract_metadata_report,
        }
        while True:
            try:
                self.show_main_menu()
                choice = self.get_input("Select option (0-12)")
                if choice == "0":
                    self.print_success("Goodbye!")
                    break
                if choice == "11":
                    from yt_downloader.web.app import run_server

                    run_server(open_browser=True)
                    continue
                handler = actions.get(choice)
                if handler:
                    handler()
                    input("\nPress Enter to continue...")
                else:
                    self.print_error("Invalid choice!")
            except KeyboardInterrupt:
                print("\nCancelled by user.")
                break


def main() -> None:
    parser = argparse.ArgumentParser(description="YouTube Video Downloader CLI & Web Launcher")
    parser.add_argument(
        "--check", action="store_true", help="Verify yt-dlp, Deno, and FFmpeg setup"
    )
    parser.add_argument("--web", action="store_true", help="Launch the local Neobrutalism Web UI")
    parser.add_argument("--host", default="127.0.0.1", help="Web UI bind host")
    parser.add_argument("--port", type=int, default=8765, help="Web UI port")
    args = parser.parse_args()

    if args.web:
        from yt_downloader.web.app import run_server

        run_server(host=args.host, port=args.port, open_browser=True)
        return

    cli = YouTubeDownloaderCLI()
    if args.check:
        return
    cli.run()


if __name__ == "__main__":
    main()
