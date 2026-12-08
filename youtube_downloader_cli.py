"""Backward-compatible launcher shim for yt_downloader CLI & Web UI."""

from yt_downloader.cli import main

if __name__ == "__main__":
    main()
