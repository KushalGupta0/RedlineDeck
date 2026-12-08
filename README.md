# RedlineDeck (`YT//BRUTAL`)

> A fast, resilient YouTube & media extraction deck powered by **yt-dlp**, **Deno**, **FFmpeg**, **FastAPI**, and a multi-view **React + Vite Neobrutalism Web UI** in a YouTube Black & Red theme.

---

## Key Features

- **Multi-View Neobrutalist Web UI (`uv run yt-web`)**:
  - **Extract View**: Clean URL, Playlist, Audio, Clip Range, Batch, and Resume deck with instant quick-download or stream inspection.
  - **Inspector View**: Split-pane stream explorer showing thumbnail, human-friendly duration, view count, upload date, playlist item checklist, pre-paired **Recommended Quality** cards (`4K AV1+Opus`, `1080p MP4 Compat`, etc.) with combined file sizes, **Custom Streams**, **Audio Only**, and **Subtitles** picker.
  - **Queue View**: Live SSE progress bars, speed/ETA telemetry, collapsible terminal logs, and **one-click error recovery** buttons.
  - **Auth & System View**: Toolchain diagnostics, `cookies.txt` drag/upload, Windows Chrome DPAPI warning, and HTTP 429 rate-limit controls.
- **Interactive CLI (`uv run yt-cli`)**: Menu-driven terminal interface sharing the exact same Python core (`config`, `toolchain`, `diagnostics`, `runner`).
- **Built-in Protection Against Common `yt-dlp` Failures**:
  - **Deno JS Runtime Alignment**: Auto-detects `deno` (including `~/.deno/bin`) and passes `--js-runtimes deno:<path>` for YouTube EJS challenge solving.
  - **Windows Chrome DPAPI Guard (`yt-dlp` #10927)**: Detects Windows Chromium App-Bound Encryption risks and steers safely to `cookies.txt` or Firefox cookies.
  - **HTTP 429 & Auto-Caption Protection**: Applies `--sleep-requests`, `--sleep-subtitles 5`, exponential retry backoff, and avoids hitting YouTube's aggressive auto-caption `timedtext` endpoint unless requested—plus one-click `RETRY WITHOUT SUBTITLES` recovery.

---

## Project Architecture

```text
RedlineDeck/
├── pyproject.toml                   # uv project metadata, dependencies & scripts
├── uv.lock                          # Locked Python dependency graph
├── youtube_downloader_cli.py        # Backward-compatible CLI/Web launcher shim
├── scripts/
│   ├── install-tools.ps1            # Windows toolchain installer (winget / astral / deno)
│   ├── install-tools.sh             # macOS (Homebrew) & Linux (apt/dnf/pacman/zypper/apk)
│   └── bootstrap.py                 # Cross-OS dependency checker & installer launcher
├── frontend/                        # React + Vite Neobrutalism UI source
│   ├── package.json
│   ├── vite.config.js               # Outputs production bundle to src/yt_downloader/web/dist
│   └── src/
│       ├── App.jsx
│       ├── api.js
│       ├── styles/brutal.css
│       └── components/
│           ├── TickerBar.jsx
│           ├── TopNav.jsx
│           ├── ExtractView.jsx
│           ├── InspectorView.jsx
│           ├── QueueView.jsx
│           └── SettingsView.jsx
├── src/yt_downloader/
│   ├── config.py                    # Persistent JSON config, path & URL helpers
│   ├── toolchain.py                 # yt-dlp, Deno/JS runtime, FFmpeg/ffprobe detection
│   ├── diagnostics.py               # Failure diagnosis & recovery strategies
│   ├── runner.py                    # Arg builder, human-friendly inspector, progress parser
│   ├── cli.py                       # Interactive CLI menu
│   └── web/
│       ├── job_manager.py           # Background thread pool & SSE event stream
│       ├── app.py                   # FastAPI REST/SSE API + built UI serving
│       └── dist/                    # Pre-built React + Vite production bundle
└── tests/
    ├── test_core.py
    └── test_web.py
```

---

## Installation & Setup

### 1. Install OS Tools (`uv`, `yt-dlp`, `deno`, `ffmpeg`, `ffprobe`)

#### Windows (PowerShell)
```powershell
.\scripts\install-tools.ps1
# Add -WithNode if you also plan to edit/rebuild the React frontend:
.\scripts\install-tools.ps1 -WithNode
```

#### macOS & Linux (Bash)
```bash
chmod +x scripts/install-tools.sh
./scripts/install-tools.sh
# Add --with-node if you also plan to edit/rebuild the React frontend:
./scripts/install-tools.sh --with-node
```

#### Cross-Platform Check / Bootstrap
```bash
python scripts/bootstrap.py           # Verify installed tools
python scripts/bootstrap.py --install # Auto-run the right OS installer
```

---

## Usage

### Launch the Local Web UI (Recommended)
```bash
uv run yt-web
```
Opens **`http://127.0.0.1:8765`** serving both the FastAPI worker API and the built React UI.

### Launch the Interactive CLI
```bash
uv run yt-cli
```

### Verify Installed Toolchain
```bash
uv run yt-cli --check
```

### Frontend Development (Hot Reload)
If you want to customize the React UI with live Vite HMR:
```bash
# Terminal 1 (Backend API on :8765)
uv run yt-web

# Terminal 2 (Vite dev server on :5173 proxying /api -> :8765)
cd frontend
npm install
npm run dev

# Rebuild production bundle when finished
npm run build
```

---

## Running Tests

```bash
uv run pytest -v
```

---

## Troubleshooting

| Symptom | Cause | Built-in Fix |
| :--- | :--- | :--- |
| `No supported JavaScript runtime` | Missing Deno on `PATH` | Auto-detects `~/.deno/bin/deno` and passes `--js-runtimes` |
| `Failed to decrypt with DPAPI` | Chrome/Edge App-Bound Encryption on Windows (`#10927`) | Upload `cookies.txt` in **Auth & System** or use `firefox` |
| `Unable to download video subtitles: HTTP 429` | YouTube `timedtext` rate-limiting auto-captions | Auto-captions are opt-in + `--sleep-subtitles 5` + one-click **Retry Without Subtitles** |
| `Sign in to confirm you're not a bot` | IP/session bot verification | Use `cookies.txt`, `firefox`, or one-click `-t sleep` + `default,-tv` retry |
