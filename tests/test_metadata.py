"""Unit and integration tests for video/playlist metadata extraction and exporters."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from yt_downloader import SCHEMA_VERSION, ExitCode
from yt_downloader.metadata import (
    compute_playlist_stats,
    download_thumbnails,
    export_metadata,
    format_duration_hms,
    normalize_metadata_payload,
    render_metadata_csv,
    render_metadata_markdown,
    render_metadata_text,
)
from yt_downloader.rld import main as rld_main
from yt_downloader.toolchain import ToolchainInfo
from yt_downloader.web.app import create_app


def _sample_video_payload() -> dict:
    return {
        "id": "APVCgkqWcQ4",
        "title": "Computer Networks One Shot",
        "description": "Full GATE course covering OSI, TCP/IP, routing.",
        "webpage_url": "https://www.youtube.com/watch?v=APVCgkqWcQ4",
        "uploader": "KnowledgeGATE",
        "channel": "KnowledgeGATE",
        "duration": 3665,
        "upload_date": "20241231",
        "view_count": 737200,
        "like_count": 21000,
        "comment_count": 950,
        "categories": ["Education"],
        "tags": ["networking", "gate", "cs"],
        "thumbnails": [
            {"url": "https://example.com/small.jpg", "width": 320, "height": 180},
            {"url": "https://example.com/hd.jpg", "width": 1280, "height": 720},
        ],
        "chapters": [
            {"title": "Intro", "start_time": 0, "end_time": 300},
            {"title": "OSI Model", "start_time": 300, "end_time": 1200},
        ],
        "subtitles": {"en": []},
        "automatic_captions": {"hi": [], "live_chat": []},
    }


def _sample_playlist_payload() -> dict:
    return {
        "_type": "playlist",
        "id": "PL1234567890",
        "title": "Systems Engineering Series",
        "description": "Deep dives into distributed systems.",
        "webpage_url": "https://www.youtube.com/playlist?list=PL1234567890",
        "channel": "Systems Lab",
        "entries": [
            {
                "id": "AAAAAAAAAAA",
                "title": "Part 1: Consensus",
                "description": "Raft and Paxos overview.",
                "duration": 600,
                "view_count": 10000,
                "like_count": 500,
                "thumbnails": [{"url": "https://example.com/p1.jpg", "width": 640, "height": 360}],
            },
            {
                "id": "BBBBBBBBBBB",
                "title": "Part 2: Replication",
                "description": "Leader-follower replication.",
                "duration": 1800,
                "view_count": 25000,
                "like_count": 1200,
            },
            None,
        ],
    }


def test_format_duration_hms():
    assert format_duration_hms(65) == "1:05"
    assert format_duration_hms(3665) == "1:01:05"
    assert format_duration_hms(None) == ""


def test_normalize_single_video_metadata():
    doc = normalize_metadata_payload(
        _sample_video_payload(),
        "https://www.youtube.com/watch?v=APVCgkqWcQ4",
    )
    assert doc["schema_version"] == SCHEMA_VERSION
    assert doc["kind"] == "video"

    v = doc["video"]
    assert v["title"] == "Computer Networks One Shot"
    assert v["duration_hms"] == "1:01:05"
    assert v["upload_date_iso"] == "2024-12-31"
    assert v["thumbnail_url"] == "https://example.com/hd.jpg"
    assert len(v["chapters"]) == 2
    assert v["chapters"][1]["start_text"] == "5:00"
    assert v["subtitles_available"] == {"manual": ["en"], "auto": ["hi"]}
    assert v["has_captions"] is True


def test_playlist_stats_and_fallback_thumbnail():
    doc = normalize_metadata_payload(
        _sample_playlist_payload(),
        "https://www.youtube.com/playlist?list=PL1234567890",
    )
    assert doc["kind"] == "playlist"

    summary = doc["summary"]
    assert summary["total_videos"] == 3
    assert summary["available_videos"] == 2
    assert summary["unavailable_videos"] == 1
    assert summary["total_duration_seconds"] == 2400.0
    assert summary["total_duration_hms"] == "40:00"
    assert summary["average_duration_seconds"] == 1200.0
    assert summary["shortest_video"]["id"] == "AAAAAAAAAAA"
    assert summary["longest_video"]["id"] == "BBBBBBBBBBB"
    assert summary["duration_at_speed"]["2x"]["hms"] == "20:00"
    assert summary["total_views"] == 35000
    assert summary["total_likes"] == 1700

    # Second video had no thumbnails array -> YouTube fallback URL
    assert doc["videos"][1]["thumbnail_url"] == "https://i.ytimg.com/vi/BBBBBBBBBBB/hqdefault.jpg"
    assert doc["playlist"]["thumbnail_url"] == "https://example.com/p1.jpg"


def test_compute_playlist_stats_empty():
    stats = compute_playlist_stats([])
    assert stats["total_videos"] == 0
    assert stats["total_duration_seconds"] == 0.0
    assert stats["shortest_video"] is None
    assert stats["longest_video"] is None


def test_download_thumbnails_and_base64_embedding(tmp_path: Path):
    doc = normalize_metadata_payload(
        _sample_playlist_payload(),
        "https://www.youtube.com/playlist?list=PL1234567890",
    )

    def fake_fetch(url: str) -> tuple[bytes, str]:
        if "BBBBBBBBBBB" in url:
            raise OSError("network flake")
        return b"\x89PNGfake", "image/png"

    download_thumbnails(doc, output_dir=tmp_path, embed_base64=True, fetcher=fake_fetch)
    assert doc["thumbnails_downloaded"] == 2
    cover_path = Path(doc["playlist"]["thumbnail_path"])
    assert cover_path.is_file()
    assert doc["playlist"]["thumbnail_data_uri"].startswith("data:image/png;base64,")
    assert Path(doc["videos"][0]["thumbnail_path"]).is_file()
    assert doc["videos"][1]["thumbnail_path"] == ""


def test_renderers_and_export_metadata(tmp_path: Path):
    doc = normalize_metadata_payload(
        _sample_playlist_payload(),
        "https://www.youtube.com/playlist?list=PL1234567890",
    )
    md = render_metadata_markdown(doc)
    assert "# Playlist: Systems Engineering Series" in md
    assert "Playback Speed Calculator" in md
    assert "Raft and Paxos overview." in md

    csv_text = render_metadata_csv(doc)
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    assert len(rows) == 3
    assert rows[0]["title"] == "Part 1: Consensus"

    txt = render_metadata_text(doc)
    assert "PLAYLIST: Systems Engineering Series" in txt
    assert "AT SPEED:" in txt

    written = export_metadata(doc, tmp_path, formats=("all",), name="sys_series")
    assert len(written) == 4
    assert (tmp_path / "sys_series.metadata.json").is_file()
    assert (tmp_path / "sys_series.metadata.md").is_file()
    assert (tmp_path / "sys_series.metadata.csv").is_file()
    assert (tmp_path / "sys_series.metadata.txt").is_file()


def test_rld_metadata_cli_dry_run_and_validation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    code = rld_main(
        [
            "metadata",
            "https://www.youtube.com/playlist?list=PL1234567890",
            "--items",
            "1-5",
            "--dry-run",
            "--json",
        ]
    )
    assert code == ExitCode.SUCCESS
    out = json.loads(capsys.readouterr().out)
    assert out["schema_version"] == SCHEMA_VERSION
    assert out["dry_run"] is True
    assert "--playlist-items" in out["planned_commands"][0]

    bad_code = rld_main(["meta", "not-a-url", "--json"])
    assert bad_code == ExitCode.USAGE_OR_VALIDATION
    err = json.loads(capsys.readouterr().out)
    assert err["ok"] is False

    sample_doc = normalize_metadata_payload(
        _sample_video_payload(),
        "https://www.youtube.com/watch?v=APVCgkqWcQ4",
    )
    with patch("yt_downloader.backends.YtDlpBackend.extract_metadata", return_value=sample_doc):
        ok_code = rld_main(
            [
                "metadata",
                "https://www.youtube.com/watch?v=APVCgkqWcQ4",
                "-f",
                "markdown",
                "-o",
                str(tmp_path),
                "--name",
                "cn_notes",
            ]
        )
    assert ok_code == ExitCode.SUCCESS
    md_out = capsys.readouterr().out
    assert "# Computer Networks One Shot" in md_out
    assert (tmp_path / "cn_notes.metadata.md").is_file()


def test_api_metadata_endpoint(tmp_path: Path):
    tc = ToolchainInfo(ytdlp_path="yt-dlp", ytdlp_version="2026.12.06")
    app = create_app(config_path=str(tmp_path / "cfg.json"), toolchain_override=tc)
    sample_doc = normalize_metadata_payload(
        _sample_playlist_payload(),
        "https://www.youtube.com/playlist?list=PL1234567890",
    )
    with (
        patch("yt_downloader.web.app.extract_metadata", return_value=sample_doc),
        TestClient(app) as client,
    ):
        res = client.post(
            "/api/metadata",
            json={
                "url": "https://www.youtube.com/playlist?list=PL1234567890",
                "save_to_disk": True,
                "export_formats": ["json", "markdown"],
                "output_dir": str(tmp_path),
            },
        )
    assert res.status_code == 200
    body = res.json()
    assert body["metadata"]["kind"] == "playlist"
    assert "Playback Speed Calculator" in body["markdown"]
    assert len(body["exported_files"]) == 2
