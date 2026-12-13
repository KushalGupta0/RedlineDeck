#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

# RedlineDeck v2 installer for Termux (Android)

echo "============================================================"
echo "  RedlineDeck v2 // Termux (Android) Installer"
echo "============================================================"

pkg update -y
pkg install -y python ffmpeg git curl

if [ ! -d "$HOME/storage" ] && command -v termux-setup-storage >/dev/null 2>&1; then
  echo "==> Requesting Android shared storage permission..."
  termux-setup-storage || true
fi

python -m pip install --upgrade pip
python -m pip install --upgrade "yt-dlp[default]"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

echo "==> Installing RedlineDeck base package (lightweight, no web extras)..."
(cd "$REPO_ROOT" && python -m pip install --upgrade .)

echo "==> Running readiness diagnostics..."
rld doctor --offline || true

echo ""
echo "Done! Try: rld doctor --offline   or   rld audio URL -f mp3"
