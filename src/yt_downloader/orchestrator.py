"""Resilient, cached, parallel pipeline orchestrator for RedlineDeck v2."""

from __future__ import annotations

import os
import random
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from yt_downloader.backends import DownloaderBackend, YtDlpBackend
from yt_downloader.cache import CacheStore, extract_source_key
from yt_downloader.config import ensure_directory, normalize_path
from yt_downloader.diagnostics import apply_recovery_strategy
from yt_downloader.hooks import fire_hook
from yt_downloader.models import (
    SCHEMA_VERSION,
    ExitCode,
    Job,
    StageSpec,
    TrackSpec,
    ValidationError,
    map_issues_to_exit_code,
)
from yt_downloader.profiles import resolve_effective_options
from yt_downloader.provenance import write_sidecar
from yt_downloader.runner import build_download_args
from yt_downloader.stages import TrackInput, build_ffmpeg_pipeline, run_ffmpeg_pipeline


@dataclass
class OrchestratorResult:
    """Structured pipeline execution result suitable for CLI JSON or Python API."""

    job_id: str
    ok: bool
    exit_code: ExitCode
    outputs: list[str] = field(default_factory=list)
    sidecars: list[str] = field(default_factory=list)
    failed_items: list[dict[str, Any]] = field(default_factory=list)
    planned_commands: list[list[str]] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    dry_run: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "job_id": self.job_id,
            "ok": self.ok,
            "exit_code": int(self.exit_code),
            "outputs": self.outputs,
            "sidecars": self.sidecars,
            "failed_items": self.failed_items,
            "planned_commands": self.planned_commands,
            "issues": self.issues,
            "dry_run": self.dry_run,
        }


def _select_recovery_chain(issues: list[str], config: dict[str, Any]) -> list[str]:
    """Order recovery strategies automatically: simpler/cookie-free fixes before cookies."""
    chain: list[str] = []
    issue_set = set(issues)
    if "subtitle_rate_limit" in issue_set:
        chain.append("no_subtitles")
    if "format_unavailable" in issue_set:
        chain.append("best_format")
    if "js_runtime" in issue_set:
        chain.append("remote_ejs")
    if issue_set & {"rate_limit", "page_reload", "bot_check"}:
        chain.append("sleep_default_no_tv")

    cookies_file = normalize_path(str(config.get("cookies_file", "")))
    if "bot_check" in issue_set or "dpapi" in issue_set:
        if cookies_file and os.path.isfile(cookies_file):
            chain.append("cookies_file")
        elif os.name != "nt" or str(config.get("cookies_browser", "")).lower() == "firefox":
            chain.append("firefox")
    return chain


def _is_transient_error(issues: list[str]) -> bool:
    return bool(set(issues) & {"rate_limit", "subtitle_rate_limit", "page_reload"})


class Orchestrator:
    """Runs unified Jobs across download, cache/manifest, FFmpeg stages, and sidecar delivery."""

    def __init__(
        self,
        *,
        backend: DownloaderBackend | None = None,
        config: dict[str, Any] | None = None,
        cache_dir: str | Path | None = None,
        log: Callable[[str], None] | None = None,
    ):
        self.backend: DownloaderBackend = backend or YtDlpBackend()
        self.config = dict(config or {})
        resolved_cache = (
            cache_dir or self.config.get("cache_dir") or (Path.home() / ".cache" / "redlinedeck")
        )
        self.cache = CacheStore(resolved_cache)
        self.log: Callable[[str], None] = log or (lambda _msg: None)
        self._rate_lock = threading.Lock()
        self._last_download_ts = 0.0

    def _pace_request(self, min_gap: float = 0.35) -> None:
        with self._rate_lock:
            now = time.monotonic()
            wait = min_gap - (now - self._last_download_ts)
            if wait > 0:
                time.sleep(wait)
            self._last_download_ts = time.monotonic()

    def _download_track(
        self,
        idx: int,
        track: TrackSpec,
        *,
        job: Job,
        effective_cfg: dict[str, Any],
        format_key: str,
        is_audio_pipeline: bool,
        cancel_event: threading.Event,
    ) -> tuple[TrackInput | None, list[str]]:
        if track.is_local_file:
            return (
                TrackInput(path=Path(track.source), time_range=track.time_range, name=track.name),
                [],
            )

        cached = self.cache.find_cached_source(track.source, format_key)
        if cached is not None:
            self.log(f"[cache hit] {track.name or track.source} -> {cached.name}")
            return (TrackInput(path=cached, time_range=track.time_range, name=track.name), [])

        toolchain = getattr(self.backend, "toolchain", None)
        if toolchain is None:
            raise ValidationError("Active backend has no toolchain descriptor.")

        self._pace_request()
        tmpl = self.cache.source_template(track.source, format_key)
        mode = "audio" if is_audio_pipeline else "single"
        args = build_download_args(
            mode=mode,
            url=track.source,
            config=effective_cfg,
            toolchain=toolchain,
            output_dir=str(self.cache.sources_dir),
            video_format=str(effective_cfg.get("video_format", "mkv")),
            audio_format=str(effective_cfg.get("audio_format", "mp3")),
            custom_format=track.media_options.get("format") or effective_cfg.get("format"),
            embed_subtitles=bool(effective_cfg.get("embed_subtitles", False)),
            embed_thumbnails=bool(effective_cfg.get("embed_thumbnails", False)),
            use_sponsorblock=bool(effective_cfg.get("use_sponsorblock", False)),
            skip_chromium_dpapi_guard=True,
        )
        # Override output template to deterministic cache source template
        out_idx = args.index("--output")
        args[out_idx + 1] = tmpl

        policy = job.retry_policy
        last_issues: list[str] = []
        attempt_args = list(args)
        cookies_path = normalize_path(str(effective_cfg.get("cookies_file", ""))) or None
        tried_strategies: set[str] = set()
        upgraded_once = False

        for attempt in range(1, policy.max_attempts + 1):
            if cancel_event.is_set():
                return (None, ["cancelled"])
            res = self.backend.download(attempt_args, on_line=self.log, cancel_event=cancel_event)
            if res.ok:
                found = self.cache.find_cached_source(track.source, format_key)
                if found is not None:
                    return (
                        TrackInput(path=found, time_range=track.time_range, name=track.name),
                        [],
                    )
                return (None, [])

            last_issues = list(res.issues)
            if attempt >= policy.max_attempts:
                break

            if policy.auto_recover:
                chain = _select_recovery_chain(last_issues, effective_cfg)
                next_strategy = next((s for s in chain if s not in tried_strategies), None)
                if next_strategy:
                    tried_strategies.add(next_strategy)
                    self.log(f"[recover] applying strategy '{next_strategy}' on {track.source}")
                    attempt_args = apply_recovery_strategy(
                        attempt_args, next_strategy, cookies_file=cookies_path
                    )
                    continue

            if policy.upgrade_ytdlp_on_fail and not upgraded_once:
                upgraded_once = True
                ok_up, msg = self.backend.update(pin=job.pin_ytdlp)
                self.log(f"[backend update] ok={ok_up}: {msg}")
                if ok_up:
                    continue

            if _is_transient_error(last_issues) or not last_issues:
                delay = min(policy.max_delay, policy.base_delay * (2 ** (attempt - 1)))
                delay += random.uniform(0.0, policy.jitter)
                time.sleep(delay)
            else:
                break

        return (None, last_issues)

    def run_job(
        self,
        job: Job,
        *,
        jobs: int = 1,
        dry_run: bool = False,
        cli_overrides: dict[str, Any] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> OrchestratorResult:
        """Execute a validated Job end-to-end (download -> stages -> sidecars)."""
        tracks = job.normalized_tracks()
        if not tracks:
            raise ValidationError("Job has no tracks or source to execute.")

        effective = resolve_effective_options(
            config=self.config,
            profile_name=job.profile,
            job_options=job.media_options,
            cli_overrides=cli_overrides,
        )
        out_dir = Path(normalize_path(job.output.dir or str(effective["default_download_path"])))

        toolchain = getattr(self.backend, "toolchain", None)
        if toolchain is None or not getattr(toolchain, "ytdlp_path", None):
            # Allow dry-run or local-file stage runs without yt-dlp; fail if URL needs yt-dlp
            needs_ytdlp = any(not t.is_local_file for t in tracks)
            if needs_ytdlp and not dry_run:
                return OrchestratorResult(
                    job_id=job.id,
                    ok=False,
                    exit_code=ExitCode.MISSING_DEPENDENCY,
                    issues=["ytdlp_missing"],
                )

        needs_ffmpeg = (
            bool(job.stages)
            or bool(job.output.formats)
            or any(t.time_range.has_bounds for t in tracks)
        )
        if (
            needs_ffmpeg
            and toolchain
            and not getattr(toolchain, "ffmpeg_path", None)
            and not dry_run
        ):
            return OrchestratorResult(
                job_id=job.id,
                ok=False,
                exit_code=ExitCode.MISSING_DEPENDENCY,
                issues=["ffmpeg_missing"],
            )

        is_audio_pipeline = (
            bool(job.stages) or bool(job.output.formats) or (effective.get("mode") == "audio")
        )
        format_key = str(
            effective.get("format")
            or (
                effective.get("audio_format")
                if is_audio_pipeline
                else effective.get("video_format")
            )
            or "best"
        )

        # Dry-run planning without touching disk or network
        if dry_run:
            planned: list[list[str]] = []
            fake_inputs: list[TrackInput] = []
            for idx, tr in enumerate(tracks, start=1):
                if not tr.is_local_file and toolchain is not None:
                    args = build_download_args(
                        mode="audio" if is_audio_pipeline else "single",
                        url=tr.source,
                        config=effective,
                        toolchain=toolchain,
                        output_dir=str(self.cache.sources_dir),
                        video_format=str(effective.get("video_format", "mkv")),
                        audio_format=str(effective.get("audio_format", "mp3")),
                        custom_format=tr.media_options.get("format") or effective.get("format"),
                        skip_chromium_dpapi_guard=True,
                    )
                    planned.append(["yt-dlp", *args])
                fake_path = Path(tr.source) if tr.is_local_file else Path(f"/cache/track_{idx}.wav")
                fake_inputs.append(
                    TrackInput(path=fake_path, time_range=tr.time_range, name=tr.name)
                )

            if job.stages or job.output.formats or any(t.time_range.has_bounds for t in tracks):
                fmts = job.output.formats or [str(effective.get("audio_format", "mp3"))]
                stem = job.output.name or (tracks[0].name or "output")
                out_paths = [out_dir / f"{stem}.{ext}" for ext in fmts]
                stages = self._inject_profile_stages(job.stages, effective)
                pipe = build_ffmpeg_pipeline(
                    fake_inputs,
                    stages,
                    out_paths,
                    ffmpeg_bin=(getattr(toolchain, "ffmpeg_path", None) or "ffmpeg"),
                    options=effective,
                )
                planned.append(pipe.ffmpeg_args)

            return OrchestratorResult(
                job_id=job.id,
                ok=True,
                exit_code=ExitCode.SUCCESS,
                planned_commands=planned,
                dry_run=True,
            )

        if not ensure_directory(str(out_dir)):
            return OrchestratorResult(
                job_id=job.id,
                ok=False,
                exit_code=ExitCode.UNEXPECTED_ERROR,
                failed_items=[{"error": f"Cannot create output directory: {out_dir}"}],
            )

        self.cache.ensure_dirs()
        self.cache.discard_partials()
        manifest = self.cache.manifest_for(job.id, ytdlp_version=self.backend.version() or "")
        cancel = cancel_event or threading.Event()

        fire_hook("on_start", job.hooks, {"job_id": job.id, "status": "running"}, log=self.log)

        track_inputs: dict[int, TrackInput] = {}
        failed_items: list[dict[str, Any]] = []
        all_issues: list[str] = []

        max_workers = max(1, min(jobs, len(tracks)))
        try:
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = {}
                for idx, tr in enumerate(tracks):
                    step_key = f"download:{idx}:{extract_source_key(tr.source)}"
                    if manifest.is_step_done(step_key):
                        cached_path = Path(manifest.steps[step_key].output_path)
                        track_inputs[idx] = TrackInput(
                            path=cached_path, time_range=tr.time_range, name=tr.name
                        )
                        continue
                    manifest.mark(step_key, "running")
                    fut = pool.submit(
                        self._download_track,
                        idx,
                        tr,
                        job=job,
                        effective_cfg=effective,
                        format_key=format_key,
                        is_audio_pipeline=is_audio_pipeline,
                        cancel_event=cancel,
                    )
                    futures[fut] = (idx, tr, step_key)

                for fut in as_completed(futures):
                    idx, tr, step_key = futures[fut]
                    ti, issues = fut.result()
                    if ti is not None:
                        track_inputs[idx] = ti
                        manifest.mark(step_key, "done", output_path=ti.path)
                        fire_hook(
                            "on_item_done",
                            job.hooks,
                            {
                                "job_id": job.id,
                                "status": "done",
                                "source": tr.source,
                                "output": str(ti.path),
                            },
                            log=self.log,
                        )
                    else:
                        manifest.mark(
                            step_key, "failed", error=",".join(issues) or "download failed"
                        )
                        all_issues.extend(issues)
                        failed_items.append({"index": idx, "source": tr.source, "issues": issues})
                        fire_hook(
                            "on_item_failed",
                            job.hooks,
                            {
                                "job_id": job.id,
                                "status": "failed",
                                "source": tr.source,
                                "error": ",".join(issues),
                            },
                            log=self.log,
                        )
        except KeyboardInterrupt:
            cancel.set()
            manifest.save()
            return OrchestratorResult(
                job_id=job.id,
                ok=False,
                exit_code=ExitCode.UNEXPECTED_ERROR,
                failed_items=[{"error": "Interrupted by user; manifest saved."}],
            )

        # Coupled multi-track pipeline cannot mix missing tracks; batch delivers partial outputs
        is_coupled_mix = len(tracks) > 1 and (bool(job.stages) or bool(job.output.formats))
        if failed_items and is_coupled_mix:
            code = map_issues_to_exit_code(all_issues)
            fire_hook(
                "on_complete",
                job.hooks,
                {"job_id": job.id, "status": "failed", "error": ",".join(all_issues)},
                log=self.log,
            )
            return OrchestratorResult(
                job_id=job.id,
                ok=False,
                exit_code=code,
                failed_items=failed_items,
                issues=list(dict.fromkeys(all_issues)),
            )

        ordered_inputs = [track_inputs[i] for i in sorted(track_inputs)]
        outputs: list[str] = []
        sidecars: list[str] = []

        if not ordered_inputs:
            code = map_issues_to_exit_code(all_issues)
            return OrchestratorResult(
                job_id=job.id,
                ok=False,
                exit_code=code,
                failed_items=failed_items,
                issues=list(dict.fromkeys(all_issues)),
            )

        # Stage processing / export
        should_process = (
            bool(job.stages)
            or bool(job.output.formats)
            or any(t.time_range.has_bounds for t in tracks)
        )
        if should_process:
            fmts = job.output.formats or [str(effective.get("audio_format", "mp3"))]
            stem = job.output.name or (ordered_inputs[0].name or ordered_inputs[0].path.stem)
            out_paths = [out_dir / f"{stem}.{ext}" for ext in fmts]
            stages = self._inject_profile_stages(job.stages, effective)
            ffmpeg_bin = getattr(toolchain, "ffmpeg_path", None) or "ffmpeg"
            pipe = build_ffmpeg_pipeline(
                ordered_inputs, stages, out_paths, ffmpeg_bin=ffmpeg_bin, options=effective
            )
            if not manifest.is_step_done("process:final"):
                manifest.mark("process:final", "running")
                run_ffmpeg_pipeline(pipe)
                manifest.mark("process:final", "done", output_path=out_paths[0])

            sources_meta = [
                {
                    "name": tr.name,
                    "source": tr.source,
                    "video_id": extract_source_key(tr.source),
                    "start": tr.time_range.start,
                    "end": tr.time_range.end,
                }
                for tr in tracks
            ]
            for out_p in out_paths:
                outputs.append(str(out_p))
                if toolchain is not None:
                    sc = write_sidecar(
                        out_p,
                        sources=sources_meta,
                        toolchain=toolchain,
                        profile=job.profile,
                        stages=pipe.stages_applied,
                    )
                    sidecars.append(str(sc))
        else:
            # Copy or expose downloaded items directly to output_dir
            import shutil

            for idx, ti in enumerate(ordered_inputs):
                target_name = f"{ti.name}{ti.path.suffix}" if ti.name else ti.path.name
                dest = out_dir / target_name
                if ti.path.resolve() != dest.resolve():
                    shutil.copy2(ti.path, dest)
                outputs.append(str(dest))
                if toolchain is not None:
                    tr = tracks[idx] if idx < len(tracks) else tracks[0]
                    sc = write_sidecar(
                        dest,
                        sources=[
                            {
                                "name": ti.name,
                                "source": tr.source,
                                "video_id": extract_source_key(tr.source),
                                "start": ti.time_range.start,
                                "end": ti.time_range.end,
                            }
                        ],
                        toolchain=toolchain,
                        profile=job.profile,
                        stages=[],
                    )
                    sidecars.append(str(sc))

        exit_code = ExitCode.BATCH_PARTIAL_FAILURE if failed_items else ExitCode.SUCCESS
        ok = exit_code == ExitCode.SUCCESS
        fire_hook(
            "on_complete",
            job.hooks,
            {
                "job_id": job.id,
                "status": "completed" if ok else "partial",
                "output": outputs[0] if outputs else "",
            },
            log=self.log,
        )
        return OrchestratorResult(
            job_id=job.id,
            ok=ok,
            exit_code=exit_code,
            outputs=outputs,
            sidecars=sidecars,
            failed_items=failed_items,
            issues=list(dict.fromkeys(all_issues)),
        )

    @staticmethod
    def _inject_profile_stages(
        stages: list[StageSpec], effective: dict[str, Any]
    ) -> list[StageSpec]:
        result = list(stages)
        if "normalize_lufs" in effective and not any(s.name == "normalize" for s in result):
            result.insert(
                0, StageSpec(name="normalize", options={"lufs": effective["normalize_lufs"]})
            )
        return result
