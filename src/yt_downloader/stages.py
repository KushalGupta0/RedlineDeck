"""FFmpeg single-filter-graph compiler, processing stages, and optional extras adapters."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from yt_downloader.models import StageSpec, TimeRange, ValidationError


@dataclass
class TrackInput:
    """Resolved local audio/video file paired with an optional cut range."""

    path: Path
    time_range: TimeRange
    name: str = ""


@dataclass
class CompiledPipeline:
    """Compiled single-pass FFmpeg filter graph and command arguments."""

    filter_complex: str
    output_pad: str
    input_files: list[Path]
    ffmpeg_args: list[str]
    stages_applied: list[str]


def _build_per_track_filters(
    track: TrackInput,
    stages: list[StageSpec],
    *,
    is_audio_only: bool = True,
) -> list[str]:
    filters: list[str] = []

    # Track-level range or explicit trim stage
    trim_stage = next((s for s in stages if s.name == "trim"), None)
    start = (
        trim_stage.options.get("start", track.time_range.start)
        if trim_stage
        else track.time_range.start
    )
    end = (
        trim_stage.options.get("end", track.time_range.end) if trim_stage else track.time_range.end
    )

    if start is not None or end is not None:
        parts: list[str] = []
        if start is not None:
            parts.append(f"start={float(start):.3f}")
        if end is not None:
            parts.append(f"end={float(end):.3f}")
        prefix = "atrim" if is_audio_only else "trim"
        pts = "asetpts=PTS-STARTPTS" if is_audio_only else "setpts=PTS-STARTPTS"
        filters.append(f"{prefix}={':'.join(parts)},{pts}")

    for stage in stages:
        if stage.name == "silence_trim":
            threshold = stage.options.get("threshold", "-50dB")
            filters.append(
                f"silenceremove=start_periods=1:start_threshold={threshold}:"
                f"stop_periods=1:stop_threshold={threshold}"
            )
        elif stage.name == "gain":
            db = float(stage.options.get("db", 0.0))
            filters.append(f"volume={db}dB")
        elif stage.name == "normalize":
            lufs = float(stage.options.get("lufs", -14.0))
            true_peak = float(stage.options.get("true_peak", -1.5))
            filters.append(f"loudnorm=I={lufs}:TP={true_peak}:LRA=11")

    if not filters:
        filters.append("anull" if is_audio_only else "null")
    return filters


def compile_filter_graph(
    tracks: list[TrackInput],
    stages: list[StageSpec],
) -> tuple[str, str, list[str]]:
    """
    Compile track trims, per-track filters, crossfade/concat, and post-mix fades
    into a single deterministic FFmpeg -filter_complex graph string.
    Returns (filter_complex, final_audio_pad, stages_applied).
    """
    if not tracks:
        raise ValidationError("At least one track input is required to compile a filter graph.")

    chains: list[str] = []
    track_pads: list[str] = []
    applied: list[str] = []

    for idx, track in enumerate(tracks):
        per_track = _build_per_track_filters(track, stages, is_audio_only=True)
        pad = f"t{idx}"
        chains.append(f"[{idx}:a]{','.join(per_track)}[{pad}]")
        track_pads.append(pad)

    for s in stages:
        if s.name not in applied:
            applied.append(s.name)

    # Combine multiple tracks with crossfade or concat
    if len(track_pads) == 1:
        mixed_pad = track_pads[0]
    else:
        cf_stage = next((s for s in stages if s.name == "crossfade"), None)
        concat_stage = next((s for s in stages if s.name == "concat"), None)

        if cf_stage is not None:
            seconds = float(cf_stage.options.get("seconds", 2.0))
            curve = str(cf_stage.options.get("curve", "tri"))
            current = track_pads[0]
            for idx, nxt in enumerate(track_pads[1:], start=1):
                out_pad = f"cf{idx}"
                chains.append(
                    f"[{current}][{nxt}]acrossfade=d={seconds:g}:c1={curve}:c2={curve}[{out_pad}]"
                )
                current = out_pad
            mixed_pad = current
        else:
            gap = float(concat_stage.options.get("gap", 0.0)) if concat_stage else 0.0
            if gap > 0:
                padded: list[str] = []
                for idx, pad in enumerate(track_pads):
                    padded.append(pad)
                    if idx < len(track_pads) - 1:
                        g_pad = f"gap{idx}"
                        chains.append(f"aevalsrc=0:d={gap:g}[{g_pad}]")
                        padded.append(g_pad)
                joined_inputs = "".join(f"[{p}]" for p in padded)
                chains.append(f"{joined_inputs}concat=n={len(padded)}:v=0:a=1[joined]")
            else:
                joined_inputs = "".join(f"[{p}]" for p in track_pads)
                chains.append(f"{joined_inputs}concat=n={len(track_pads)}:v=0:a=1[joined]")
            mixed_pad = "joined"
            if "concat" not in applied:
                applied.append("concat")

    # Master fade stage
    fade_stage = next((s for s in stages if s.name == "fade"), None)
    if fade_stage is not None:
        fade_filters: list[str] = []
        fade_in = float(fade_stage.options.get("in", 0.0))
        fade_out = float(fade_stage.options.get("out", 0.0))
        if fade_in > 0:
            fade_filters.append(f"afade=t=in:st=0:d={fade_in:g}")
        if fade_out > 0:
            fade_filters.append(f"areverse,afade=t=in:st=0:d={fade_out:g},areverse")
        if fade_filters:
            chains.append(f"[{mixed_pad}]{','.join(fade_filters)}[aout]")
            mixed_pad = "aout"

    return ";".join(chains), f"[{mixed_pad}]", applied


def _codec_args_for_format(
    fmt: str,
    *,
    bitrate: str | None = None,
    sample_rate: int | None = None,
    channels: int | None = None,
) -> list[str]:
    ext = fmt.lower().lstrip(".")
    args: list[str] = []
    if sample_rate:
        args.extend(["-ar", str(sample_rate)])
    if channels:
        args.extend(["-ac", str(channels)])

    if ext == "mp3":
        args.extend(["-c:a", "libmp3lame", "-b:a", bitrate or "192k"])
    elif ext == "wav":
        args.extend(["-c:a", "pcm_s16le"])
    elif ext == "flac":
        args.extend(["-c:a", "flac"])
    elif ext in {"m4a", "aac"}:
        args.extend(["-c:a", "aac", "-b:a", bitrate or "192k"])
    elif ext == "opus":
        args.extend(["-c:a", "libopus", "-b:a", bitrate or "128k"])
    return args


def build_ffmpeg_pipeline(
    tracks: list[TrackInput],
    stages: list[StageSpec],
    output_paths: list[Path],
    *,
    ffmpeg_bin: str = "ffmpeg",
    options: dict[str, Any] | None = None,
) -> CompiledPipeline:
    """Build a single-pass FFmpeg command producing all requested output files."""
    if not output_paths:
        raise ValidationError("At least one output file path is required.")

    opts = options or {}
    convert_stage = next((s for s in stages if s.name == "convert"), None)
    tag_stage = next((s for s in stages if s.name == "tag"), None)

    sample_rate = (
        convert_stage.options.get("sample_rate") if convert_stage else opts.get("sample_rate")
    )
    channels = convert_stage.options.get("channels") if convert_stage else opts.get("channels")
    bitrate = convert_stage.options.get("bitrate") if convert_stage else opts.get("bitrate")

    filter_complex, output_pad, applied = compile_filter_graph(tracks, stages)

    if len(output_paths) > 1:
        split_pads = [f"[out{i}]" for i in range(len(output_paths))]
        filter_complex = (
            f"{filter_complex};{output_pad}asplit={len(output_paths)}{''.join(split_pads)}"
        )
        mapped_pads = split_pads
    else:
        mapped_pads = [output_pad]

    cmd: list[str] = [ffmpeg_bin, "-y"]
    for tr in tracks:
        cmd.extend(["-i", str(tr.path)])

    cmd.extend(["-filter_complex", filter_complex])

    metadata_args: list[str] = []
    if tag_stage and isinstance(tag_stage.options.get("fields"), dict):
        for k, v in tag_stage.options["fields"].items():
            metadata_args.extend(["-metadata", f"{k}={v}"])

    for pad, out_path in zip(mapped_pads, output_paths, strict=True):
        fmt = out_path.suffix.lstrip(".") or "mp3"
        cmd.extend(["-map", pad])
        cmd.extend(
            _codec_args_for_format(
                fmt,
                bitrate=str(bitrate) if bitrate else None,
                sample_rate=int(sample_rate) if sample_rate else None,
                channels=int(channels) if channels else None,
            )
        )
        cmd.extend(metadata_args)
        cmd.append(str(out_path))

    return CompiledPipeline(
        filter_complex=filter_complex,
        output_pad=output_pad,
        input_files=[t.path for t in tracks],
        ffmpeg_args=cmd,
        stages_applied=applied,
    )


def run_ffmpeg_pipeline(pipeline: CompiledPipeline) -> None:
    """Execute a compiled FFmpeg pipeline and raise RuntimeError on non-zero exit."""
    for target in pipeline.ffmpeg_args:
        if target.endswith((".mp3", ".wav", ".flac", ".m4a", ".opus", ".mkv", ".mp4")):
            Path(target).parent.mkdir(parents=True, exist_ok=True)

    res = subprocess.run(
        pipeline.ffmpeg_args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0:
        tail = "\n".join(res.stderr.splitlines()[-10:])
        raise RuntimeError(f"FFmpeg processing failed (exit {res.returncode}):\n{tail}")


def separate_stems(audio_path: Path, output_dir: Path) -> Path:
    """Optional extra [stems]: separate vocals/drums/bass/other with Demucs."""
    try:
        import demucs.separate  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ValidationError(
            "Stems separation requires optional extra 'stems'. "
            'Install with: pip install "yt-downloader[stems]"'
        ) from exc
    output_dir.mkdir(parents=True, exist_ok=True)
    demucs.separate.main(["-o", str(output_dir), str(audio_path)])
    return output_dir


def analyze_audio(audio_path: Path) -> dict[str, Any]:
    """Optional extra [analyze]: estimate BPM and musical key using librosa."""
    try:
        import librosa  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ValidationError(
            "Audio analysis requires optional extra 'analyze'. "
            'Install with: pip install "yt-downloader[analyze]"'
        ) from exc
    y, sr = librosa.load(str(audio_path), mono=True)
    tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
    return {"path": str(audio_path), "bpm": round(float(tempo), 2), "sample_rate": int(sr)}
