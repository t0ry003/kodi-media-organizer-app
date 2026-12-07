# Kodi Media Organizer

![macOS](https://img.shields.io/badge/macOS-APFS%20hardlinks-000000?logo=apple&logoColor=white)
![Windows](https://img.shields.io/badge/Windows-legacy%20TUI-0078D4?logo=windows&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.15%2B-3776AB?logo=python&logoColor=white)
![uv](https://img.shields.io/badge/managed%20by-uv-DE5FE9)

A qBittorrent post-download hook that builds a clean, Kodi-compatible library from finished torrents.
It uses **hardlinks**, so qBittorrent keeps seeding the original files and **no disk space is duplicated**.

| Platform | Location | Notes |
|---|---|---|
| **macOS** (this README) | `src/kodi_media_organizer/` | `uv`-managed package that processes the one torrent that just finished |
| Windows (original) | [`windows/`](windows/README.md) | Textual TUI + `QbitMediaHook.exe`, unchanged |

---

## How it works

```
/Volumes/MediaDrive/                       ← one external APFS NVMe volume
├── Downloads/                             ← qBittorrent saves + seeds here (untouched)
│   ├── Inception.2010.2160p.WEB-DL/
│   │   ├── inception-2160p.mkv
│   │   └── Subs/English.srt
│   └── The.Office.US.S02.1080p/
│       └── The.Office.US.S02E02E03.mkv
└── Kodi/                                  ← hardlinks: same inodes, zero extra space
    ├── Movies/
    │   └── Inception (2010)/
    │       ├── Inception (2010).mkv
    │       └── Inception (2010).en.srt
    └── TV Shows/
        └── The Office US/
            └── Season 02/
                └── The Office US - S02E02E03.mkv
```

When a torrent finishes, qBittorrent runs `kodi-organize` and passes the torrent's details as arguments. The hook then:

1. **Checks the drive.** If `/Volumes/MediaDrive` isn't mounted (`os.path.ismount`), it logs a warning and exits with code 0.
2. **Waits for qBittorrent to finish writing.** If `.!qB` partial files are still being renamed on the external SSD, it waits briefly (up to 5 s, 0 ms when already settled) so nothing is missed.
3. **Collects media files** (videos plus `.srt` `.sub` `.idx` `.ass` `.ssa`). It ignores `.DS_Store`, AppleDouble `._*` files, hidden folders, `sample` files and folders, extras folders (`Featurettes`, `Extras`, `Behind The Scenes`, `Trailers`, …) and `-trailer`/`-featurette` files.
4. **Decides Movie or TV** from your `--media-type` override, then the qBittorrent category (`tv`/`show`/`series` vs `movie`/`film`), then `S01E01` / `1x01` / `S01` season-pack patterns. Anything else is treated as a movie.
5. **Builds Kodi names** using the original Windows rules:
   * Movie: `Movies/Title (Year)/Title (Year).ext` (handles titles containing years like `Blade Runner 2049 (2017)` and `1917 (2019)`), subtitles `Title (Year).en.srt` / `.en.forced.srt` / `.en.sdh.srt`, multi-disc `Title (Year)-cd1.avi`
   * TV: `TV Shows/Show/Season 02/Show - S02E05 - Episode Title.ext`. Multi-episode files become `S02E02E03`, and `E04-E06` becomes `E04E05E06`. Episode titles come from TVMaze and can be turned off.
6. **Links each file** with `os.link`. If that fails with `EXDEV` (different volume), or the filesystem can't hardlink (e.g. exFAT), it falls back to an absolute `os.symlink`.
   * Existing files are **never overwritten**. A destination that already points at the same inode is reported as `already-linked`. A different file in the way is skipped with a warning unless you pass `--force`, which swaps the link in atomically.
   * If a source file was previously linked under an older Kodi name (for instance, before TVMaze titles were fetched), the superseded link is automatically migrated so duplicates never pile up.
7. **Automatically cleans up old links on every run.** Records dst→src in `.organizer_links_movies.json` / `.organizer_links_tv.json` (same format as Windows) and, after every movie or TV download, removes links whose torrent data was deleted, removes broken symlinks, and sweeps empty folders (including leftover `.DS_Store` / `._*` Finder files). Manually added files are never touched. Pass `--no-clean-orphans` to opt out.
8. **Optional Kodi auto-refresh & notifications.** Set `kodi_rpc_url` in `config.toml` to automatically trigger Kodi's `VideoLibrary.Scan` / `VideoLibrary.Clean` over JSON-RPC, and `notify = true` for macOS notification banners.

Concurrent completions are serialised with an `fcntl` lock. Everything is logged to `~/Library/Logs/kodi-media-organizer.log`, which rotates at 1 MB and keeps 5 old files.

---

## macOS setup

> [!IMPORTANT]
> Downloads and the Kodi library **must be on the same volume** for hardlinks to work. Format the drive as **APFS**. exFAT has no hardlinks, so you'd silently get symlinks instead.

### 1. Prepare the drive

Use Disk Utility to erase the drive as **APFS**, named e.g. `MediaDrive`. Then:

```bash
mkdir -p "/Volumes/MediaDrive/Downloads" "/Volumes/MediaDrive/Kodi/Movies" "/Volumes/MediaDrive/Kodi/TV Shows"
```

### 2. Install

```bash
# uv (skip if `uv --version` already works)
curl -LsSf https://astral.sh/uv/install.sh | sh

git clone https://github.com/t0ry003/kodi-media-organizer-app.git ~/kodi-media-organizer-app
cd ~/kodi-media-organizer-app
uv python install 3.15
uv sync                      # creates .venv with Python 3.15 and installs `kodi-organize`
uv run pytest                # optional: run the test suite
```

### 3. Configure (optional but recommended)

```bash
mkdir -p ~/.config/kodi-media-organizer
cp config.example.toml ~/.config/kodi-media-organizer/config.toml
# edit kodi_root = "/Volumes/MediaDrive/Kodi"
```

You can also skip the config file and pass `--kodi-root` on the command line, as in the commands below.

### 4. Verify your setup (`--doctor`) and try a dry run

```bash
# Check drive mount, APFS format, same-volume hardlinks, and print the exact qBittorrent command:
~/kodi-media-organizer-app/.venv/bin/kodi-organize --doctor \
  --kodi-root "/Volumes/MediaDrive/Kodi" \
  --downloads-dir "/Volumes/MediaDrive/Downloads"

# Test on a real folder without touching anything:
~/kodi-media-organizer-app/.venv/bin/kodi-organize \
  --content-path "/Volumes/MediaDrive/Downloads/Some.Movie.2024.1080p.WEB-DL" \
  --kodi-root "/Volumes/MediaDrive/Kodi" --dry-run -v
```

### 5. qBittorrent

Open **qBittorrent → Settings… (⌘,) → Downloads**:

* **Default Save Path:** `/Volumes/MediaDrive/Downloads`
* Optional categories, e.g. `Movies` → `/Volumes/MediaDrive/Downloads/Movies` and `TV Shows` → `/Volumes/MediaDrive/Downloads/TV Shows`. Categories make Movie/TV detection definitive.
* Tick **Run external program → Run on torrent finished**. Older versions call it "Run external program on torrent finished/completion". Paste **one** of these commands, replacing `/Users/YOU` with your home folder (`echo $HOME`):

**Recommended**: call the venv's entry point directly. It's fast, needs no network, and doesn't depend on `PATH`:

```text
/Users/YOU/kodi-media-organizer-app/.venv/bin/kodi-organize --content-path "%F" --name "%N" --category "%L" --save-path "%D" --root-path "%R" --kodi-root "/Volumes/MediaDrive/Kodi"
```

**Alternative**: go through `uv`. Use the absolute path, because GUI apps don't inherit your shell `PATH`:

```text
/Users/YOU/.local/bin/uv run --project /Users/YOU/kodi-media-organizer-app --frozen --quiet kodi-organize --content-path "%F" --name "%N" --category "%L" --save-path "%D" --root-path "%R" --kodi-root "/Volumes/MediaDrive/Kodi"
```

Orphan cleanup runs **automatically on every run**. Add `--no-clean-orphans` to disable it, `--no-metadata` to skip TVMaze lookups, or `--notify` for macOS notification banners.

> [!NOTE]
> The first time the hook touches the external drive, macOS may ask whether **qBittorrent** may access files on a removable volume. Click **Allow**. Child processes inherit qBittorrent's permission. If you clicked *Don't Allow*, enable it in **System Settings → Privacy & Security → Files and Folders → qBittorrent → Removable Volumes**.

### 6. Kodi

Add two video sources: `/Volumes/MediaDrive/Kodi/Movies` (content **Movies**) and `/Volumes/MediaDrive/Kodi/TV Shows` (content **TV shows**). If Kodi runs on another device, share `/Volumes/MediaDrive/Kodi` via SMB.

---

## Running the TUI

Launch the macOS Textual TUI anytime:

```bash
kodi-tui
# or from the repo:
uv run kodi-tui
```

Hotkeys inside the TUI:
- `[1]` **Organize + Clean** — scan `Downloads/` (flat or `Movies/` + `TV Shows/` subfolders), hardlink everything new, and remove stale links & empty folders
- `[2]` **Cleanup Only** — remove orphaned links, broken symlinks, and empty folders
- `[3]` **Rebuild Map** — rebuild `.organizer_links_*.json` by matching inodes
- `[4]` **Setup Workspace** — pick your `/Volumes/<Drive>`, create folders, save `config.toml`, and copy the qBittorrent command to your clipboard
- `[5]` **Doctor** — verify APFS mount, same-volume hardlinks, and permissions
- `[6]` **Hook Log** — view recent silent qBittorrent background runs from `~/Library/Logs/kodi-media-organizer.log`

---

## CLI reference

| Flag | qBittorrent | Description |
|---|---|---|
| `--content-path`, `--path`, `-F` | `%F` | File (single-file torrent) or folder to process |
| `--name`, `-N` | `%N` | Torrent name, used as a fallback for title/year and the show name |
| `--category`, `-L` | `%L` | Category, which takes priority for Movie/TV detection |
| `--save-path`, `-D` | `%D` | Used with `%N` when `%F`/`%R` are empty |
| `--root-path`, `-R` | `%R` | Used when `%F` is empty |
| `--kodi-root` | | Library root; also `KODI_ORGANIZER_KODI_ROOT` or `kodi_root` in config |
| `--movies-dest` / `--tv-dest` | | Override `<root>/Movies` / `<root>/TV Shows` |
| `--volume` | | Volume that must be mounted (auto-detected from `/Volumes/<X>/…` paths) |
| `--media-type auto\|movie\|tv` | | Skip auto-detection |
| `--dry-run`, `-n` | | Log only; create nothing (not even folders) |
| `--force` | | Replace existing destination files (atomic) |
| `--no-metadata` | | Don't query TVMaze for episode titles |
| `--clean-orphans` / `--no-clean-orphans` | | Clean stale links, broken symlinks & empty folders on every run (default: **on**) |
| `--cleanup-only` | | Run orphan cleanup & empty-folder sweep without a torrent path |
| `--rebuild-mappings` | | Rebuild `.organizer_links_*.json` by matching inodes against `--downloads-dir` |
| `--doctor` | | Verify mount, APFS hardlink probe, same-volume check, and print qBittorrent command |
| `--kodi-rpc-url URL` | | Trigger Kodi `VideoLibrary.Scan` / `VideoLibrary.Clean` over JSON-RPC |
| `--notify` | | Post a macOS notification banner when finished |
| `--settle-timeout SEC` | | Seconds to wait for `.!qB` file renames to finish (default: `5`) |
| `--log-file PATH` / `--no-log-file` | | Default `~/Library/Logs/kodi-media-organizer.log` |
| `--config PATH` | | Default `~/.config/kodi-media-organizer/config.toml` |
| `-v` / `-q` | | More / less console output (the file log is always DEBUG) |

Exit codes: `0` for success or a clean skip (drive unmounted, nothing to do), `1` if a link failed or an unexpected error occurred, and `2` for a configuration error.

## Debugging silent runs

```bash
tail -f ~/Library/Logs/kodi-media-organizer.log     # or open it in Console.app
```

Every run logs the arguments qBittorrent passed, the detected type, and each link, along with the reason for every skipped file.

| Symptom | Fix |
|---|---|
| `Volume /Volumes/MediaDrive is not mounted` | Reconnect the drive, then right-click the torrent → *Force recheck* (completion re-runs the hook). You can also run the command by hand. |
| `falling back to symlink` | Downloads and library are on different volumes, or the drive is exFAT. Move both onto one APFS volume. |
| `Skipped (a different file already exists…)` | A different file already has that name. Re-run with `--force` if you want to replace it. |
| `Could not find 'Title (Year)'` | The name has no year. Rename the torrent in qBittorrent (`%N`) to include `(Year)` and re-run. |
| Nothing in the log at all | Check the qBittorrent command path (`ls -l /Users/YOU/kodi-media-organizer-app/.venv/bin/kodi-organize`) and the Removable Volumes permission. |

## Development

```bash
uv sync
uv run pytest -v
```

The tests build a fake `Volumes/MediaDrive/{Downloads,Kodi}` tree in a temp directory. They cover single-file movies, folder-wrapped movies with subtitles, multi-episode TV packs, inode equality (`st_ino`), the `EXDEV` symlink fallback, `--force`, `--dry-run`, macOS junk files, unmounted volumes and orphan cleanup.

## Windows

The original Windows TUI, PyInstaller build and `QbitMediaHook.exe` are in [`windows/`](windows/README.md) and haven't been changed. Run its scripts from inside that folder (e.g. `cd windows && build.bat`).

## License

MIT, see [LICENSE](LICENSE).
