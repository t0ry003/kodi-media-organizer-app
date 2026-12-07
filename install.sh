#!/usr/bin/env bash
set -euo pipefail

REPO_URL="https://github.com/t0ry003/kodi-media-organizer-app.git"

echo "◆ Installing Kodi Media Organizer (macOS)..."

# 1. Install uv if not already available
if ! command -v uv >/dev/null 2>&1; then
  if [ -x "$HOME/.local/bin/uv" ]; then
    export PATH="$HOME/.local/bin:$PATH"
  else
    echo "→ Installing uv..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
  fi
fi

# 2. Install kodi-tui and kodi-organize globally on PATH
if [ -f "./pyproject.toml" ] && grep -q 'name = "kodi-media-organizer"' ./pyproject.toml 2>/dev/null; then
  echo "→ Installing from local repository..."
  uv tool install --force --editable --python 3.15 .
else
  echo "→ Installing from GitHub ($REPO_URL)..."
  uv tool install --force --python 3.15 "git+${REPO_URL}"
fi

# 3. Ensure ~/.local/bin is on PATH for zsh/bash
uv tool update-shell >/dev/null 2>&1 || true

echo ""
echo "✓ Installed! Commands available on PATH:"
echo "    kodi-tui        — Launch the Dark Slate TUI & interactive Setup Guide"
echo "    kodi-organize   — qBittorrent post-download hook CLI"
echo ""
echo "Next step: run 'kodi-tui' (restart your terminal first if 'kodi-tui' isn't found yet)."
