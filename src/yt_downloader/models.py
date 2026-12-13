"""Unified Job model, timestamp parser, exit codes, and strict YAML job file validation."""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass, field
from enum import IntEnum
from pathlib import Path
from typing import Any

import yaml

SCHEMA_VERSION = "2.0"

KNOWN_JOB_TOP_KEYS = {
    "version",
    "profile",
    "output",
    "tracks",
    "source",
    "start",
    "end",
    "stages",
    "media",
    "hooks",
    "retry",
    "pin_ytdlp",
}
KNOWN_OUTPUT_KEYS = {"dir", "name", "formats", "template"}
KNOWN_TRACK_KEYS = {"name", "url", "source", "start", "end", "format", "quality"}
KNOWN_STAGE_NAMES = {
    "trim",
    "normalize",
    "gain",
    "silence_trim",
    "crossfade",
    "concat",
    "fade",
    "convert",
    "tag",
    "stems",
    "analyze",
    "match",
}
KNOWN_HOOK_KEYS = {"on_start", "on_item_done", "on_item_failed", "on_complete"}


class ExitCode(IntEnum):
    """Stable RedlineDeck v2 process exit codes."""

    SUCCESS = 0
    UNEXPECTED_ERROR = 1
    USAGE_OR_VALIDATION = 2
    MISSING_DEPENDENCY = 3
    AUTH_REQUIRED = 4
    NETWORK_FAILURE = 5
    FORMAT_OR_RANGE_UNAVAILABLE = 6
    BATCH_PARTIAL_FAILURE = 7


class ValidationError(ValueError):
    """Raised when a job specification, timestamp, or CLI parameter is invalid."""


def map_issues_to_exit_code(issues: list[str]) -> ExitCode:
    """Map diagnosed yt-dlp failure categories to stable v2 exit codes."""
    if not issues:
        return ExitCode.UNEXPECTED_ERROR
    issue_set = set(issues)
    if issue_set & {"dpapi", "bot_check"}:
        return ExitCode.AUTH_REQUIRED
    if issue_set & {"rate_limit", "subtitle_rate_limit", "page_reload"}:
        return ExitCode.NETWORK_FAILURE
    if "format_unavailable" in issue_set:
        return ExitCode.FORMAT_OR_RANGE_UNAVAILABLE
    if issue_set & {"ffmpeg_missing", "js_runtime"}:
        return ExitCode.MISSING_DEPENDENCY
    return ExitCode.UNEXPECTED_ERROR


def parse_timestamp(value: str | int | float | None) -> float | None:
    """Parse M:SS, H:MM:SS, or plain seconds into float seconds."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValidationError(f"Invalid timestamp: {value!r}")
    if isinstance(value, int | float):
        sec = float(value)
        if sec < 0:
            raise ValidationError(f"Timestamp must be non-negative: {value}")
        return sec

    raw = str(value).strip()
    if not raw:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", raw):
        return float(raw)

    parts = raw.split(":")
    if len(parts) not in {2, 3} or not all(re.fullmatch(r"\d+(?:\.\d+)?", p) for p in parts):
        raise ValidationError(f"Invalid timestamp '{value}' (expected SS, M:SS, or H:MM:SS)")

    nums = [float(p) for p in parts]
    if len(nums) == 2:
        minutes, seconds = nums
        if seconds >= 60:
            raise ValidationError(f"Invalid seconds in timestamp '{value}'")
        return minutes * 60.0 + seconds

    hours, minutes, seconds = nums
    if minutes >= 60 or seconds >= 60:
        raise ValidationError(f"Invalid minutes/seconds in timestamp '{value}'")
    return hours * 3600.0 + minutes * 60.0 + seconds


def format_seconds_hms(seconds: float) -> str:
    """Format seconds into yt-dlp / ffmpeg compatible HH:MM:SS.mmm."""
    whole = int(seconds)
    frac = round((seconds - whole) * 1000)
    if frac == 1000:
        whole += 1
        frac = 0
    h, rem = divmod(whole, 3600)
    m, s = divmod(rem, 60)
    if frac:
        return f"{h:02d}:{m:02d}:{s:02d}.{frac:03d}"
    return f"{h:02d}:{m:02d}:{s:02d}"


@dataclass
class TimeRange:
    """Optional start/end slice in seconds."""

    start: float | None = None
    end: float | None = None

    def __post_init__(self) -> None:
        if self.start is not None and self.end is not None and self.end <= self.start:
            raise ValidationError(
                f"End time ({self.end}s) must be greater than start ({self.start}s)"
            )

    @property
    def has_bounds(self) -> bool:
        return self.start is not None or self.end is not None


@dataclass
class TrackSpec:
    """Single source input (URL or local file) in a job."""

    source: str
    name: str = ""
    time_range: TimeRange = field(default_factory=TimeRange)
    media_options: dict[str, Any] = field(default_factory=dict)

    @property
    def is_local_file(self) -> bool:
        return not self.source.startswith(("http://", "https://")) and os.path.exists(self.source)


@dataclass
class StageSpec:
    """Single post-download processing stage."""

    name: str
    options: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.name not in KNOWN_STAGE_NAMES:
            raise ValidationError(
                f"Unknown processing stage '{self.name}'. "
                f"Supported: {', '.join(sorted(KNOWN_STAGE_NAMES))}"
            )


@dataclass
class OutputSpec:
    """Target output location, naming, and export formats."""

    dir: str = ""
    name: str = ""
    formats: list[str] = field(default_factory=list)
    template: str = "%(title)s.%(ext)s"


@dataclass
class RetryPolicy:
    """Resilience and automatic recovery settings."""

    max_attempts: int = 3
    base_delay: float = 1.5
    max_delay: float = 20.0
    jitter: float = 0.35
    auto_recover: bool = True
    upgrade_ytdlp_on_fail: bool = False


@dataclass
class Job:
    """Unified job definition constructed by CLI, YAML runner, Web UI, or Python API."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    source: str = ""
    tracks: list[TrackSpec] = field(default_factory=list)
    time_range: TimeRange = field(default_factory=TimeRange)
    media_options: dict[str, Any] = field(default_factory=dict)
    stages: list[StageSpec] = field(default_factory=list)
    output: OutputSpec = field(default_factory=OutputSpec)
    profile: str | None = None
    retry_policy: RetryPolicy = field(default_factory=RetryPolicy)
    hooks: dict[str, str] = field(default_factory=dict)
    pin_ytdlp: str | None = None

    def normalized_tracks(self) -> list[TrackSpec]:
        """Return explicit tracks or synthesize a single track from top-level source/range."""
        if self.tracks:
            return self.tracks
        if self.source:
            return [
                TrackSpec(
                    source=self.source,
                    name=self.output.name or "",
                    time_range=self.time_range,
                    media_options=self.media_options,
                )
            ]
        return []


def _validate_keys(data: dict[str, Any], allowed: set[str], context: str) -> None:
    unknown = set(data.keys()) - allowed
    if unknown:
        raise ValidationError(f"Unknown key(s) in {context}: {', '.join(sorted(unknown))}")


def parse_stage_entry(raw: Any) -> StageSpec:
    """Parse stage entry like 'normalize', {'normalize': {'lufs': -14}}, or {'name': 'fade'}."""
    if isinstance(raw, str):
        return StageSpec(name=raw.strip())
    if isinstance(raw, dict):
        if "name" in raw:
            name = str(raw["name"])
            opts = {k: v for k, v in raw.items() if k != "name"}
            return StageSpec(name=name, options=opts)
        if len(raw) == 1:
            name, opts = next(iter(raw.items()))
            if opts is None:
                opts = {}
            if not isinstance(opts, dict):
                raise ValidationError(
                    f"Stage '{name}' options must be a mapping, got {type(opts).__name__}"
                )
            return StageSpec(name=str(name), options=dict(opts))
    raise ValidationError(f"Invalid stage definition: {raw!r}")


def job_from_dict(raw: dict[str, Any]) -> Job:
    """Validate and construct a Job from a declarative dictionary (YAML/JSON)."""
    if not isinstance(raw, dict):
        raise ValidationError("Job file root must be a YAML/JSON mapping.")
    _validate_keys(raw, KNOWN_JOB_TOP_KEYS, "job root")

    version = raw.get("version")
    if version not in {1, 2, "1", "2"}:
        raise ValidationError(
            f"Unsupported or missing job 'version': {version!r} (expected 1 or 2)"
        )

    output_raw = raw.get("output") or {}
    if not isinstance(output_raw, dict):
        raise ValidationError("'output' must be a mapping.")
    _validate_keys(output_raw, KNOWN_OUTPUT_KEYS, "output")

    formats_raw = output_raw.get("formats") or []
    if isinstance(formats_raw, str):
        formats = [formats_raw]
    elif isinstance(formats_raw, list):
        formats = [str(f).lower() for f in formats_raw]
    else:
        raise ValidationError("'output.formats' must be a list of format extensions.")

    output = OutputSpec(
        dir=str(output_raw.get("dir", "")),
        name=str(output_raw.get("name", "")),
        formats=formats,
        template=str(output_raw.get("template", "%(title)s.%(ext)s")),
    )

    tracks_raw = raw.get("tracks") or []
    if not isinstance(tracks_raw, list):
        raise ValidationError("'tracks' must be a list.")

    tracks: list[TrackSpec] = []
    for idx, entry in enumerate(tracks_raw, start=1):
        if not isinstance(entry, dict):
            raise ValidationError(f"Track #{idx} must be a mapping.")
        _validate_keys(entry, KNOWN_TRACK_KEYS, f"track #{idx}")
        src = entry.get("url") or entry.get("source")
        if not src or not isinstance(src, str):
            raise ValidationError(f"Track #{idx} is missing 'url' or 'source'.")
        tr_range = TimeRange(
            start=parse_timestamp(entry.get("start")),
            end=parse_timestamp(entry.get("end")),
        )
        media_opts: dict[str, Any] = {}
        if "format" in entry:
            media_opts["format"] = entry["format"]
        if "quality" in entry:
            media_opts["quality"] = entry["quality"]
        tracks.append(
            TrackSpec(
                source=src.strip(),
                name=str(entry.get("name", "")),
                time_range=tr_range,
                media_options=media_opts,
            )
        )

    top_source = str(raw.get("source", "")).strip()
    if not tracks and not top_source:
        raise ValidationError("Job must define either 'tracks' or a top-level 'source'.")

    top_range = TimeRange(
        start=parse_timestamp(raw.get("start")),
        end=parse_timestamp(raw.get("end")),
    )

    stages_raw = raw.get("stages") or []
    if not isinstance(stages_raw, list):
        raise ValidationError("'stages' must be a list.")
    stages = [parse_stage_entry(s) for s in stages_raw]

    hooks_raw = raw.get("hooks") or {}
    if not isinstance(hooks_raw, dict):
        raise ValidationError("'hooks' must be a mapping.")
    _validate_keys(hooks_raw, KNOWN_HOOK_KEYS, "hooks")
    hooks = {str(k): str(v) for k, v in hooks_raw.items()}

    retry_raw = raw.get("retry") or {}
    if not isinstance(retry_raw, dict):
        raise ValidationError("'retry' must be a mapping.")
    retry = RetryPolicy(
        max_attempts=int(retry_raw.get("max_attempts", 3)),
        base_delay=float(retry_raw.get("base_delay", 1.5)),
        max_delay=float(retry_raw.get("max_delay", 20.0)),
        jitter=float(retry_raw.get("jitter", 0.35)),
        auto_recover=bool(retry_raw.get("auto_recover", True)),
        upgrade_ytdlp_on_fail=bool(retry_raw.get("upgrade_ytdlp_on_fail", False)),
    )

    media_opts_top = raw.get("media") or {}
    if not isinstance(media_opts_top, dict):
        raise ValidationError("'media' must be a mapping.")

    return Job(
        source=top_source,
        tracks=tracks,
        time_range=top_range,
        media_options=dict(media_opts_top),
        stages=stages,
        output=output,
        profile=str(raw["profile"]) if raw.get("profile") else None,
        retry_policy=retry,
        hooks=hooks,
        pin_ytdlp=str(raw["pin_ytdlp"]) if raw.get("pin_ytdlp") else None,
    )


def load_job_file(path: str | Path) -> Job:
    """Load and strictly validate a YAML or JSON pipeline job file."""
    file_path = Path(path)
    if not file_path.is_file():
        raise ValidationError(f"Job file not found: {file_path}")
    try:
        content = file_path.read_text(encoding="utf-8")
        data = yaml.safe_load(content)
    except yaml.YAMLError as exc:
        raise ValidationError(f"Invalid YAML in job file '{file_path}': {exc}") from exc
    return job_from_dict(data)
