#!/usr/bin/env bash
set -euo pipefail

# Cross-Unix toolchain installer for RedlineDeck (macOS & Linux)
# Usage:
#   ./scripts/install-tools.sh [--with-node] [--upgrade]

WITH_NODE=0
UPGRADE=0

for arg in "$@"; do
  case "$arg" in
    --with-node) WITH_NODE=1 ;;
    --upgrade) UPGRADE=1 ;;
    -h|--help)
      echo "Usage: $0 [--with-node] [--upgrade]"
      exit 0
      ;;
  esac
done

log_step() { printf "\n\033[1;36m==> %s\033[0m\n" "$1"; }
log_ok()   { printf "  \033[1;32m[OK]\033[0m %s\n" "$1"; }
log_warn() { printf "  \033[1;33m[WARN]\033[0m %s\n" "$1"; }

has_cmd() { command -v "$1" >/dev/null 2>&1; }

export PATH="$HOME/.local/bin:$HOME/.deno/bin:$PATH"

OS="$(uname -s)"
ARCH="$(uname -m)"

install_uv() {
  log_step "Checking uv"
  if has_cmd uv && [ "$UPGRADE" -eq 0 ]; then
    log_ok "uv already installed: $(uv --version)"
    return
  fi
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
  log_ok "uv installed: $(uv --version)"
}

install_deno() {
  log_step "Checking Deno (JavaScript runtime for yt-dlp EJS)"
  if has_cmd deno && [ "$UPGRADE" -eq 0 ]; then
    log_ok "deno already installed: $(deno --version | head -n 1)"
    return
  fi
  if [ "$OS" = "Darwin" ] && has_cmd brew; then
    brew install deno || brew upgrade deno || true
  else
    curl -fsSL https://deno.land/install.sh | sh -s -- -y
    export PATH="$HOME/.deno/bin:$PATH"
  fi
  has_cmd deno && log_ok "deno ready: $(deno --version | head -n 1)" || log_warn "Deno not on PATH; add ~/.deno/bin to PATH."
}

install_ffmpeg_and_ytdlp_macos() {
  if ! has_cmd brew; then
    log_warn "Homebrew not found. Install Homebrew from https://brew.sh then re-run."
    exit 1
  fi
  log_step "Checking FFmpeg & ffprobe (macOS Homebrew)"
  if has_cmd ffmpeg && [ "$UPGRADE" -eq 0 ]; then
    log_ok "ffmpeg already installed: $(ffmpeg -version | head -n 1)"
  else
    brew install ffmpeg || brew upgrade ffmpeg || true
  fi

  log_step "Checking yt-dlp (macOS Homebrew)"
  if has_cmd yt-dlp && [ "$UPGRADE" -eq 0 ]; then
    log_ok "yt-dlp already installed: $(yt-dlp --version)"
  else
    brew install yt-dlp || brew upgrade yt-dlp || true
  fi

  if [ "$WITH_NODE" -eq 1 ]; then
    log_step "Checking Node.js (macOS Homebrew)"
    has_cmd node && [ "$UPGRADE" -eq 0 ] && log_ok "node: $(node --version)" || brew install node
  fi
}

install_linux_packages() {
  local sudo_cmd=""
  if [ "$(id -u)" -ne 0 ] && has_cmd sudo; then
    sudo_cmd="sudo"
  fi

  log_step "Checking FFmpeg & ffprobe (Linux)"
  if has_cmd ffmpeg && has_cmd ffprobe && [ "$UPGRADE" -eq 0 ]; then
    log_ok "ffmpeg already installed: $(ffmpeg -version | head -n 1)"
  elif has_cmd apt-get; then
    $sudo_cmd apt-get update && $sudo_cmd apt-get install -y ffmpeg curl unzip
  elif has_cmd dnf; then
    $sudo_cmd dnf install -y ffmpeg curl unzip
  elif has_cmd pacman; then
    $sudo_cmd pacman -Sy --noconfirm ffmpeg curl unzip
  elif has_cmd zypper; then
    $sudo_cmd zypper install -y ffmpeg curl unzip
  elif has_cmd apk; then
    $sudo_cmd apk add --no-cache ffmpeg curl unzip
  else
    log_warn "Unsupported package manager. Install ffmpeg manually."
  fi

  log_step "Checking yt-dlp (latest release for Linux $ARCH)"
  if has_cmd yt-dlp && [ "$UPGRADE" -eq 0 ]; then
    log_ok "yt-dlp already installed: $(yt-dlp --version)"
  else
    mkdir -p "$HOME/.local/bin"
    local bin_name="yt-dlp_linux"
    case "$ARCH" in
      aarch64|arm64) bin_name="yt-dlp_linux_aarch64" ;;
      armv7l)        bin_name="yt-dlp_linux_armv7l" ;;
    esac
    if curl -fsSL "https://github.com/yt-dlp/yt-dlp/releases/latest/download/${bin_name}" -o "$HOME/.local/bin/yt-dlp"; then
      chmod +x "$HOME/.local/bin/yt-dlp"
      log_ok "Installed yt-dlp $(yt-dlp --version) to ~/.local/bin/yt-dlp"
    elif has_cmd uv; then
      uv tool install "yt-dlp[default]" --upgrade
    fi
  fi

  if [ "$WITH_NODE" -eq 1 ]; then
    log_step "Checking Node.js (Linux)"
    if has_cmd node && [ "$UPGRADE" -eq 0 ]; then
      log_ok "node: $(node --version)"
    elif has_cmd apt-get; then
      $sudo_cmd apt-get install -y nodejs npm
    elif has_cmd dnf; then
      $sudo_cmd dnf install -y nodejs npm
    elif has_cmd pacman; then
      $sudo_cmd pacman -Sy --noconfirm nodejs npm
    fi
  fi
}

echo "============================================================"
echo "  RedlineDeck // $OS ($ARCH) Toolchain Installer"
echo "============================================================"

install_uv
install_deno

case "$OS" in
  Darwin) install_ffmpeg_and_ytdlp_macos ;;
  Linux)  install_linux_packages ;;
  *)
    log_warn "Unsupported OS '$OS' for install-tools.sh. On Windows use scripts/install-tools.ps1."
    exit 1
    ;;
esac

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

log_step "Syncing Python environment with uv"
(cd "$REPO_ROOT" && uv sync)
log_ok "Environment ready! Run: uv run yt-web  (or  uv run yt-cli --check)"
