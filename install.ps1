$ErrorActionPreference = "Stop"

$RepoUrl = "https://github.com/t0ry003/kodi-media-organizer-app.git"

Write-Host "◆ Installing Kodi Media Organizer (Windows)..." -ForegroundColor Cyan

# 1. Install uv if not already available
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    $LocalUv = Join-Path $env:USERPROFILE ".local\bin\uv.exe"
    if (Test-Path $LocalUv) {
        $env:Path = "$(Join-Path $env:USERPROFILE '.local\bin');$env:Path"
    } else {
        Write-Host "→ Installing uv..." -ForegroundColor DarkCyan
        irm https://astral.sh/uv/install.ps1 | iex
        $env:Path = "$(Join-Path $env:USERPROFILE '.local\bin');$env:Path"
    }
}

# 2. Install kodi-tui and kodi-organize globally on PATH
if ((Test-Path ".\pyproject.toml") -and ((Get-Content ".\pyproject.toml" -Raw) -match 'name = "kodi-media-organizer"')) {
    Write-Host "→ Installing from local repository..." -ForegroundColor DarkCyan
    uv tool install --force --editable --python 3.15 .
} else {
    Write-Host "→ Installing from GitHub ($RepoUrl)..." -ForegroundColor DarkCyan
    uv tool install --force --python 3.15 "git+$RepoUrl"
}

# 3. Ensure uv tool bin directory is on User PATH
uv tool update-shell 2>$null | Out-Null

Write-Host ""
Write-Host "✓ Installed! Commands available on PATH:" -ForegroundColor Green
Write-Host "    kodi-tui        — Launch the Dark Slate TUI & interactive Setup Guide"
Write-Host "    kodi-organize   — qBittorrent post-download hook CLI"
Write-Host ""
Write-Host "Next step: run 'kodi-tui' (open a new terminal window if 'kodi-tui' isn't found yet)."
