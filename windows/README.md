# Kodi Media Organizer

![Windows](https://img.shields.io/badge/Windows-optimized-0078D4?style=flat-square&labelColor=0f172a&logo=data:image/svg%2Bxml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCIgZmlsbD0iIzM4YmRmOCI%2BPHBhdGggZD0iTTAgMy40NDlMOS43NSAyLjF2OS40NTFIMG0xMC45NDktOS42MDJMMjQgMHYxMS40SDEwLjk0OU0wIDEyLjZoOS43NXY5LjQ1MUwwIDIwLjY5OU0xMC45NDkgMTIuNkgyNFYyNGwtMTIuOS0xLjgwMSIvPjwvc3ZnPg%3D%3D)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![Build](https://img.shields.io/badge/Build-PyInstaller-222222)
![TUI](https://img.shields.io/badge/UI-Textual-2E8B57)
![Repo](https://img.shields.io/badge/Repo-GitHub-181717?logo=github&logoColor=white)

A Windows-first organizer for Kodi media libraries.

This app watches your download layout and builds a clean Kodi library structure using hard links.

<p align="center">
  <img src="app.ico" alt="Kodi Media Organizer icon" width="128" height="128" />
</p>

It uses a root-layout like this:

- `Movies/` for movie downloads
- `TVShows/` for TV downloads
- `KodiLibrary/Movies/` and `KodiLibrary/TVShows/` as Kodi-friendly destinations

It ships as a polished terminal UI with buttons and live logs, plus a qBittorrent hook for automatic runs after downloads finish.

## Features

- Windows-first and executable-friendly
- Beautiful TUI with buttons, hotkeys, and live logs
- Organize movies into `KodiLibrary/Movies`
- Organize TV shows into `KodiLibrary/TVShows`
- Clean orphaned Kodi links after source files are deleted
- Rebuild mappings when needed
- qBittorrent completion hook support
- Windows executable builds with a custom icon
- Works from any current working directory by auto-detecting the media root

## Tags

<p>
  <img src="https://img.shields.io/badge/tag-kodi%20organizer-4C8BF5" />
  <img src="https://img.shields.io/badge/tag-hard%20links-8E44AD" />
  <img src="https://img.shields.io/badge/tag-qBittorrent-2F8F2F" />
  <img src="https://img.shields.io/badge/tag-windows-0078D4" />
  <img src="https://img.shields.io/badge/tag-terminal%20ui-555555" />
</p>

## One-Step Setup

Use the built-in setup flow to create the whole workspace from scratch:

- `Movies/`
- `TVShows/`
- `KodiLibrary/Movies/`
- `KodiLibrary/TVShows/`
- `qBittorrent/Movies/`
- `qBittorrent/TVShows/`
- `qBittorrent/Incomplete/`

### In the TUI

Click `Setup Workspace` and choose the media root.

### In the CLI

```powershell
KodiMediaOrganizer.exe --setup --root D:\SHARE
```

That creates the full folder structure and saves the workspace config so the app can auto-detect it later.

If you want qBittorrent to use the new download folders, point its movie and TV category save paths at:

- `qBittorrent\Movies`
- `qBittorrent\TVShows`

## Folder Layout

The app expects this structure relative to the detected media root:

```text
<media-root>/
  Movies/
  TVShows/
  KodiLibrary/
    Movies/
    TVShows/
```

By default, the app auto-detects the media root by looking for `Movies` and `TVShows` folders near the app location or executable. You can also set `KODI_MEDIA_ROOT` explicitly if needed.

## Running the TUI

### From source

```powershell
py -3 media_manager_app.py
```

### From the built executable

```powershell
.\dist\KodiMediaOrganizer.exe
```

## CLI mode

The executable and source app both support command-line flags.

Run everything:

```powershell
KodiMediaOrganizer.exe --run-all
```

Cleanup only:

```powershell
KodiMediaOrganizer.exe --cleanup-only
```

Rebuild mappings:

```powershell
KodiMediaOrganizer.exe --rebuild-mappings
```

Dry-run cleanup:

```powershell
KodiMediaOrganizer.exe --cleanup-only --dry-run
```

## qBittorrent integration

Use the hook executable after torrent completion:

```powershell
QbitMediaHook.exe --path "%F" --name "%N" --category "%L" --always-clean
```

Recommended qBittorrent setup:

- Go to `Tools` -> `Options` -> `Downloads`
- Enable `Run external program on torrent completion`
- Paste the command above

The hook auto-detects whether the completed torrent belongs to `Movies` or `TVShows`, runs the correct organizer, and then performs cleanup.

## Build

The included `build.bat` will:

- Create a `.venv` if missing
- Install dependencies from `requirements.txt`
- Build both executables with PyInstaller
- Apply the custom app icon

Run:

```powershell
build.bat
```

Outputs:

- `dist\KodiMediaOrganizer.exe`
- `dist\QbitMediaHook.exe`

## Customization

If your media folders live somewhere else, set:

```powershell
set KODI_MEDIA_ROOT=D:\SHARE
```

Then run the app or executable again.

## Notes

- The app uses hard links, so the source and destination must be on the same drive.
- The icon used by the executables is `app.ico`.
- Mapping files are stored inside the `KodiLibrary` folders to support orphan cleanup.
