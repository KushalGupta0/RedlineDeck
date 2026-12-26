"""FastAPI web server & job manager integration tests."""

import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from yt_downloader.runner import ExecutionResult
from yt_downloader.toolchain import ToolchainInfo
from yt_downloader.web.app import create_app


def _make_test_client(tmp_path: Path) -> TestClient:
    tc = ToolchainInfo(
        ytdlp_path=r"C:\DevTools\yt-dlp\yt-dlp.EXE",
        ytdlp_version="2026.12.06",
        js_runtime_name="deno",
        js_runtime_path=r"C:\Users\pccva\.deno\bin\deno.EXE",
        js_runtime_version="deno 2.9.8",
        ffmpeg_path=r"C:\ffmpeg\bin\ffmpeg.exe",
        ffprobe_path=r"C:\ffmpeg\bin\ffprobe.exe",
        ffmpeg_version="9.0.2",
    )
    app = create_app(config_path=str(tmp_path / "web_cfg.json"), toolchain_override=tc)
    return TestClient(app)


def test_web_ui_serves_html_and_health(tmp_path: Path):
    with _make_test_client(tmp_path) as client:
        root = client.get("/")
        assert root.status_code == 200
        assert "RedlineDeck" in root.text
        assert "/assets/" in root.text

        health = client.get("/api/health")
        assert health.status_code == 200
        data = health.json()
        assert data["toolchain"]["ytdlp_version"] == "2026.12.06"
        assert data["toolchain"]["js_runtime_name"] == "deno"


def test_settings_patch_and_dpapi_risk_flag(tmp_path: Path):
    with (
        _make_test_client(tmp_path) as client,
        patch("yt_downloader.web.app.is_windows_chromium_browser", return_value=True),
    ):
        res = client.patch(
            "/api/settings", json={"auth_mode": "browser", "cookies_browser": "chrome"}
        )
        assert res.status_code == 200
        assert res.json()["dpapi_risk"] is True


def test_cookies_upload_activates_cookies_file(tmp_path: Path):
    with _make_test_client(tmp_path) as client:
        res = client.post(
            "/api/cookies/upload",
            files={"file": ("cookies.txt", b"# Netscape HTTP Cookie File\n", "text/plain")},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["settings"]["auth_mode"] == "cookies_file"
        assert Path(body["cookies_file"]).exists()


def test_job_lifecycle_failure_diagnosis_and_retry(tmp_path: Path):
    call_count = {"n": 0}

    def fake_execute(args, toolchain, on_line=None, cancel_event=None):
        call_count["n"] += 1
        if call_count["n"] == 1:
            if on_line:
                on_line("ERROR: [youtube] APVCgkqWcQ4: Sign in to confirm you're not a bot.")
            return ExecutionResult(returncode=1, output_lines=["bot"], issues=["bot_check"])
        if on_line:
            on_line("[download] 100.0% of 10.00MiB at 5.00MiB/s ETA 00:00")
        return ExecutionResult(returncode=0, output_lines=["done"], issues=[])

    with (
        patch("yt_downloader.web.job_manager.execute_ytdlp", side_effect=fake_execute),
        _make_test_client(tmp_path) as client,
    ):
        created = client.post(
            "/api/jobs",
            json={
                "mode": "single",
                "url": "https://www.youtube.com/watch?v=APVCgkqWcQ4",
                "output_dir": str(tmp_path / "dl"),
            },
        )
        assert created.status_code == 201
        job_id = created.json()["job"]["id"]

        job: dict[str, Any] = {}
        for _ in range(40):
            job = client.get(f"/api/jobs/{job_id}").json()["job"]
            if job["status"] == "failed":
                break
            time.sleep(0.02)

        assert job["status"] == "failed"
        assert "bot_check" in job["issues"]

        retried = client.post(f"/api/jobs/{job_id}/retry", json={"strategy": "sleep_default_no_tv"})
        assert retried.status_code == 201
        retry_id = retried.json()["job"]["id"]

        job2: dict[str, Any] = {}
        for _ in range(40):
            job2 = client.get(f"/api/jobs/{retry_id}").json()["job"]
            if job2["status"] == "completed":
                break
            time.sleep(0.02)

        assert job2["status"] == "completed"
        assert job2["percent"] == 100.0


def test_telemetry_headers_and_logs_endpoint(tmp_path: Path):
    with _make_test_client(tmp_path) as client:
        res = client.get("/api/health", headers={"X-Request-ID": "test-req-123"})
        assert res.status_code == 200
        assert res.headers.get("X-Request-ID") == "test-req-123"
        assert float(res.headers["X-Response-Time-Ms"]) >= 0.0

        logs_res = client.get("/api/logs")
        assert logs_res.status_code == 200
        payload = logs_res.json()
        assert payload["count"] >= 1
        assert any(
            item["request_id"] == "test-req-123" and item["path"] == "/api/health"
            for item in payload["logs"]
        )
