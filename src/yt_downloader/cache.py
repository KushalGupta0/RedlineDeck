"""Content cache, resumable step manifests, partial cleanup, and pruning."""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from yt_downloader.models import SCHEMA_VERSION

_YT_ID_PATTERNS = (
    re.compile(r"(?:v=|youtu\.be/|shorts/|embed/)([A-Za-z0-9_-]{11})"),
    re.compile(r"^([A-Za-z0-9_-]{11})$"),
)


def extract_source_key(source: str) -> str:
    """Extract YouTube 11-char ID or compute a deterministic hash key for any URL/path."""
    cleaned = source.strip()
    for pattern in _YT_ID_PATTERNS:
        match = pattern.search(cleaned)
        if match:
            return match.group(1)
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:16]


def compute_sha256(file_path: Path) -> str:
    """Compute SHA-256 hex digest for an existing file."""
    h = hashlib.sha256()
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class StepRecord:
    """Recorded execution status for a single manifest step."""

    name: str
    status: str = "pending"  # pending | running | done | failed
    output_path: str = ""
    sha256: str = ""
    error: str = ""
    updated_at: float = field(default_factory=time.time)


class Manifest:
    """Resumable JSON execution manifest for a Job (secrets-free by design)."""

    def __init__(self, path: Path, job_id: str, ytdlp_version: str = ""):
        self.path = path
        self.job_id = job_id
        self.ytdlp_version = ytdlp_version
        self.steps: dict[str, StepRecord] = {}
        self.created_at = time.time()
        self.load()

    def load(self) -> None:
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return
        if not isinstance(raw, dict):
            return
        self.created_at = float(raw.get("created_at", self.created_at))
        if raw.get("ytdlp_version"):
            self.ytdlp_version = str(raw["ytdlp_version"])
        for step_name, entry in (raw.get("steps") or {}).items():
            if isinstance(entry, dict):
                self.steps[step_name] = StepRecord(
                    name=step_name,
                    status=str(entry.get("status", "pending")),
                    output_path=str(entry.get("output_path", "")),
                    sha256=str(entry.get("sha256", "")),
                    error=str(entry.get("error", "")),
                    updated_at=float(entry.get("updated_at", time.time())),
                )

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "job_id": self.job_id,
            "ytdlp_version": self.ytdlp_version,
            "created_at": self.created_at,
            "updated_at": time.time(),
            "steps": {
                name: {
                    "status": rec.status,
                    "output_path": rec.output_path,
                    "sha256": rec.sha256,
                    "error": rec.error,
                    "updated_at": rec.updated_at,
                }
                for name, rec in self.steps.items()
            },
        }
        self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def is_step_done(self, name: str) -> bool:
        rec = self.steps.get(name)
        if not rec or rec.status != "done" or not rec.output_path:
            return False
        target = Path(rec.output_path)
        if not target.is_file() or target.stat().st_size == 0:
            return False
        if rec.sha256:
            return compute_sha256(target) == rec.sha256
        return True

    def mark(
        self,
        name: str,
        status: str,
        *,
        output_path: Path | None = None,
        error: str = "",
    ) -> None:
        out_str = str(output_path) if output_path else ""
        digest = ""
        if status == "done" and output_path and output_path.is_file():
            digest = compute_sha256(output_path)
        self.steps[name] = StepRecord(
            name=name,
            status=status,
            output_path=out_str,
            sha256=digest,
            error=error,
            updated_at=time.time(),
        )
        self.save()


class CacheStore:
    """Manages full-length cached media sources and job manifests."""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.sources_dir = self.root / "sources"
        self.manifests_dir = self.root / "manifests"

    def ensure_dirs(self) -> None:
        self.sources_dir.mkdir(parents=True, exist_ok=True)
        self.manifests_dir.mkdir(parents=True, exist_ok=True)

    def discard_partials(self) -> int:
        """Delete stale .part/.ytdl and zero-byte corrupt files from sources cache."""
        if not self.sources_dir.exists():
            return 0
        removed = 0
        for item in self.sources_dir.iterdir():
            if not item.is_file():
                continue
            if item.name.endswith((".part", ".ytdl")) or item.stat().st_size == 0:
                item.unlink(missing_ok=True)
                removed += 1
        return removed

    def find_cached_source(self, source: str, format_key: str) -> Path | None:
        """Return a valid cached full-length file matching (source, format_key), if any."""
        if not self.sources_dir.exists():
            return None
        prefix = f"{extract_source_key(source)}__{self._safe_key(format_key)}."
        for item in self.sources_dir.iterdir():
            if (
                item.is_file()
                and item.name.startswith(prefix)
                and not item.name.endswith((".part", ".ytdl"))
                and item.stat().st_size > 0
            ):
                return item
        return None

    def source_template(self, source: str, format_key: str) -> str:
        """Return the yt-dlp output template for caching a full-length source."""
        self.ensure_dirs()
        key = f"{extract_source_key(source)}__{self._safe_key(format_key)}"
        return str(self.sources_dir / f"{key}.%(ext)s")

    def manifest_for(self, job_id: str, ytdlp_version: str = "") -> Manifest:
        """Load or initialize a resumable manifest for job_id."""
        self.ensure_dirs()
        return Manifest(self.manifests_dir / f"{job_id}.json", job_id, ytdlp_version)

    def list_entries(self) -> list[dict[str, Any]]:
        """List cached source files with size and age metadata."""
        if not self.sources_dir.exists():
            return []
        entries: list[dict[str, Any]] = []
        now = time.time()
        for item in sorted(
            self.sources_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True
        ):
            if not item.is_file():
                continue
            stat = item.stat()
            entries.append(
                {
                    "name": item.name,
                    "path": str(item),
                    "size_bytes": stat.st_size,
                    "age_days": round((now - stat.st_mtime) / 86400.0, 2),
                }
            )
        return entries

    def prune(
        self,
        *,
        max_age_days: float | None = None,
        max_size_mb: float | None = None,
    ) -> dict[str, Any]:
        """Evict cached files older than max_age_days or exceeding max_size_mb (LRU)."""
        if not self.sources_dir.exists():
            return {"removed_files": 0, "freed_bytes": 0}

        removed = 0
        freed = 0
        now = time.time()
        files = [p for p in self.sources_dir.iterdir() if p.is_file()]

        if max_age_days is not None:
            cutoff = now - (max_age_days * 86400.0)
            remaining: list[Path] = []
            for p in files:
                stat = p.stat()
                if stat.st_mtime < cutoff:
                    freed += stat.st_size
                    p.unlink(missing_ok=True)
                    removed += 1
                else:
                    remaining.append(p)
            files = remaining

        if max_size_mb is not None:
            budget = int(max_size_mb * 1024 * 1024)
            files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            running_total = 0
            for p in files:
                size = p.stat().st_size
                if running_total + size <= budget:
                    running_total += size
                else:
                    freed += size
                    p.unlink(missing_ok=True)
                    removed += 1

        return {"removed_files": removed, "freed_bytes": freed}

    def clear(self) -> dict[str, Any]:
        """Remove all cached sources and manifests."""
        removed = 0
        freed = 0
        for folder in (self.sources_dir, self.manifests_dir):
            if not folder.exists():
                continue
            for item in folder.iterdir():
                if item.is_file():
                    freed += item.stat().st_size
                    item.unlink(missing_ok=True)
                    removed += 1
        return {"removed_files": removed, "freed_bytes": freed}

    @staticmethod
    def _safe_key(raw: str) -> str:
        return re.sub(r"[^A-Za-z0-9_.-]+", "_", raw or "default")
