"""FastAPI application and local server launcher for yt-downloader."""

import asyncio
import json
import threading
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from yt_downloader.config import (
    AUDIO_FORMATS,
    VIDEO_CONTAINERS,
    ConfigStore,
    clean_user_input,
    ensure_directory,
    normalize_path,
    validate_url,
)
from yt_downloader.runner import build_download_args, inspect_media
from yt_downloader.toolchain import ToolchainInfo, detect_toolchain, is_windows_chromium_browser
from yt_downloader.web.job_manager import JobManager

STATIC_DIR = Path(__file__).resolve().parent / "static"
DIST_DIR = Path(__file__).resolve().parent / "dist"


class InspectRequest(BaseModel):
    url: str


class CreateJobRequest(BaseModel):
    url: str = ""
    mode: str = Field(default="single", pattern="^(single|playlist|audio|section|batch|resume)$")
    title: str | None = None
    output_dir: str | None = None
    video_format: str | None = None
    audio_format: str | None = None
    custom_format: str | None = None
    embed_subtitles: bool | None = None
    include_auto_subtitles: bool | None = None
    embed_thumbnails: bool | None = None
    use_sponsorblock: bool | None = None
    subtitle_langs: str | None = None
    section_start: str | None = None
    section_end: str | None = None
    force_keyframes: bool = False
    playlist_items: str | None = None
    batch_urls: list[str] | None = None


class RetryJobRequest(BaseModel):
    strategy: str = Field(
        pattern="^(cookies_file|firefox|sleep_default_no_tv|no_subtitles|best_format|remote_ejs)$"
    )
    cookies_file: str | None = None


class SettingsPatchRequest(BaseModel):
    default_download_path: str | None = None
    default_audio_format: str | None = None
    default_video_format: str | None = None
    use_sponsorblock: bool | None = None
    embed_thumbnails: bool | None = None
    embed_subtitles: bool | None = None
    include_auto_subtitles: bool | None = None
    subtitle_langs: str | None = None
    auth_mode: str | None = Field(default=None, pattern="^(none|cookies_file|browser)$")
    cookies_file: str | None = None
    cookies_browser: str | None = None
    use_rate_limit_protection: bool | None = None
    sleep_requests: float | None = None
    playlist_sleep_min: int | None = None
    playlist_sleep_max: int | None = None
    youtube_player_client: str | None = None
    use_remote_ejs: bool | None = None


def create_app(
    *,
    config_path: str | None = None,
    toolchain_override: ToolchainInfo | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    store = ConfigStore(config_path)
    toolchain = toolchain_override or detect_toolchain()
    jobs = JobManager(toolchain)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        jobs.shutdown()

    app = FastAPI(title="YT-BRUTAL // yt-downloader", version="0.1.0", lifespan=lifespan)
    app.state.store = store
    app.state.toolchain = toolchain
    app.state.jobs = jobs

    ui_dir = DIST_DIR if (DIST_DIR / "index.html").exists() else STATIC_DIR
    assets_dir = ui_dir / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")
    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(ui_dir / "index.html")

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        cfg = store.data
        browser = cfg.get("cookies_browser", "")
        return {
            "status": "ok",
            "toolchain": toolchain.to_dict(),
            "dpapi_risk": cfg.get("auth_mode") == "browser"
            and is_windows_chromium_browser(browser),
            "supported_video_containers": list(VIDEO_CONTAINERS),
            "supported_audio_formats": list(AUDIO_FORMATS),
        }

    @app.get("/api/settings")
    async def get_settings() -> dict[str, Any]:
        cfg = dict(store.data)
        cfg["dpapi_risk"] = cfg.get("auth_mode") == "browser" and is_windows_chromium_browser(
            cfg.get("cookies_browser", "")
        )
        return cfg

    @app.patch("/api/settings")
    async def patch_settings(payload: SettingsPatchRequest) -> dict[str, Any]:
        updates = {k: v for k, v in payload.model_dump().items() if v is not None}
        if "default_download_path" in updates:
            updates["default_download_path"] = normalize_path(updates["default_download_path"])
        if "cookies_file" in updates and updates["cookies_file"]:
            updates["cookies_file"] = normalize_path(updates["cookies_file"])
        updated = store.update(updates)
        updated["dpapi_risk"] = updated.get(
            "auth_mode"
        ) == "browser" and is_windows_chromium_browser(updated.get("cookies_browser", ""))
        return updated

    @app.post("/api/cookies/upload")
    async def upload_cookies(file: UploadFile = File(...)) -> dict[str, Any]:
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="Uploaded cookies file is empty.")
        target = store.path.parent / ".ytdl_cookies.txt"
        target.write_bytes(content)
        updated = store.update(
            {
                "auth_mode": "cookies_file",
                "cookies_file": str(target),
            }
        )
        return {"cookies_file": str(target), "settings": updated}

    @app.post("/api/inspect")
    async def inspect(payload: InspectRequest) -> dict[str, Any]:
        url = clean_user_input(payload.url)
        if not validate_url(url):
            raise HTTPException(
                status_code=400, detail="Please enter a valid YouTube or HTTP(S) URL."
            )
        try:
            return await asyncio.to_thread(inspect_media, url, store.data, toolchain)
        except RuntimeError as exc:
            try:
                err_data = json.loads(str(exc))
            except Exception:
                err_data = {"message": str(exc), "issues": []}
            raise HTTPException(status_code=422, detail=err_data) from exc

    @app.get("/api/jobs")
    async def list_jobs() -> dict[str, Any]:
        return {"jobs": jobs.list_jobs()}

    @app.post("/api/jobs", status_code=201)
    async def create_job(payload: CreateJobRequest) -> dict[str, Any]:
        url = clean_user_input(payload.url)
        batch_file_path: str | None = None

        if payload.mode == "batch":
            urls = [clean_user_input(u) for u in (payload.batch_urls or []) if clean_user_input(u)]
            if not urls:
                raise HTTPException(
                    status_code=400, detail="Provide at least one URL for batch download."
                )
            batch_target = store.path.parent / ".ytdl_batch_queue.txt"
            batch_target.write_text("\n".join(urls) + "\n", encoding="utf-8")
            batch_file_path = str(batch_target)
            display_url = f"{len(urls)} batch URLs"
        else:
            if not validate_url(url):
                raise HTTPException(status_code=400, detail="Invalid URL.")
            display_url = url

        output_dir = normalize_path(payload.output_dir or store.data["default_download_path"])
        if not ensure_directory(output_dir):
            raise HTTPException(
                status_code=400, detail=f"Cannot create output directory: {output_dir}"
            )

        try:
            args = build_download_args(
                mode=payload.mode,
                url=url,
                config=store.data,
                toolchain=toolchain,
                output_dir=output_dir,
                video_format=payload.video_format,
                audio_format=payload.audio_format,
                custom_format=clean_user_input(payload.custom_format or "") or None,
                embed_subtitles=payload.embed_subtitles,
                include_auto_subtitles=payload.include_auto_subtitles,
                embed_thumbnails=payload.embed_thumbnails,
                use_sponsorblock=payload.use_sponsorblock,
                subtitle_langs=payload.subtitle_langs,
                section_start=payload.section_start,
                section_end=payload.section_end,
                force_keyframes=payload.force_keyframes,
                playlist_items=payload.playlist_items,
                batch_file=batch_file_path,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        job = jobs.create_job(
            url=display_url,
            mode=payload.mode,
            title=payload.title or display_url,
            output_dir=output_dir,
            args=args,
        )
        return {"job": job.to_dict()}

    @app.get("/api/jobs/{job_id}")
    async def get_job(job_id: str) -> dict[str, Any]:
        job = jobs.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")
        return {"job": job.to_dict()}

    @app.post("/api/jobs/{job_id}/cancel")
    async def cancel_job(job_id: str) -> dict[str, Any]:
        job = jobs.cancel_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")
        return {"job": job.to_dict()}

    @app.post("/api/jobs/{job_id}/retry", status_code=201)
    async def retry_job(job_id: str, payload: RetryJobRequest) -> dict[str, Any]:
        cookies_path = (
            normalize_path(payload.cookies_file or store.data.get("cookies_file", "")) or None
        )
        try:
            new_job = jobs.retry_job(job_id, payload.strategy, cookies_file=cookies_path)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Job not found.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"job": new_job.to_dict()}

    @app.get("/api/jobs/{job_id}/events")
    async def job_events(job_id: str):
        job = jobs.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")

        loop = asyncio.get_running_loop()
        queue = jobs.subscribe(job_id, loop)

        async def event_stream():
            try:
                yield f"data: {json.dumps({'type': 'snapshot', 'job': job.to_dict()})}\n\n"
                if job.status in {"completed", "failed", "cancelled"}:
                    return
                assert queue is not None
                while True:
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=15.0)
                        yield f"data: {json.dumps(event)}\n\n"
                        if event.get("type") == "done":
                            break
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
            finally:
                if queue is not None:
                    jobs.unsubscribe(job_id, queue)

        return StreamingResponse(event_stream(), media_type="text/event-stream")

    return app


def run_server(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    """Launch the local FastAPI + Neobrutalism Web UI server."""
    url = f"http://{host}:{port}"
    print(f"\nYT-BRUTAL Web UI running at {url} (Press Ctrl+C to stop)\n")
    if open_browser:
        threading.Timer(0.9, lambda: webbrowser.open(url)).start()
    uvicorn.run(create_app(), host=host, port=port, log_level="warning")


def main() -> None:
    run_server(open_browser=True)
