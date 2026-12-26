"""Public Python API for RedlineDeck v2 pipelines."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from yt_downloader.backends import YtDlpBackend
from yt_downloader.config import ConfigStore
from yt_downloader.metadata import export_metadata
from yt_downloader.metadata import extract_metadata as _extract_metadata
from yt_downloader.models import (
    Job,
    OutputSpec,
    TimeRange,
    load_job_file,
    parse_timestamp,
)
from yt_downloader.orchestrator import Orchestrator, OrchestratorResult
from yt_downloader.runner import inspect_media
from yt_downloader.toolchain import detect_toolchain


def inspect(url: str, *, config_path: str | None = None) -> dict[str, Any]:
    """Inspect a media URL and return human-friendly formats, presets, and subtitles."""
    store = ConfigStore(config_path)
    tc = detect_toolchain()
    return inspect_media(url, store.data, tc)


def extract_metadata(
    url: str,
    *,
    deep: bool = True,
    include_thumbnails: bool = False,
    embed_thumbnails_base64: bool = False,
    output_dir: str | Path | None = None,
    export_formats: tuple[str, ...] = (),
    name: str | None = None,
    playlist_items: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """
    Extract complete metadata (title, description, chapters, tags, playlist length stats,
    and optional thumbnails) for analysers, length calculators, or AI workflows.
    """
    store = ConfigStore(config_path)
    tc = detect_toolchain()
    doc = _extract_metadata(
        url,
        store.data,
        tc,
        deep=deep,
        include_thumbnails=include_thumbnails,
        embed_thumbnails_base64=embed_thumbnails_base64,
        output_dir=output_dir,
        playlist_items=playlist_items,
    )
    if export_formats and output_dir is not None:
        doc["exported_files"] = export_metadata(
            doc,
            output_dir,
            formats=export_formats,
            name=name,
        )
    return doc


def run_job(
    job: Job,
    *,
    jobs: int = 1,
    dry_run: bool = False,
    config_path: str | None = None,
    cache_dir: str | Path | None = None,
    cli_overrides: dict[str, Any] | None = None,
) -> OrchestratorResult:
    """Execute a constructed Job instance via the v2 Orchestrator."""
    store = ConfigStore(config_path)
    orchestrator = Orchestrator(config=store.data, cache_dir=cache_dir)
    return orchestrator.run_job(job, jobs=jobs, dry_run=dry_run, cli_overrides=cli_overrides)


def run_job_file(
    path: str | Path,
    *,
    jobs: int = 1,
    dry_run: bool = False,
    config_path: str | None = None,
    cache_dir: str | Path | None = None,
    cli_overrides: dict[str, Any] | None = None,
) -> OrchestratorResult:
    """Load, validate, and execute a declarative YAML/JSON job pipeline file."""
    job = load_job_file(path)
    return run_job(
        job,
        jobs=jobs,
        dry_run=dry_run,
        config_path=config_path,
        cache_dir=cache_dir,
        cli_overrides=cli_overrides,
    )


def download_audio(
    url: str,
    *,
    audio_format: str = "mp3",
    output_dir: str | None = None,
    start: str | int | float | None = None,
    end: str | int | float | None = None,
    profile: str | None = None,
    dry_run: bool = False,
    config_path: str | None = None,
    cache_dir: str | Path | None = None,
) -> OrchestratorResult:
    """Download (and optionally slice/convert) audio from a URL."""
    tr = TimeRange(start=parse_timestamp(start), end=parse_timestamp(end))
    job = Job(
        source=url,
        time_range=tr,
        media_options={"mode": "audio", "audio_format": audio_format},
        output=OutputSpec(dir=output_dir or "", formats=[audio_format] if tr.has_bounds else []),
        profile=profile,
    )
    return run_job(
        job,
        dry_run=dry_run,
        config_path=config_path,
        cache_dir=cache_dir,
        cli_overrides={"mode": "audio", "audio_format": audio_format},
    )


def download_video(
    url: str,
    *,
    quality: int | str | None = None,
    video_format: str = "mkv",
    output_dir: str | None = None,
    start: str | int | float | None = None,
    end: str | int | float | None = None,
    profile: str | None = None,
    dry_run: bool = False,
    config_path: str | None = None,
    cache_dir: str | Path | None = None,
) -> OrchestratorResult:
    """Download video from a URL with optional height cap (e.g., quality=1080)."""
    tr = TimeRange(start=parse_timestamp(start), end=parse_timestamp(end))
    fmt_selector = f"bv*[height<={quality}]+ba/b[height<={quality}]/bv*+ba/b" if quality else None
    job = Job(
        source=url,
        time_range=tr,
        media_options={"mode": "single", "video_format": video_format, "format": fmt_selector},
        output=OutputSpec(dir=output_dir or ""),
        profile=profile,
    )
    return run_job(
        job,
        dry_run=dry_run,
        config_path=config_path,
        cache_dir=cache_dir,
        cli_overrides={"mode": "single", "video_format": video_format, "format": fmt_selector},
    )


def backend_version() -> str | None:
    """Return the active yt-dlp backend version."""
    return YtDlpBackend().version()
