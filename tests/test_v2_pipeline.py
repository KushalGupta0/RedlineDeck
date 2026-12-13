"""Comprehensive RedlineDeck v2 pipeline, filter-graph, audio, and CLI contract tests."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from yt_downloader import (
    SCHEMA_VERSION,
    ExitCode,
    Job,
    __version__,
)
from yt_downloader.backends import DownloaderBackend
from yt_downloader.cache import CacheStore, extract_source_key
from yt_downloader.models import (
    StageSpec,
    TimeRange,
    TrackSpec,
    ValidationError,
    load_job_file,
    map_issues_to_exit_code,
    parse_timestamp,
)
from yt_downloader.orchestrator import Orchestrator
from yt_downloader.profiles import get_profile, resolve_effective_options
from yt_downloader.rld import main as rld_main
from yt_downloader.runner import ExecutionResult
from yt_downloader.stages import (
    TrackInput,
    build_ffmpeg_pipeline,
    compile_filter_graph,
    run_ffmpeg_pipeline,
)
from yt_downloader.toolchain import ToolchainInfo


class FakeBackend(DownloaderBackend):
    """Mocked backend creating deterministic source files without hitting YouTube."""

    name = "fake"

    def __init__(self, *, fail_urls: set[str] | None = None, issues: list[str] | None = None):
        self.toolchain = ToolchainInfo(
            ytdlp_path="yt-dlp",
            ytdlp_version="2026.12.06",
            ffmpeg_path=shutil.which("ffmpeg") or "ffmpeg",
            ffprobe_path=shutil.which("ffprobe") or "ffprobe",
            ffmpeg_version="9.0.2",
        )
        self.fail_urls = fail_urls or set()
        self.issues = issues or []
        self.calls: list[list[str]] = []

    def version(self) -> str | None:
        return self.toolchain.ytdlp_version

    def capabilities(self) -> dict[str, Any]:
        return {"backend": self.name, "version": self.version()}

    def inspect(self, url: str, config: dict[str, Any]) -> dict[str, Any]:
        return {"id": extract_source_key(url), "title": "Mock Title", "recommended_presets": []}

    def download(
        self,
        args: list[str],
        *,
        on_line: Any = None,
        cancel_event: Any = None,
    ) -> ExecutionResult:
        self.calls.append(list(args))
        url = args[-1]
        if url in self.fail_urls:
            return ExecutionResult(returncode=1, output_lines=["failed"], issues=list(self.issues))

        out_idx = args.index("--output")
        tmpl = args[out_idx + 1]
        dest = Path(tmpl.replace("%(ext)s", "wav"))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"RIFFmockdata")
        return ExecutionResult(returncode=0, output_lines=["done"], issues=[])

    def update(self, pin: str | None = None) -> tuple[bool, str]:
        return (True, f"pinned {pin}" if pin else "updated")


def test_timestamp_parsing_and_validation():
    assert parse_timestamp("0:10") == 10.0
    assert parse_timestamp("1:02:03") == 3723.0
    assert parse_timestamp("45.5") == 45.5
    assert parse_timestamp(12) == 12.0
    assert parse_timestamp(None) is None

    with pytest.raises(ValidationError, match="Invalid timestamp"):
        parse_timestamp("1:2:3:4")
    with pytest.raises(ValidationError, match="non-negative"):
        parse_timestamp(-5)
    with pytest.raises(ValidationError, match="End time"):
        TimeRange(start=30.0, end=10.0)


def test_strict_yaml_job_validation(tmp_path: Path):
    good = tmp_path / "remix.yaml"
    good.write_text(
        """
version: 1
profile: remix
output:
  dir: ./out
  name: mix
  formats: [mp3, wav]
tracks:
  - name: Track 1
    url: https://youtu.be/5I7rfkgmpIE
    start: "0:10"
    end: "0:40"
  - name: Track 2
    url: https://youtu.be/4dsFQFCvVGU
    start: "0:40"
    end: "2:20"
stages:
  - normalize: {lufs: -14}
  - crossfade: {seconds: 2, curve: tri}
  - fade: {in: 1, out: 3}
""".strip(),
        encoding="utf-8",
    )
    job = load_job_file(good)
    assert job.profile == "remix"
    assert len(job.tracks) == 2
    assert job.tracks[0].time_range.start == 10.0
    assert job.stages[1].name == "crossfade"

    bad_key = tmp_path / "bad_key.yaml"
    bad_key.write_text("version: 1\nsource: https://youtu.be/APVCgkqWcQ4\nunknown_field: 1\n")
    with pytest.raises(ValidationError, match="Unknown key"):
        load_job_file(bad_key)

    bad_stage = tmp_path / "bad_stage.yaml"
    bad_stage.write_text(
        "version: 1\nsource: https://youtu.be/APVCgkqWcQ4\nstages:\n  - autotune_magic\n"
    )
    with pytest.raises(ValidationError, match="Unknown processing stage"):
        load_job_file(bad_stage)


def test_profile_resolution_precedence():
    cfg = {
        "default_audio_format": "mp3",
        "audio_format": "mp3",
        "cookies_file": "secret_cookie.txt",
        "profiles": {"podcast": {"bitrate": "192k"}},
    }
    pod = get_profile("podcast", cfg)
    assert pod["bitrate"] == "192k"

    effective = resolve_effective_options(
        config=cfg,
        profile_name="remix",
        job_options={"bitrate": "320k"},
        cli_overrides={"audio_format": "flac"},
    )
    assert effective["sample_rate"] == 44100
    assert effective["bitrate"] == "320k"
    assert effective["audio_format"] == "flac"


def test_golden_ffmpeg_filter_graph():
    tracks = [
        TrackInput(path=Path("a.wav"), time_range=TimeRange(start=10.0, end=40.0), name="A"),
        TrackInput(path=Path("b.wav"), time_range=TimeRange(start=40.0, end=140.0), name="B"),
    ]
    stages = [
        StageSpec(name="normalize", options={"lufs": -14}),
        StageSpec(name="crossfade", options={"seconds": 2, "curve": "tri"}),
        StageSpec(name="fade", options={"in": 1, "out": 3}),
    ]
    graph, out_pad, applied = compile_filter_graph(tracks, stages)
    expected = (
        "[0:a]atrim=start=10.000:end=40.000,asetpts=PTS-STARTPTS,"
        "loudnorm=I=-14.0:TP=-1.5:LRA=11[t0];"
        "[1:a]atrim=start=40.000:end=140.000,asetpts=PTS-STARTPTS,"
        "loudnorm=I=-14.0:TP=-1.5:LRA=11[t1];"
        "[t0][t1]acrossfade=d=2:c1=tri:c2=tri[cf1];"
        "[cf1]afade=t=in:st=0:d=1,areverse,afade=t=in:st=0:d=3,areverse[aout]"
    )
    assert graph == expected
    assert out_pad == "[aout]"
    assert applied == ["normalize", "crossfade", "fade"]


def test_real_ffmpeg_audio_tone_pipeline(tmp_path: Path):
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("ffmpeg/ffprobe not installed")

    tone_a = tmp_path / "tone_a.wav"
    tone_b = tmp_path / "tone_b.wav"
    subprocess.run(
        [ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", str(tone_a)],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=660:duration=2", str(tone_b)],
        check=True,
        capture_output=True,
    )

    out_wav = tmp_path / "out" / "remix.wav"
    out_mp3 = tmp_path / "out" / "remix.mp3"
    pipe = build_ffmpeg_pipeline(
        [
            TrackInput(path=tone_a, time_range=TimeRange(start=0.0, end=2.0)),
            TrackInput(path=tone_b, time_range=TimeRange(start=0.0, end=2.0)),
        ],
        [
            StageSpec(name="crossfade", options={"seconds": 1, "curve": "tri"}),
            StageSpec(name="fade", options={"in": 0.2, "out": 0.3}),
        ],
        [out_wav, out_mp3],
        ffmpeg_bin=ffmpeg,
    )
    run_ffmpeg_pipeline(pipe)
    assert out_wav.is_file()
    assert out_wav.stat().st_size > 0
    assert out_mp3.is_file()
    assert out_mp3.stat().st_size > 0

    probe = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(out_wav),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    duration = float(probe.stdout.strip())
    assert 2.8 <= duration <= 3.2


def test_cache_manifest_reuse_and_no_secret_leak(tmp_path: Path):
    cache_dir = tmp_path / "cache"
    backend = FakeBackend()
    orch = Orchestrator(
        backend=backend,
        config={"cookies_file": "/secret/my_cookies.txt", "default_download_path": str(tmp_path)},
        cache_dir=cache_dir,
    )

    job1 = Job(source="https://youtu.be/APVCgkqWcQ4", output=Job().output)
    job1.output.dir = str(tmp_path / "out")
    res1 = orch.run_job(job1)
    assert res1.ok
    assert len(backend.calls) == 1

    # Second run on same source reuses cached full-length source without calling backend again
    job2 = Job(source="https://youtu.be/APVCgkqWcQ4", output=job1.output)
    res2 = orch.run_job(job2)
    assert res2.ok
    assert len(backend.calls) == 1

    # Verify neither manifest nor sidecar contains cookie paths
    manifest_text = (cache_dir / "manifests" / f"{job1.id}.json").read_text(encoding="utf-8")
    sidecar_text = Path(res1.sidecars[0]).read_text(encoding="utf-8")
    assert "my_cookies.txt" not in manifest_text
    assert "my_cookies.txt" not in sidecar_text

    # Prune & clear
    store = CacheStore(cache_dir)
    assert len(store.list_entries()) == 1
    pruned = store.prune(max_size_mb=0)
    assert pruned["removed_files"] == 1


def test_orchestrator_batch_partial_failure_and_auto_recovery(tmp_path: Path):
    backend = FakeBackend(
        fail_urls={"https://youtu.be/BAD00000001"},
        issues=["bot_check"],
    )
    orch = Orchestrator(backend=backend, config={}, cache_dir=tmp_path / "cache")
    job = Job(
        tracks=[
            TrackSpec(source="https://youtu.be/APVCgkqWcQ4", name="good"),
            TrackSpec(source="https://youtu.be/BAD00000001", name="bad"),
        ],
    )
    job.output.dir = str(tmp_path / "out")
    res = orch.run_job(job, jobs=2)
    assert res.exit_code == ExitCode.BATCH_PARTIAL_FAILURE
    assert len(res.outputs) == 1
    assert len(res.failed_items) == 1
    assert map_issues_to_exit_code(["bot_check"]) == ExitCode.AUTH_REQUIRED
    assert map_issues_to_exit_code(["rate_limit"]) == ExitCode.NETWORK_FAILURE
    assert map_issues_to_exit_code(["format_unavailable"]) == ExitCode.FORMAT_OR_RANGE_UNAVAILABLE


def test_rld_cli_json_dry_run_and_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    assert __version__ == "2.0.0"

    # rld doctor --offline --json
    code = rld_main(["doctor", "--offline", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert out["schema_version"] == SCHEMA_VERSION
    assert code in {0, 3}

    # rld profile list --json
    assert rld_main(["profile", "list", "--json"]) == ExitCode.SUCCESS
    prof_out = json.loads(capsys.readouterr().out)
    assert "remix" in prof_out["profiles"]

    # rld audio --dry-run --json
    assert (
        rld_main(
            [
                "audio",
                "https://youtu.be/APVCgkqWcQ4",
                "-f",
                "wav",
                "--start",
                "0:10",
                "--end",
                "0:40",
                "-o",
                str(tmp_path),
                "--dry-run",
                "--json",
            ]
        )
        == ExitCode.SUCCESS
    )
    dry_out = json.loads(capsys.readouterr().out)
    assert dry_out["schema_version"] == SCHEMA_VERSION
    assert dry_out["dry_run"] is True
    assert len(dry_out["planned_commands"]) == 2

    # Invalid URL -> ExitCode 2
    bad_code = rld_main(["audio", "not-a-valid-url", "--json"])
    assert bad_code == ExitCode.USAGE_OR_VALIDATION
    err_out = json.loads(capsys.readouterr().out)
    assert err_out["ok"] is False


def test_rld_no_args_launches_interactive_menu():
    with patch("yt_downloader.cli.YouTubeDownloaderCLI") as mock_cli:
        assert rld_main([]) == ExitCode.SUCCESS
        mock_cli.return_value.run.assert_called_once()
