<div align="center">

<img src="assets/icon.svg" alt="Kodi Media Organizer Icon" width="128" height="128" />

# Kodi Media Organizer

**Zero-space APFS & NTFS hardlink organizer for Transmission, qBittorrent & Deluge → Kodi, built for external M.2 NVMe SSDs and private trackers (FileList.io).**

Keep seeding forever with **0 bytes duplicated, zero manual intervention**, and automatic catch-up whenever you plug in your external SSD.

<p>
  <a href="https://github.com/t0ry003/kodi-media-organizer-app/tags"><img src="https://img.shields.io/badge/macOS-APFS%20Hardlinks-0284c7?style=flat-square&labelColor=0f172a&logo=apple&logoColor=38bdf8" alt="macOS APFS" /></a>
  <a href="windows/README.md"><img src="https://img.shields.io/badge/Windows-NTFS%20Hardlinks-0284c7?style=flat-square&labelColor=0f172a&logo=data:image/svg%2Bxml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCIgZmlsbD0iIzM4YmRmOCI%2BPHBhdGggZD0iTTAgMy40NDlMOS43NSAyLjF2OS40NTFIMG0xMC45NDktOS42MDJMMjQgMHYxMS40SDEwLjk0OU0wIDEyLjZoOS43NXY5LjQ1MUwwIDIwLjY5OU0xMC45NDkgMTIuNkgyNFYyNGwtMTIuOS0xLjgwMSIvPjwvc3ZnPg%3D%3D" alt="Windows NTFS" /></a>
  <img src="https://img.shields.io/badge/Python-3.15%2B-059669?style=flat-square&labelColor=0f172a&logo=python&logoColor=34d399" alt="Python 3.15+" />
  <img src="https://img.shields.io/badge/Managed%20by-uv-7c3aed?style=flat-square&labelColor=0f172a&logo=uv&logoColor=c084fc" alt="uv" />
  <img src="https://img.shields.io/badge/UI-Textual%20TUI-1e293b?style=flat-square&labelColor=0f172a&logo=gnubash&logoColor=38bdf8" alt="Textual TUI" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-059669?style=flat-square&labelColor=0f172a&logo=opensourceinitiative&logoColor=34d399" alt="MIT License" /></a>
</p>

<p>
  <a href="#-preview">Preview</a> •
  <a href="#-why-kodi-media-organizer">Features</a> •
  <a href="GUIDE.md"><b>Beginner's Guide</b></a> •
  <a href="#-quick-start-macos--windows">Quick Start</a> •
  <a href="#-torrent-client-hooks--macos-auto-sync">Client Hooks</a> •
  <a href="#-cli-reference">CLI</a> •
  <a href="windows/README.md">Windows</a>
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
| 🔗 | **Zero-Space Hardlinks** | Uses APFS / NTFS `os.link` so source and library share the exact same inode (`Downloads/` is never modified — 100% private-tracker Hit & Run safe). Falls back to `os.symlink` automatically on `EXDEV` / exFAT. |
| 🧹 | **Hands-Off Auto-Cleanup** | On **every** finished download, removes stale links whose torrent data was deleted, deletes broken symlinks, and sweeps empty folders (`.DS_Store`, `._*`, `Thumbs.db`). Includes a **mass-wipe circuit-breaker** so a momentary USB-C enclosure disconnect can never wipe your library. |
| 🎬 | **FileList.io & Scene Parsing** | Strips `PlayWEB`/`PlayBD`/`PlayHD`/`RoSubbed`/`UHD`/`REMUX`/`DV`/`HDR10+`, preserves year-named shows (`1923`, `1883`), picks the largest `.m2ts` main feature inside Blu-ray `BDMV/STREAM/` rips, picks the largest video/subtitle on collision, handles mini-series (`Part 1`, `Ep03`), Romanian categories (`Filme`, `Seriale`), and 30+ subtitle languages (`.ro`, `.en.forced`, `.sdh`). |
| 🖥️ | **Modern Dark Slate TUI** | Launch `kodi-tui` for live KPI cards (APFS/NTFS mount + live SSD free space, library counts, total GB saved), streaming logs, a searchable Library table, Hook Log, and a 1-click Setup Guide with Transmission hook + macOS LaunchAgent installer. |
| 🛡️ | **Hardened for External M.2 NVMe SSDs** | `fsync` + `.bak` crash-safe mapping recovery, automatic pending catch-up queue when the SSD is unplugged, `StartOnMount` + `WatchPaths` macOS LaunchAgent, `.!qB`/`.part` settle wait, `fcntl.flock` serialization, and disk-backed TVMaze cache with HTTP 429 retry. |
| 📡 | **Kodi JSON-RPC & Notifications** | Optionally trigger Kodi `VideoLibrary.Scan` / `VideoLibrary.Clean` automatically and show native macOS notifications. |

---

## 🚀 Quick Start (macOS & Windows)

> [!IMPORTANT]
> Keep `Downloads/` and `Kodi/` on the **same APFS (macOS) or NTFS (Windows) drive** so hardlinks work with zero duplicated space. *(exFAT does not support hardlinks and falls back to symlinks.)*

### 1. One-Line Install (puts `kodi-tui` & `kodi-organize` on your `PATH`)

**macOS (Terminal / zsh):**
```bash
curl -LsSf https://raw.githubusercontent.com/t0ry003/kodi-media-organizer-app/main/install.sh | sh
```

**Windows (PowerShell / Windows Terminal):**
```powershell
irm https://raw.githubusercontent.com/t0ry003/kodi-media-organizer-app/main/install.ps1 | iex
```

*(Already have `uv`? Run `uv tool install --python 3.15 git+https://github.com/t0ry003/kodi-media-organizer-app.git` on either OS.)*

<details>
<summary>Or install from a local git clone (for development)</summary>

```bash
git clone https://github.com/t0ry003/kodi-media-organizer-app.git ~/Repositories/kodi-media-organizer-app
cd ~/Repositories/kodi-media-organizer-app
./install.sh     # macOS
# .\install.ps1  # Windows PowerShell
```

</details>

### 2. Launch `kodi-tui` — Built-in Interactive Setup Guide

```bash
kodi-tui
```

Works identically on **macOS and Windows**! On first launch, `kodi-tui` opens its built-in **Interactive Setup Studio** (`8`) + **Guided Setup Wizard** (`4`):
- **Smart Storage Advisor (≤ 500 GB aware):** Scans your local drive & external SSDs — automatically recommends an external APFS/NTFS SSD when your internal drive is ≤ 500 GB, while letting you pick **External SSD** or **Local Disk (`~/Media`)** in 1 click.
- **Interactive Client Selector Menu:** Switch between **Transmission**, **qBittorrent**, **Deluge**, and **Any Client (Auto-Sync)** to get exact step-by-step instructions and 1-click hook copy.
- **Storage & Space-Saver Tab:** Live usage bar, remaining 1080p/4K capacity estimator, 0-copy savings meter, duplicate-release detector, and 1-click **`▶ Self-Test`**.

> 📖 **First time setting this up?** Read the full step-by-step **[Complete Beginner's Guide (`GUIDE.md`)](GUIDE.md)**!

---

## ⚙️ Torrent Client Hooks & macOS Auto-Sync

### Option A — Transmission (Native macOS Client — Recommended on macOS)

`kodi-organize` natively reads Transmission's `TR_TORRENT_DIR`, `TR_TORRENT_NAME`, and `TR_TORRENT_LABELS` environment variables and auto-generates an executable hook script during setup:

1. Set **Default download location** to `/Volumes/MediaDrive/Downloads`
2. Open **Transmission → Settings → Transfers → Management**
3. Enable **Call script when torrent completes** and pick:
   ```text
   ~/.config/kodi-media-organizer/transmission-done.sh
   ```
   *(Run `kodi-organize --write-hooks` or press **`7`** inside `kodi-tui` to generate/copy it anytime.)*

### Option B — macOS Auto-Sync LaunchAgent (Works with ANY Client + Plug-In Catch-Up)

Click **`⚡ Auto-Sync`** in the `kodi-tui` **Setup Guide** tab (or run `kodi-organize --install-launchagent`). This installs a lightweight native macOS `launchd` agent (`StartOnMount` + `WatchPaths`) that automatically runs `kodi-organize --sync-all` whenever:
- You **plug in your external M.2 NVMe SSD** (instantly drains any pending downloads & cleans orphans)
- **Any torrent client** (Transmission, Deluge, Folx, qBittorrent, Aria2) finishes writing into `Downloads/`

### Option C — qBittorrent (Windows & macOS) / Deluge

Open **qBittorrent → Tools → Options → Downloads** *(Windows)* or **Settings (`⌘,`) → Downloads** *(macOS)*:

1. Set **Default Save Path** to `D:\Media\Downloads` *(Windows)* or `/Volumes/MediaDrive/Downloads` *(macOS)*
2. Enable **Run external program → Run on torrent finished**
3. Paste the command below:

**Windows:**
```text
C:\Users\YOU\.local\bin\kodi-organize.exe --content-path "%F" --name "%N" --category "%L" --save-path "%D" --root-path "%R" --kodi-root "D:\Media\Kodi"
```

**macOS:**
```text
/Users/YOU/.local/bin/kodi-organize --content-path "%F" --name "%N" --category "%L" --save-path "%D" --root-path "%R" --kodi-root "/Volumes/MediaDrive/Kodi"
```

**Deluge (Execute plugin → Torrent Complete):** pick `~/.config/kodi-media-organizer/deluge-done.sh`.

> [!TIP]
> **First-run macOS permission:** When the hook first touches your external SSD, macOS may ask if **Transmission** (or your torrent client) can access files on a removable volume — click **Allow** (**System Settings → Privacy & Security → Files and Folders → Removable Volumes**).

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
| `--force-clean` | | Override the 100%-missing external-SSD disconnect circuit-breaker during orphan cleanup |
| `--sync-all` | | Drain pending catch-up queue, scan `--downloads-dir`, organize everything & clean orphans |
| `--cleanup-only` | | Run orphan cleanup & empty-folder sweep without a torrent path |
| `--rebuild-mappings` | | Rebuild `.organizer_links_*.json` by matching inodes against `--downloads-dir` |
| `--deluge-args ID NAME DIR` | | Deluge Execute-plugin completion arguments |
| `--write-hooks` | | Generate executable `transmission-done.sh` and `deluge-done.sh` scripts |
| `--install-launchagent` / `--uninstall-launchagent` | | Install or remove the macOS `StartOnMount` + `WatchPaths` auto-sync LaunchAgent |
| `--doctor` | | Verify mount, SSD free space, hardlink probe, same-volume check & print client hooks |
| `--storage-report` | | Audit drive usage, 0-copy savings, remaining 1080p/4K fit, top titles & duplicate releases |
| `--self-test` | | Run a safe, zero-footprint live hardlink, parsing & orphan-cleanup test on your drive |
| `--kodi-rpc-url URL` | | Trigger Kodi `VideoLibrary.Scan` / `VideoLibrary.Clean` over JSON-RPC |
| `--notify` | | Post a macOS notification banner on completion |
| `--settle-timeout SEC` | | Wait for `.!qB` / `.part` file renames before linking (default: `5`) |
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

Both macOS and Windows now share the same unified Dark Slate TUI (`kodi-tui`) and hook (`kodi-organize`), using the custom app icon (`assets/icon.svg` / `assets/icon.ico`). See [`windows/README.md`](windows/README.md) for Windows PowerShell setup and optional standalone `.exe` builds (`windows\build.bat`).

| Release Tag | Platform | Location |
|---|---|---|
| [`v2.0.0-mac`](https://github.com/t0ry003/kodi-media-organizer-app/releases/tag/v2.0.0-mac) | **macOS & Windows** (Unified APFS/NTFS hook + Dark Slate TUI, Python 3.15+ / `uv`) | `src/kodi_media_organizer/` |
| [`v1.0.0-win`](https://github.com/t0ry003/kodi-media-organizer-app/releases/tag/v1.0.0-win) | **Windows Legacy** (Original v1 TUI + `QbitMediaHook.exe`) | [`windows/`](windows/README.md) |

---

## 🧪 Development & Testing

```bash
uv sync
uv run pytest -v
```

The test suite (**108 tests**) simulates `/Volumes/MediaDrive/{Downloads,Kodi}` and verifies single-file movies, folder-wrapped movies with `.forced`/`.sdh` subtitles, FileList.io releases (`PlayWEB`/`PlayBD`/`RoSubbed`, `Romana.srt`, `1923`/`1883`, mini-series, Blu-ray `BDMV/STREAM` main-feature selection, largest-file collision preference, packed `.rar` warnings), multi-episode TV packs, inode equality (`st_ino`), `EXDEV` symlink fallback, `.bak` mapping recovery, 100%-missing orphan circuit-breaker, disk-backed TVMaze cache + HTTP 429 retry, Transmission/Deluge/LaunchAgent hooks, unmounted SSD pending catch-up queue, `--sync-all`, `--storage-report` duplicate audit, `--self-test`, ≤500 GB Storage Advisor recommendations, Kodi JSON-RPC, and headless TUI layout, Setup Wizard, interactive client guide & Storage tab.

---

<div align="center">

If this saves your SSD space and keeps your Kodi library spotless, consider dropping a ⭐!

MIT License · [LICENSE](LICENSE)

</div>
