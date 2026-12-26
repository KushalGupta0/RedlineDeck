"""Scriptable `rld` CLI entrypoint with subcommands, JSON output, and stable exit codes."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from yt_downloader.backends import YtDlpBackend
from yt_downloader.cache import CacheStore
from yt_downloader.config import ConfigStore, validate_url
from yt_downloader.doctor import run_doctor
from yt_downloader.metadata import (
    export_metadata,
    plan_metadata_command,
    render_metadata_csv,
    render_metadata_markdown,
    render_metadata_text,
)
from yt_downloader.models import (
    SCHEMA_VERSION,
    ExitCode,
    Job,
    OutputSpec,
    TimeRange,
    TrackSpec,
    ValidationError,
    load_job_file,
    map_issues_to_exit_code,
    parse_timestamp,
)
from yt_downloader.orchestrator import Orchestrator, OrchestratorResult
from yt_downloader.profiles import get_profile, list_profiles


def _make_global_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="Emit single JSON document to stdout")
    common.add_argument("--quiet", action="store_true", help="Suppress stderr progress logs")
    common.add_argument("--verbose", "-v", action="store_true", help="Enable verbose stderr logs")
    common.add_argument("--profile", help="Configuration profile name (e.g., remix, podcast)")
    common.add_argument("--config", help="Path to JSON or YAML config file")
    common.add_argument("--cache-dir", help="Override cache directory path")
    common.add_argument("--jobs", "-j", type=int, default=1, help="Parallel download workers")
    common.add_argument("--dry-run", action="store_true", help="Print planned commands only")
    common.add_argument("--no-color", action="store_true", help="Disable ANSI colors")
    return common


def build_parser() -> argparse.ArgumentParser:
    common = _make_global_parser()
    parser = argparse.ArgumentParser(
        prog="rld",
        description="RedlineDeck v2: Pipeline-ready media toolkit",
        parents=[common],
    )
    sub = parser.add_subparsers(dest="command")

    # rld audio
    p_audio = sub.add_parser("audio", parents=[common], help="Download audio from a URL")
    p_audio.add_argument("url", help="Target media URL")
    p_audio.add_argument("-f", "--format", dest="audio_format", default="mp3", help="Audio format")
    p_audio.add_argument("-o", "--output", dest="output_dir", help="Output directory")
    p_audio.add_argument("--start", help="Start timestamp (SS, M:SS, or H:MM:SS)")
    p_audio.add_argument("--end", help="End timestamp (SS, M:SS, or H:MM:SS)")

    # rld video
    p_video = sub.add_parser("video", parents=[common], help="Download video from a URL")
    p_video.add_argument("url", help="Target media URL")
    p_video.add_argument("-q", "--quality", type=int, help="Max video height (e.g., 1080, 720)")
    p_video.add_argument("-f", "--format", dest="video_format", default="mkv", help="Container")
    p_video.add_argument("-o", "--output", dest="output_dir", help="Output directory")
    p_video.add_argument("--start", help="Start timestamp (SS, M:SS, or H:MM:SS)")
    p_video.add_argument("--end", help="End timestamp (SS, M:SS, or H:MM:SS)")

    # rld batch
    p_batch = sub.add_parser("batch", parents=[common], help="Download URLs from a text file")
    p_batch.add_argument("file", help="Text file with one URL per line")
    p_batch.add_argument("-o", "--output", dest="output_dir", help="Output directory")
    p_batch.add_argument("-f", "--format", dest="media_format", help="Audio or video format")
    p_batch.add_argument("--audio", action="store_true", help="Extract audio for each batch item")

    # rld run
    p_run = sub.add_parser("run", parents=[common], help="Execute a declarative YAML job file")
    p_run.add_argument("job_file", help="Path to job.yaml / job.json")

    # rld info
    p_info = sub.add_parser("info", parents=[common], help="Inspect stream metadata & sizes")
    p_info.add_argument("url", help="Target media URL")

    # rld metadata (alias: meta)
    p_meta = sub.add_parser(
        "metadata",
        aliases=["meta"],
        parents=[common],
        help="Extract full video/playlist metadata & thumbnails for analysers or AI",
    )
    p_meta.add_argument("url", help="Target video or playlist URL")
    p_meta.add_argument(
        "-f",
        "--format",
        dest="meta_format",
        choices=["json", "markdown", "md", "csv", "text", "all"],
        default="json",
        help="Output format (default: json)",
    )
    p_meta.add_argument("-o", "--output", dest="output_dir", help="Save reports/thumbnails to dir")
    p_meta.add_argument("--name", help="Custom output filename stem")
    p_meta.add_argument(
        "--fast",
        action="store_true",
        help="Use --flat-playlist for quick listing (omits per-video descriptions)",
    )
    p_meta.add_argument("--items", help="Playlist item selection (e.g., 1-10 or 1,3,5)")
    p_meta.add_argument(
        "--thumbnails",
        action="store_true",
        help="Download and attach thumbnails for video or playlist entries",
    )
    p_meta.add_argument(
        "--embed-thumbnails",
        action="store_true",
        help="Embed base64 data URIs for thumbnails in JSON output",
    )

    # rld doctor
    p_doc = sub.add_parser("doctor", parents=[common], help="Check toolchain & environment")
    p_doc.add_argument("--offline", action="store_true", help="Skip network reachability probe")

    # rld cache
    p_cache = sub.add_parser("cache", parents=[common], help="Manage source cache & manifests")
    cache_sub = p_cache.add_subparsers(dest="cache_action", required=True)
    cache_sub.add_parser("list", parents=[common], help="List cached sources")
    p_prune = cache_sub.add_parser("prune", parents=[common], help="Prune cache by age or size")
    p_prune.add_argument("--days", type=float, help="Delete entries older than N days")
    p_prune.add_argument("--max-mb", type=float, help="Cap total cache size in MB")
    cache_sub.add_parser("clear", parents=[common], help="Delete all cached sources & manifests")

    # rld profile
    p_prof = sub.add_parser("profile", parents=[common], help="Inspect configuration profiles")
    prof_sub = p_prof.add_subparsers(dest="profile_action", required=True)
    prof_sub.add_parser("list", parents=[common], help="List available profiles")
    p_show = prof_sub.add_parser("show", parents=[common], help="Show profile settings")
    p_show.add_argument("name", help="Profile name")

    # rld update
    p_upd = sub.add_parser("update", parents=[common], help="Upgrade or pin yt-dlp version")
    p_upd.add_argument("--pin", help="Target yt-dlp version tag")

    # rld web
    p_web = sub.add_parser("web", parents=[common], help="Launch local Neobrutalism Web UI")
    p_web.add_argument("--host", default="127.0.0.1")
    p_web.add_argument("--port", type=int, default=8765)

    return parser


def _emit_json(data: dict[str, Any]) -> None:
    payload = dict(data)
    payload.setdefault("schema_version", SCHEMA_VERSION)
    sys.stdout.write(json.dumps(payload, indent=2) + "\n")


def _emit_result(res: OrchestratorResult, *, as_json: bool) -> int:
    if as_json:
        _emit_json(res.to_dict())
    elif res.dry_run:
        for cmd in res.planned_commands:
            sys.stdout.write(" ".join(cmd) + "\n")
    else:
        for out in res.outputs:
            sys.stdout.write(out + "\n")
        if not res.ok and res.failed_items:
            for item in res.failed_items:
                sys.stderr.write(f"FAILED: {item}\n")
    return int(res.exit_code)


def _stderr_logger(*, quiet: bool) -> Any:
    def _log(msg: str) -> None:
        if not quiet:
            sys.stderr.write(msg + "\n")

    return _log


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if not raw_argv:
        from yt_downloader.cli import YouTubeDownloaderCLI

        YouTubeDownloaderCLI().run()
        return int(ExitCode.SUCCESS)

    parser = build_parser()
    try:
        args = parser.parse_args(raw_argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else int(ExitCode.USAGE_OR_VALIDATION)

    store = ConfigStore(args.config)
    log = _stderr_logger(quiet=args.quiet)
    backend = YtDlpBackend()
    cache_dir = args.cache_dir or store.data.get("cache_dir")

    try:
        if args.command == "doctor":
            report = run_doctor(
                store.data, toolchain=backend.toolchain, check_network=not args.offline
            )
            if args.json:
                _emit_json(report)
            else:
                sys.stdout.write(f"Platform: {report['platform']}\n")
                for chk in report["checks"]:
                    sys.stdout.write(
                        f"[{chk['status'].upper():4s}] {chk['name']}: {chk['detail']}\n"
                    )
                    if chk["fix"]:
                        sys.stderr.write(f"       Fix: {chk['fix']}\n")
            return int(ExitCode.SUCCESS if report["ok"] else ExitCode.MISSING_DEPENDENCY)

        if args.command == "profile":
            if args.profile_action == "list":
                profs = list_profiles(store.data)
                if args.json:
                    _emit_json({"profiles": profs})
                else:
                    for name in sorted(profs):
                        sys.stdout.write(f"{name}\n")
                return int(ExitCode.SUCCESS)
            prof = get_profile(args.name, store.data)
            if args.json:
                _emit_json({"name": args.name, "profile": prof})
            else:
                sys.stdout.write(json.dumps(prof, indent=2) + "\n")
            return int(ExitCode.SUCCESS)

        if args.command == "cache":
            cache = CacheStore(cache_dir or (Path.home() / ".cache" / "redlinedeck"))
            if args.cache_action == "list":
                entries = cache.list_entries()
                if args.json:
                    _emit_json({"entries": entries})
                else:
                    for entry in entries:
                        sys.stdout.write(
                            f"{entry['name']}\t{entry['size_bytes']}B\t{entry['age_days']}d\n"
                        )
                return int(ExitCode.SUCCESS)
            if args.cache_action == "prune":
                stats = cache.prune(max_age_days=args.days, max_size_mb=args.max_mb)
                if args.json:
                    _emit_json(stats)
                else:
                    sys.stdout.write(
                        f"Removed {stats['removed_files']} file(s), freed {stats['freed_bytes']}B\n"
                    )
                return int(ExitCode.SUCCESS)
            stats = cache.clear()
            if args.json:
                _emit_json(stats)
            else:
                sys.stdout.write(f"Cleared {stats['removed_files']} file(s)\n")
            return int(ExitCode.SUCCESS)

        if args.command == "update":
            ok, msg = backend.update(pin=args.pin)
            if args.json:
                _emit_json({"ok": ok, "version": backend.version(), "message": msg})
            else:
                sys.stdout.write(msg + "\n")
            return int(ExitCode.SUCCESS if ok else ExitCode.UNEXPECTED_ERROR)

        if args.command == "web":
            from yt_downloader.web.app import run_server

            run_server(host=args.host, port=args.port, open_browser=True)
            return int(ExitCode.SUCCESS)

        if args.command == "info":
            if not validate_url(args.url):
                raise ValidationError(f"Invalid URL: {args.url}")
            try:
                info = backend.inspect(args.url, store.data)
            except RuntimeError as exc:
                raw_err = json.loads(str(exc))
                code = map_issues_to_exit_code(raw_err.get("issues", []))
                if args.json:
                    _emit_json({"ok": False, "error": raw_err})
                else:
                    sys.stderr.write(f"Inspect failed: {raw_err.get('message')}\n")
                return int(code)
            if args.json:
                _emit_json({"ok": True, "info": info})
            else:
                sys.stdout.write(f"{info['title']} ({info['duration_text']})\n")
                for preset in info.get("recommended_presets", []):
                    sys.stdout.write(
                        f"  {preset['format_code']}\t{preset['title']}\t{preset['size_text']}\n"
                    )
            return int(ExitCode.SUCCESS)

        if args.command in {"metadata", "meta"}:
            if not validate_url(args.url):
                raise ValidationError(f"Invalid URL: {args.url}")
            deep = not args.fast
            if args.dry_run:
                planned = plan_metadata_command(
                    args.url,
                    store.data,
                    backend.toolchain,
                    deep=deep,
                    playlist_items=args.items,
                )
                if args.json:
                    _emit_json({"ok": True, "dry_run": True, "planned_commands": [planned]})
                else:
                    sys.stdout.write(" ".join(planned) + "\n")
                return int(ExitCode.SUCCESS)

            target_out: str | None = (
                str(store.data.get("default_download_path", "."))
                if (args.thumbnails and not args.output_dir)
                else args.output_dir
            )

            try:
                doc = backend.extract_metadata(
                    args.url,
                    store.data,
                    deep=deep,
                    include_thumbnails=bool(args.thumbnails),
                    embed_thumbnails_base64=bool(args.embed_thumbnails),
                    output_dir=target_out,
                    playlist_items=args.items,
                )
            except RuntimeError as exc:
                raw_err = json.loads(str(exc))
                code = map_issues_to_exit_code(raw_err.get("issues", []))
                if args.json:
                    _emit_json({"ok": False, "error": raw_err})
                else:
                    sys.stderr.write(f"Metadata extraction failed: {raw_err.get('message')}\n")
                return int(code)

            written: list[str] = []
            if args.output_dir:
                written = export_metadata(
                    doc,
                    args.output_dir,
                    formats=(args.meta_format,),
                    name=args.name,
                )
                doc["exported_files"] = written

            if args.json or args.meta_format == "json":
                _emit_json({"ok": True, "metadata": doc})
            elif args.meta_format in {"markdown", "md"}:
                sys.stdout.write(render_metadata_markdown(doc))
            elif args.meta_format == "csv":
                sys.stdout.write(render_metadata_csv(doc))
            elif args.meta_format == "text":
                sys.stdout.write(render_metadata_text(doc))
            else:
                for path_str in written:
                    sys.stdout.write(path_str + "\n")
                if not written:
                    _emit_json({"ok": True, "metadata": doc})
            return int(ExitCode.SUCCESS)

        orchestrator = Orchestrator(
            backend=backend, config=store.data, cache_dir=cache_dir, log=log
        )

        if args.command == "audio":
            if not validate_url(args.url):
                raise ValidationError(f"Invalid URL: {args.url}")
            tr = TimeRange(start=parse_timestamp(args.start), end=parse_timestamp(args.end))
            job = Job(
                source=args.url,
                time_range=tr,
                media_options={"mode": "audio", "audio_format": args.audio_format},
                output=OutputSpec(
                    dir=args.output_dir or "",
                    formats=[args.audio_format] if tr.has_bounds else [],
                ),
                profile=args.profile,
            )
            res = orchestrator.run_job(
                job,
                jobs=args.jobs,
                dry_run=args.dry_run,
                cli_overrides={"mode": "audio", "audio_format": args.audio_format},
            )
            return _emit_result(res, as_json=args.json)

        if args.command == "video":
            if not validate_url(args.url):
                raise ValidationError(f"Invalid URL: {args.url}")
            tr = TimeRange(start=parse_timestamp(args.start), end=parse_timestamp(args.end))
            fmt_sel = (
                f"bv*[height<={args.quality}]+ba/b[height<={args.quality}]/bv*+ba/b"
                if args.quality
                else None
            )
            job = Job(
                source=args.url,
                time_range=tr,
                media_options={
                    "mode": "single",
                    "video_format": args.video_format,
                    "format": fmt_sel,
                },
                output=OutputSpec(dir=args.output_dir or ""),
                profile=args.profile,
            )
            res = orchestrator.run_job(
                job,
                jobs=args.jobs,
                dry_run=args.dry_run,
                cli_overrides={
                    "mode": "single",
                    "video_format": args.video_format,
                    "format": fmt_sel,
                },
            )
            return _emit_result(res, as_json=args.json)

        if args.command == "batch":
            batch_path = Path(args.file)
            if not batch_path.is_file():
                raise ValidationError(f"Batch file not found: {batch_path}")
            urls = [
                ln.strip()
                for ln in batch_path.read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]
            if not urls:
                raise ValidationError("Batch file contains no URLs.")
            for u in urls:
                if not validate_url(u):
                    raise ValidationError(f"Invalid URL in batch file: {u}")
            tracks = [TrackSpec(source=u) for u in urls]
            overrides: dict[str, Any] = {}
            if args.audio:
                overrides["mode"] = "audio"
            if args.media_format:
                key = "audio_format" if args.audio else "video_format"
                overrides[key] = args.media_format
            job = Job(
                tracks=tracks,
                output=OutputSpec(dir=args.output_dir or ""),
                profile=args.profile,
            )
            res = orchestrator.run_job(
                job, jobs=args.jobs, dry_run=args.dry_run, cli_overrides=overrides
            )
            return _emit_result(res, as_json=args.json)

        if args.command == "run":
            job = load_job_file(args.job_file)
            run_overrides = {"profile": args.profile} if args.profile else None
            if args.profile:
                job.profile = args.profile
            res = orchestrator.run_job(
                job, jobs=args.jobs, dry_run=args.dry_run, cli_overrides=run_overrides
            )
            return _emit_result(res, as_json=args.json)

        parser.print_help(sys.stderr)
        return int(ExitCode.USAGE_OR_VALIDATION)

    except ValidationError as exc:
        if getattr(args, "json", False):
            _emit_json(
                {"ok": False, "exit_code": int(ExitCode.USAGE_OR_VALIDATION), "error": str(exc)}
            )
        else:
            sys.stderr.write(f"Validation error: {exc}\n")
        return int(ExitCode.USAGE_OR_VALIDATION)
    except Exception as exc:
        if getattr(args, "json", False):
            _emit_json(
                {"ok": False, "exit_code": int(ExitCode.UNEXPECTED_ERROR), "error": str(exc)}
            )
        else:
            sys.stderr.write(f"Error: {exc}\n")
        return int(ExitCode.UNEXPECTED_ERROR)


if __name__ == "__main__":
    sys.exit(main())
