"""Background download job manager with live progress parsing and one-click recovery."""

import asyncio
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from yt_downloader.diagnostics import ISSUE_DETAILS, apply_recovery_strategy
from yt_downloader.runner import execute_ytdlp, parse_progress_line
from yt_downloader.toolchain import ToolchainInfo


@dataclass
class DownloadJob:
    """Represents a queued, active, or finished yt-dlp download job."""

    id: str
    url: str
    mode: str
    title: str
    output_dir: str
    args: list[str]
    status: str = "queued"  # queued | running | completed | failed | cancelled
    stage: str = "queued"
    percent: float = 0.0
    speed: str = ""
    eta: str = ""
    total: str = ""
    logs: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    returncode: int | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)

    def to_dict(self, include_logs: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "url": self.url,
            "mode": self.mode,
            "title": self.title,
            "output_dir": self.output_dir,
            "status": self.status,
            "stage": self.stage,
            "percent": round(self.percent, 1),
            "speed": self.speed,
            "eta": self.eta,
            "total": self.total,
            "issues": list(self.issues),
            "issue_details": [
                {"code": code, **ISSUE_DETAILS[code]}
                for code in self.issues
                if code in ISSUE_DETAILS
            ],
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "returncode": self.returncode,
        }
        if include_logs:
            payload["logs"] = list(self.logs[-300:])
        return payload


class JobManager:
    """Thread-safe download queue manager with SSE event fan-out."""

    def __init__(self, toolchain: ToolchainInfo, max_workers: int = 2):
        self.toolchain = toolchain
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="ytdl-job")
        self._lock = threading.Lock()
        self._jobs: dict[str, DownloadJob] = {}
        self._subscribers: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = {}

    def create_job(
        self, *, url: str, mode: str, title: str, output_dir: str, args: list[str]
    ) -> DownloadJob:
        job_id = uuid.uuid4().hex[:10]
        job = DownloadJob(
            id=job_id,
            url=url,
            mode=mode,
            title=title or url,
            output_dir=output_dir,
            args=list(args),
        )
        with self._lock:
            self._jobs[job_id] = job
            self._subscribers[job_id] = []
        self._executor.submit(self._run_job, job_id)
        return job

    def list_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            jobs = sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)
            return [job.to_dict(include_logs=False) for job in jobs]

    def get_job(self, job_id: str) -> DownloadJob | None:
        with self._lock:
            return self._jobs.get(job_id)

    def cancel_job(self, job_id: str) -> DownloadJob | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            job.cancel_event.set()
            if job.status == "queued":
                job.status = "cancelled"
                job.stage = "cancelled"
                job.finished_at = time.time()
        self._notify(job_id, {"type": "state", "job": job.to_dict()})
        return job

    def retry_job(self, job_id: str, strategy: str, cookies_file: str | None = None) -> DownloadJob:
        with self._lock:
            old_job = self._jobs.get(job_id)
            if not old_job:
                raise KeyError(job_id)
            new_args = apply_recovery_strategy(old_job.args, strategy, cookies_file=cookies_file)
            new_title = f"{old_job.title} [retry: {strategy}]"
            url = old_job.url
            mode = old_job.mode
            output_dir = old_job.output_dir
        return self.create_job(
            url=url, mode=mode, title=new_title, output_dir=output_dir, args=new_args
        )

    def subscribe(self, job_id: str, loop: asyncio.AbstractEventLoop) -> asyncio.Queue | None:
        with self._lock:
            if job_id not in self._jobs:
                return None
            q: asyncio.Queue = asyncio.Queue()
            self._subscribers.setdefault(job_id, []).append((loop, q))
            return q

    def unsubscribe(self, job_id: str, q: asyncio.Queue) -> None:
        with self._lock:
            subs = self._subscribers.get(job_id, [])
            self._subscribers[job_id] = [(lp, queue) for (lp, queue) in subs if queue is not q]

    def _notify(self, job_id: str, event: dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subscribers.get(job_id, []))
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(q.put_nowait, event)
            except RuntimeError:
                pass

    def _run_job(self, job_id: str) -> None:
        job = self.get_job(job_id)
        if not job:
            return

        with self._lock:
            if job.cancel_event.is_set():
                job.status = "cancelled"
                job.stage = "cancelled"
                job.finished_at = time.time()
                return
            job.status = "running"
            job.stage = "starting"

        self._notify(job_id, {"type": "state", "job": job.to_dict()})

        def on_line(line: str) -> None:
            progress = parse_progress_line(line)
            with self._lock:
                job.logs.append(line)
                if len(job.logs) > 600:
                    job.logs = job.logs[-400:]
                if progress:
                    job.stage = progress["stage"]
                    job.percent = max(job.percent, float(progress.get("percent", 0.0)))
                    if "speed" in progress:
                        job.speed = progress["speed"]
                    if "eta" in progress:
                        job.eta = progress["eta"]
                    if "total" in progress:
                        job.total = progress["total"]
            self._notify(
                job_id,
                {
                    "type": "log",
                    "line": line,
                    "job": job.to_dict(include_logs=False),
                },
            )

        result = execute_ytdlp(
            job.args, self.toolchain, on_line=on_line, cancel_event=job.cancel_event
        )

        with self._lock:
            job.returncode = result.returncode
            job.issues = result.issues
            job.finished_at = time.time()
            if result.cancelled:
                job.status = "cancelled"
                job.stage = "cancelled"
            elif result.ok:
                job.status = "completed"
                job.stage = "done"
                job.percent = 100.0
                job.eta = "00:00"
            else:
                job.status = "failed"
                job.stage = "error"

        self._notify(job_id, {"type": "done", "job": job.to_dict()})

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False)
