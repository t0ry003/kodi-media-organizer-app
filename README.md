<div align="center">

<img src="assets/icon.svg" alt="Kodi Media Organizer Icon" width="128" height="128" />

# Kodi Media Organizer

**Zero-space APFS & NTFS hardlink organizer for qBittorrent → Kodi, with a modern Dark Slate TUI.**

Keep seeding forever in qBittorrent while Kodi sees a spotless, scraper-ready library — **0 bytes duplicated, zero manual intervention.**

<p>
  <a href="https://github.com/t0ry003/kodi-media-organizer-app/tags"><img src="https://img.shields.io/badge/macOS-APFS%20Hardlinks-0284c7?style=flat-square&labelColor=0f172a&logo=apple&logoColor=38bdf8" alt="macOS APFS" /></a>
  <a href="windows/README.md"><img src="https://img.shields.io/badge/Windows-TUI%20%2B%20EXE-0284c7?style=flat-square&labelColor=0f172a&logo=data:image/svg%2Bxml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCIgZmlsbD0iIzM4YmRmOCI%2BPHBhdGggZD0iTTAgMy40NDlMOS43NSAyLjF2OS40NTFIMG0xMC45NDktOS42MDJMMjQgMHYxMS40SDEwLjk0OU0wIDEyLjZoOS43NXY5LjQ1MUwwIDIwLjY5OU0xMC45NDkgMTIuNkgyNFYyNGwtMTIuOS0xLjgwMSIvPjwvc3ZnPg%3D%3D" alt="Windows" /></a>
  <img src="https://img.shields.io/badge/Python-3.15%2B-059669?style=flat-square&labelColor=0f172a&logo=python&logoColor=34d399" alt="Python 3.15+" />
  <img src="https://img.shields.io/badge/Managed%20by-uv-7c3aed?style=flat-square&labelColor=0f172a&logo=uv&logoColor=c084fc" alt="uv" />
  <img src="https://img.shields.io/badge/UI-Textual%20TUI-1e293b?style=flat-square&labelColor=0f172a&logo=gnubash&logoColor=38bdf8" alt="Textual TUI" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-059669?style=flat-square&labelColor=0f172a&logo=opensourceinitiative&logoColor=34d399" alt="MIT License" /></a>
</p>

<p>
  <a href="#-preview">Preview</a> •
  <a href="#-why-kodi-media-organizer">Features</a> •
  <a href="#-quick-start-macos">Quick Start</a> •
  <a href="#-qbittorrent-auto-hook">qBittorrent Hook</a> •
  <a href="#-cli-reference">CLI</a> •
  <a href="windows/README.md">Windows Edition</a>
</p>

</div>

---

## ✦ Preview

<p align="center">
  <img src="assets/tui-preview.svg" alt="Kodi Media Organizer Dark Slate TUI Preview" width="100%" />
</p>

---

## ⚡ Why Kodi Media Organizer?

Downloading torrents directly into Kodi breaks scrapers with messy release names (`2160p.WEB-DL.DDP5.1.Atmos`), while copying files wastes hundreds of gigabytes on your SSD.

**Kodi Media Organizer** bridges qBittorrent and Kodi using **POSIX hardlinks (`os.link`)** on the same external APFS NVMe SSD:

```text
/Volumes/MediaDrive/                       ← Single external APFS NVMe volume
├── Downloads/                             ← qBittorrent saves & keeps seeding untouched
│   ├── Dune.Part.Two.2024.2160p.WEB-DL/
│   │   ├── Dune.Part.Two.2024.2160p.mkv   ───┐
│   │   └── Subs/                             │  Same inodes (os.link)
│   │       ├── English.srt                ───┤  0 bytes duplicated
│   │       └── English.Forced.srt         ───┤
│   └── Severance.S02.2160p/                  │
│       └── Severance.S02E01E02.mkv        ───┼──┐
└── Kodi/                                     │  │
    ├── Movies/                               │  │
    │   └── Dune Part Two (2024)/             │  │
    │       ├── Dune Part Two (2024).mkv   ◄──┘  │
    │       ├── Dune Part Two (2024).en.srt      │
    │       └── Dune Part Two (2024).en.forced.srt
    └── TV Shows/                                │
        └── Severance/                           │
            └── Season 02/                       │
                └── Severance - S02E01E02 - Hello, Ms. Cobel & Goodbye, Mrs. Selvig.mkv
```

### Key Features

| | Feature | Details |
|---|---|---|
| 🔗 | **Zero-Space Hardlinks** | Uses APFS `os.link` so source and library share the exact same inode. Falls back to `os.symlink` automatically on `EXDEV` / exFAT. |
| 🧹 | **Hands-Off Auto-Cleanup** | On **every** finished download, removes stale links whose torrent data was deleted, deletes broken symlinks, and sweeps empty folders (including `.DS_Store` / `._*` litter). Manually added files are never touched. |
| 🎬 | **Smart Movie & TV Parsing** | Handles titles containing years (`Blade Runner 2049`, `1917`, `2001`), multi-episode packs (`S02E01E02`, `S02E04-E06`, `1x05`), multi-disc stacking (`-cd1`), TVMaze episode titles, and 20+ subtitle languages with `.forced` / `.sdh` tags. |
| 🖥️ | **Modern Dark Slate TUI** | Launch `kodi-tui` for live KPI cards (APFS mount, library counts, total GB saved), streaming color-coded logs, an interactive Library table, Hook History, and 1-click setup that copies your qBittorrent command straight to clipboard. |
| 🛡️ | **Built for External SSDs** | Verifies `/Volumes/<Drive>` is actually mounted (`os.path.ismount`), waits briefly for qBittorrent `.!qB` renames to settle, serializes parallel completions with `fcntl.flock`, ignores `.DS_Store`, `._*`, samples & extras, and never overwrites files without `--force`. |
| 📡 | **Kodi JSON-RPC & Notifications** | Optionally trigger Kodi `VideoLibrary.Scan` / `VideoLibrary.Clean` automatically and show native macOS notifications. |

---

## 🚀 Quick Start (macOS)

> [!IMPORTANT]
> Keep `Downloads/` and `Kodi/` on the **same APFS volume** so hardlinks work with zero duplicated space. *(exFAT does not support hardlinks and will fall back to symlinks.)*

### 1. Install with `uv`

```bash
# Install uv if you don't have it yet
curl -LsSf https://astral.sh/uv/install.sh | sh

git clone https://github.com/t0ry003/kodi-media-organizer-app.git ~/Repositories/kodi-media-organizer-app
cd ~/Repositories/kodi-media-organizer-app
uv python install 3.15
uv sync
```

*(Optional)* Link `kodi-tui` and `kodi-organize` onto your `PATH`:

```bash
ln -sf ~/Repositories/kodi-media-organizer-app/.venv/bin/kodi-tui ~/.local/bin/kodi-tui
ln -sf ~/Repositories/kodi-media-organizer-app/.venv/bin/kodi-organize ~/.local/bin/kodi-organize
```

### 2. Run the TUI & One-Click Setup

```bash
kodi-tui
# or: uv run kodi-tui
```

Press **`4` (Setup Workspace)** inside the TUI, enter your external SSD path (e.g. `/Volumes/MediaDrive`), and it will:
1. Create `Downloads/`, `Kodi/Movies/`, and `Kodi/TV Shows/`
2. Save `~/.config/kodi-media-organizer/config.toml`
3. Copy your ready-to-paste qBittorrent hook command directly to your clipboard!

Press **`5` (Run Doctor)** anytime to verify your drive mount, APFS filesystem, same-volume inode check, and permissions.

---

## ⚙️ qBittorrent Auto-Hook

Open **qBittorrent → Settings (`⌘,`) → Downloads**:

1. Set **Default Save Path** to `/Volumes/MediaDrive/Downloads`
2. Enable **Run external program → Run on torrent finished**
3. Paste this command *(replace `/Users/YOU` and `MediaDrive` — or press **`7`** in `kodi-tui` to copy yours automatically)*:

```text
/Users/YOU/Repositories/kodi-media-organizer-app/.venv/bin/kodi-organize --content-path "%F" --name "%N" --category "%L" --save-path "%D" --root-path "%R" --kodi-root "/Volumes/MediaDrive/Kodi"
```

<details>
<summary>Alternative command via <code>uv run</code></summary>

```text
/Users/YOU/.local/bin/uv run --project /Users/YOU/Repositories/kodi-media-organizer-app --frozen --quiet kodi-organize --content-path "%F" --name "%N" --category "%L" --save-path "%D" --root-path "%R" --kodi-root "/Volumes/MediaDrive/Kodi"
```

</details>

> [!TIP]
> **First-run macOS permission:** When the hook first touches your external SSD, macOS may ask if **qBittorrent** can access files on a removable volume — click **Allow**. If accidentally denied, enable it in **System Settings → Privacy & Security → Files and Folders → qBittorrent → Removable Volumes**.

### Point Kodi at your library

Add two video sources in Kodi:
- `/Volumes/MediaDrive/Kodi/Movies` → Content: **Movies**
- `/Volumes/MediaDrive/Kodi/TV Shows` → Content: **TV shows**

---

## 📋 CLI Reference

<details>
<summary>All CLI flags, environment variables, and maintenance commands</summary>

| Flag | qBit | Description |
|---|---|---|
| `--content-path`, `--path`, `-F` | `%F` | Completed file or folder path |
| `--name`, `-N` | `%N` | Torrent name (fallback for title/year & show name) |
| `--category`, `-L` | `%L` | Category (takes priority for Movie vs TV detection) |
| `--save-path`, `-D` | `%D` | Used with `%N` when `%F`/`%R` are empty |
| `--root-path`, `-R` | `%R` | Used when `%F` is empty |
| `--kodi-root` | | Library root (env `KODI_ORGANIZER_KODI_ROOT` or `config.toml`) |
| `--movies-dest` / `--tv-dest` | | Override `<kodi-root>/Movies` and `<kodi-root>/TV Shows` |
| `--volume` | | Volume that must be mounted (auto-detected from `/Volumes/<X>`) |
| `--media-type auto\|movie\|tv` | | Override auto-detection |
| `--dry-run`, `-n` | | Preview actions in log without creating files or folders |
| `--force` | | Atomically replace existing destination files |
| `--no-metadata` | | Skip TVMaze episode-title lookup |
| `--clean-orphans` / `--no-clean-orphans` | | Clean stale links, broken symlinks & empty folders on every run (**on by default**) |
| `--cleanup-only` | | Run orphan cleanup & empty-folder sweep without a torrent path |
| `--rebuild-mappings` | | Rebuild `.organizer_links_*.json` by matching inodes against `--downloads-dir` |
| `--doctor` | | Verify mount, APFS hardlink probe, same-volume check & print qBit command |
| `--kodi-rpc-url URL` | | Trigger Kodi `VideoLibrary.Scan` / `VideoLibrary.Clean` over JSON-RPC |
| `--notify` | | Post a macOS notification banner on completion |
| `--settle-timeout SEC` | | Wait for `.!qB` file renames before linking (default: `5`) |
| `--log-file PATH` / `--no-log-file` | | Rotating file log (default: `~/Library/Logs/kodi-media-organizer.log`, 1 MB × 5) |

Exit codes: `0` success / clean skip (unmounted drive), `1` error, `2` configuration error.

</details>

<details>
<summary>Example <code>~/.config/kodi-media-organizer/config.toml</code></summary>

See [`config.example.toml`](config.example.toml) for all options, including Kodi JSON-RPC auto-refresh, macOS notifications, and custom TVMaze show-name overrides.

```toml
kodi_root = "/Volumes/MediaDrive/Kodi"
downloads_dir = "/Volumes/MediaDrive/Downloads"
fetch_metadata = true
clean_orphans = true
notify = false

# Optional: auto-refresh Kodi over HTTP JSON-RPC
# kodi_rpc_url = "http://localhost:8080/jsonrpc"
```

</details>

<details>
<summary>Debugging silent background runs</summary>

Watch logs live in Terminal or inside `kodi-tui` (**qBit Hook Log** tab):

```bash
tail -f ~/Library/Logs/kodi-media-organizer.log
```

| Symptom | Fix |
|---|---|
| `Volume /Volumes/MediaDrive is not mounted` | Reconnect the SSD and press `1` in `kodi-tui` (or *Force recheck* in qBittorrent). |
| `falling back to symlink` | Downloads & Kodi are on different volumes, or the drive is exFAT. Use a single APFS volume. |
| `Skipped (a different file already exists…)` | Re-run with `--force` to atomically replace it. |
| Nothing written to the log | Run `kodi-organize --doctor` and verify qBittorrent's **Removable Volumes** permission. |

</details>

---

## 🪟 Windows Edition & Releases

| Release Tag | Platform | Location |
|---|---|---|
| [`v2.0.0-mac`](https://github.com/t0ry003/kodi-media-organizer-app/releases/tag/v2.0.0-mac) | **macOS** (APFS hook + Dark Slate TUI, Python 3.15+ / `uv`) | `src/kodi_media_organizer/` |
| [`v1.0.0-win`](https://github.com/t0ry003/kodi-media-organizer-app/releases/tag/v1.0.0-win) | **Windows** (Original TUI + PyInstaller `QbitMediaHook.exe`) | [`windows/`](windows/README.md) |

---

## 🧪 Development & Testing

```bash
uv sync
uv run pytest -v
```

The test suite (**79 tests**) simulates `/Volumes/MediaDrive/{Downloads,Kodi}` and verifies single-file movies, folder-wrapped movies with `.forced`/`.sdh` subtitles, multi-episode TV packs, inode equality (`st_ino`), `EXDEV` symlink fallback, `--force`, `--dry-run`, `.DS_Store`/`._*` filtering, `.!qB` settle wait, unmounted drives, automatic orphan cleanup, Kodi JSON-RPC, and headless TUI layout geometry.

---

<div align="center">

If this saves your SSD space and keeps your Kodi library spotless, consider dropping a ⭐!

MIT License · [LICENSE](LICENSE)

</div>
