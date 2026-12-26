"""RedlineDeck v2: Pipeline-ready media & YouTube toolkit."""

from yt_downloader.api import (
    backend_version,
    download_audio,
    download_video,
    extract_metadata,
    inspect,
    run_job,
    run_job_file,
)
from yt_downloader.models import SCHEMA_VERSION, ExitCode, Job
from yt_downloader.orchestrator import OrchestratorResult

__version__ = "2.0.0"

__all__ = [
    "SCHEMA_VERSION",
    "ExitCode",
    "Job",
    "OrchestratorResult",
    "__version__",
    "backend_version",
    "download_audio",
    "download_video",
    "extract_metadata",
    "inspect",
    "run_job",
    "run_job_file",
]
