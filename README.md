# RedlineDeck v2 (`rld` // `YT-BRUTAL`)

> A scriptable, pipeline-ready media & YouTube toolkit powered by **yt-dlp**, **FFmpeg**, **Deno** (optional), **FastAPI**, and a multi-view **React + Vite Neobrutalism Web UI**.

---

## Highlights

- **Scriptable `rld` CLI**: Non-interactive subcommands (`audio`, `video`, `batch`, `run`, `info`, `doctor`, `cache`, `profile`, `update`, `web`) with `--json` (`schema_version: "2.0"`), `--dry-run`, and deterministic exit codes `0–7`.
- **Declarative YAML Pipelines (`rld run job.yaml`)**: Cut multiple YouTube or local tracks, loudness-normalize (`loudnorm`), crossfade, fade, and export multiple formats (`[mp3, wav]`) in a **single FFmpeg filter graph**.
- **Resilient & Cached**: Full-length source cache keyed by video ID + format, SHA-256 resumable step manifests, parallel downloads (`--jobs N`), exponential backoff + automatic recovery chain, and `.redline.json` provenance sidecars.
- **Multi-View Neobrutalist Web UI (`uv run yt-web`)**: Extract, Inspector (human-friendly stream sizes & codecs), Live SSE Queue, and Auth/System views.
- **Cross-Platform (Python >= 3.10)**: Works on Windows, Linux, macOS, WSL, and Android **Termux**.

---

## Quick Start

### 1. Install OS Tools (`ffmpeg`, `yt-dlp`, `uv`, optional `deno`)

- **Windows (PowerShell)**:
  ```powershell
  .\scripts\install-tools.ps1
  ```
- **macOS / Linux**:
  ```bash
  chmod +x scripts/install-tools.sh && ./scripts/install-tools.sh
  ```
- **Android (Termux)**:
  ```bash
  chmod +x scripts/install-termux.sh && ./scripts/install-termux.sh
  ```

### 2. Run Diagnostics
```bash
uv run rld doctor
uv run rld doctor --offline --json
```

### 3. CLI Pipeline Examples

```bash
# Cut an audio slice directly to WAV
rld audio "https://youtu.be/APVCgkqWcQ4" -f wav --start 0:10 --end 0:40 -o ./out

# Download capped 1080p video
rld video "https://youtu.be/APVCgkqWcQ4" -q 1080 -f mkv -o ./out

# Parallel batch download with podcast profile
rld batch urls.txt --profile podcast --jobs 4

# Dry-run any pipeline or YAML job without downloading
rld run remix.yaml --dry-run --json

# Extract full metadata & playlist length report for AI / analysers
rld metadata "https://www.youtube.com/playlist?list=PL..." -f all -o ./out --thumbnails

# Fast playlist summary as Markdown (with playback speed watch times)
rld meta "https://www.youtube.com/playlist?list=PL..." --fast -f markdown

# Embed base64 thumbnails inside a standalone JSON report
rld metadata "https://www.youtube.com/playlist?list=PL..." --items 1-10 --embed-thumbnails --json

# Launch the interactive menu (default with no args) or Web UI
rld
uv run yt-web
```

---

## Declarative Job File (`remix.yaml`)

```yaml
version: 1
profile: remix
output:
  dir: ./out
  name: remix
  formats: [mp3, wav]
tracks:
  - name: Kala Rang Da Paranda
    url: https://youtu.be/5I7rfkgmpIE
    start: "0:10"
    end: "0:40"
  - name: Kajra Re
    url: https://youtu.be/4dsFQFCvVGU
    start: "0:40"
    end: "2:20"
stages:
  - normalize: { lufs: -14 }
  - crossfade: { seconds: 2, curve: tri }
  - fade: { in: 1, out: 3 }
```

Run it with:
```bash
rld run remix.yaml
```

---

## Python API

```python
from yt_downloader import download_audio, extract_metadata, inspect, run_job_file

info = inspect("https://youtu.be/APVCgkqWcQ4")
meta = extract_metadata(
    "https://www.youtube.com/playlist?list=PL...",
    include_thumbnails=True,
    export_formats=("json", "markdown", "csv"),
    output_dir="./out",
)
res = download_audio("https://youtu.be/APVCgkqWcQ4", audio_format="wav", start="0:10", end="0:40")
mix = run_job_file("remix.yaml")
```

---

## Exit Codes

| Code | Meaning |
| :--- | :--- |
| `0` | Success |
| `1` | Unexpected error |
| `2` | Usage or validation error |
| `3` | Missing dependency (`yt-dlp`, `ffmpeg`) |
| `4` | Authentication or bot check required |
| `5` | Network failure / HTTP 429 rate-limit |
| `6` | Requested format or range unavailable |
| `7` | Batch finished with partial failures |

---

## Architecture

```text
src/yt_downloader/
├── models.py        # Unified Job model, timestamp parser, strict YAML validator, ExitCode
├── profiles.py      # Built-in presets (remix, podcast, archive) & layered resolution
├── cache.py         # Full-length source cache, SHA-256 manifests, LRU/age pruning
├── stages.py        # Single-pass FFmpeg filter-graph compiler & optional audio extras
├── backends.py      # Swappable DownloaderBackend interface & YtDlpBackend (update/pin)
├── hooks.py         # Lifecycle shell & HTTP webhook triggers
├── provenance.py    # Secrets-free .redline.json sidecar writer
├── orchestrator.py  # Parallel, resilient pipeline runner with auto-recovery
├── doctor.py        # Cross-platform readiness diagnostics
├── api.py           # Public Python API
├── rld.py           # Scriptable `rld` CLI entrypoint
├── cli.py           # Interactive terminal menu
└── web/             # FastAPI + SSE server + built React/Vite Neobrutalism UI
```

---

## Testing & Linting

```bash
uv sync --extra web
uv run ruff check src tests scripts youtube_downloader_cli.py
uv run mypy src scripts youtube_downloader_cli.py
uv run pyright
uv run pytest -v
```

---

## Responsible Use

Downloading and remixing content is intended for personal, educational, and authorized use. Publishing remixes or redistributing third-party recordings generally requires permission from the original rights holders. RedlineDeck writes source provenance sidecars (`.redline.json`) next to outputs to help track sources and never includes functionality to bypass DRM or access controls.
