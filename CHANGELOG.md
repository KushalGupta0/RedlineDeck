# Changelog

All notable changes to **RedlineDeck (`yt-downloader`)** are documented in this file.
Any change to CLI flags, exit codes, JSON schemas, or YAML job file keys requires a changelog entry.

## [Unreleased]

### Added
- **Full-Stack Telemetry & Error Logger**:
  - FastAPI latency/error middleware adding `X-Request-ID` & `X-Response-Time-Ms` headers, structured JSON `500` error responses, slow-request warnings (`>= 1000ms`), and `GET /api/logs`.
  - Frontend logger (`frontend/src/logger.js`) capturing runtime errors, unhandled rejections, `console.error`/`warn`, `PerformanceObserver` timings (navigation, FCP, LCP, CLS, long tasks, slow interactions/resources), event loop lag, API total/server/overhead latency, and SSE lifecycle events.
  - React `ErrorBoundary`, `<Profiler>` render tracking, and **`LOGS`** tab (`LogsView`) with filters, KPI cards, backend log inspection, and JSON export.
  - Vite dev proxy latency/error logger returning structured `503` (`BACKEND_OFFLINE`) on `ECONNREFUSED` and `/__telemetry` terminal mirror.

### Changed
- Updated frontend HTML `<title>` to `RedlineDeck`.

## [2.1.0] - 2026-12-26

### Added
- **Video & Playlist Metadata Extractor (`metadata.py`)**:
  - Extracts title, description, channel details, upload dates, view/like/comment counts, categories, tags, chapters, captions availability, and highest-resolution thumbnails (with YouTube `hqdefault.jpg` fallback).
  - Computes **playlist length calculator stats**: total/available/unavailable videos, total & average length, shortest/longest entries, total views/likes, and playback speed durations (`1.25x`, `1.5x`, `1.75x`, `2.0x`).
  - Supports **thumbnail attachment**: local downloads under `<output_dir>/thumbnails/` and optional base64 `thumbnail_data_uri` embedding for AI workflows.
  - Export renderers: **JSON**, **AI-ready Markdown**, **CSV**, and **plain text**.
- **CLI, Python API, Web API & UI Integrations**:
  - `rld metadata URL` (alias `meta`) with `-f {json,markdown,md,csv,text,all}`, `-o DIR`, `--name`, `--fast`, `--items`, `--thumbnails`, `--embed-thumbnails`, `--dry-run`, `--json`.
  - Public Python API function `yt_downloader.extract_metadata(...)` and `YtDlpBackend.extract_metadata(...)`.
  - Interactive CLI Option `12` (`Extract Video / Playlist Metadata Report`).
  - FastAPI `POST /api/metadata` endpoint and **`AI / DETAILS`** tab in the React `InspectorView` with copy/download buttons and playlist length calculator preview.

## [2.0.0] - 2026-12-13

### Added
- **Scriptable `rld` CLI** with subcommands:
  - `rld audio URL [-f FORMAT] [-o DIR] [--start TS] [--end TS]`
  - `rld video URL [-q HEIGHT] [-f CONTAINER] [-o DIR] [--start TS] [--end TS]`
  - `rld batch FILE [--profile NAME] [--jobs N] [--audio]`
  - `rld run JOB_YAML`
  - `rld info URL`
  - `rld doctor [--offline]`
  - `rld cache list | prune [--days N] [--max-mb M] | clear`
  - `rld profile list | show NAME`
  - `rld update [--pin VERSION]`
  - `rld web [--host HOST] [--port PORT]`
- **Global CLI Flags**: `--json`, `--quiet`, `--verbose`, `--profile`, `--config`, `--cache-dir`, `--jobs`, `--dry-run`, `--no-color`.
- **Stable Exit Codes (`0–7`)** and **`schema_version: "2.0"`** JSON output contract on `stdout` (logs/progress on `stderr`).
- **Unified `Job` Model & Strict YAML Validator** (`version: 1|2`, `profile`, `output`, `tracks`, `stages`, `hooks`, `retry`, `pin_ytdlp`).
- **Single-Pass FFmpeg Filter-Graph Compiler** supporting `trim`, `normalize`, `gain`, `silence_trim`, `crossfade`, `concat`, `fade`, `convert`, `tag`, and multi-output `asplit`.
- **Content Cache & Resumable Manifest** keyed by video ID & format with SHA-256 verification and LRU/age pruning (`CacheStore`, `Manifest`).
- **Provenance Sidecars** (`<output>.redline.json`) and **Lifecycle Hooks** (`on_start`, `on_item_done`, `on_item_failed`, `on_complete`).
- **Public Python API** (`download_audio`, `download_video`, `run_job`, `run_job_file`, `inspect`).
- **Termux Support**: Python floor lowered to `>=3.10`, lightweight base package (`web`, `stems`, `analyze`, `match` moved to optional extras), Termux installer (`scripts/install-termux.sh`), and multi-OS GitHub Actions CI.

## [1.0.0] - 2026-12-08

### Added
- Modular `src/yt_downloader` architecture (`config`, `toolchain`, `diagnostics`, `runner`, `cli`).
- FastAPI + SSE local backend and multi-view Neobrutalism React + Vite Web UI (`yt-web`).
- Deno EJS alignment, Windows Chromium DPAPI guard (`#10927`), and HTTP 429 / subtitle rate-limit recovery.
- Cross-OS toolchain installers (`scripts/install-tools.ps1`, `scripts/install-tools.sh`, `scripts/bootstrap.py`).
