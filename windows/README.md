<div align="center">

<img src="../assets/icon.svg" alt="Kodi Media Organizer Icon" width="112" height="112" />

# Kodi Media Organizer — Windows Guide

![Windows](https://img.shields.io/badge/Windows-NTFS%20Hardlinks-0284c7?style=flat-square&labelColor=0f172a&logo=data:image/svg%2Bxml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCIgZmlsbD0iIzM4YmRmOCI%2BPHBhdGggZD0iTTAgMy40NDlMOS43NSAyLjF2OS40NTFIMG0xMC45NDktOS42MDJMMjQgMHYxMS40SDEwLjk0OU0wIDEyLjZoOS43NXY5LjQ1MUwwIDIwLjY5OU0xMC45NDkgMTIuNkgyNFYyNGwtMTIuOS0xLjgwMSIvPjwvc3ZnPg%3D%3D)
![Python](https://img.shields.io/badge/Python-3.15%2B-059669?style=flat-square&labelColor=0f172a&logo=python&logoColor=34d399)
![uv](https://img.shields.io/badge/Managed%20by-uv-7c3aed?style=flat-square&labelColor=0f172a&logo=uv&logoColor=c084fc)

Windows uses the **exact same unified Dark Slate TUI (`kodi-tui`) and auto-hook (`kodi-organize`)** as macOS, with native NTFS hardlinks, Win32 drive/filesystem detection, `BELOW_NORMAL` process priority, and clipboard copy (`clip`).

</div>

---

## One-Line PowerShell Install (Recommended)

Open **PowerShell** or **Windows Terminal** and run:

```powershell
irm https://raw.githubusercontent.com/t0ry003/kodi-media-organizer-app/main/install.ps1 | iex
```

Then launch the TUI from any terminal:

```powershell
kodi-tui
```

On first launch, `kodi-tui` opens the built-in **Setup Guide** tab (`8`) where you can:
1. Click **`⚙ Pick SSD`** (`4`) and enter your NTFS drive folder (e.g. `D:\Media`)
2. Click **`⎘ Copy qBit Cmd`** (`7`) to copy your exact Windows qBittorrent hook command to the clipboard
3. Paste it into **qBittorrent → Tools → Options → Downloads → Run external program on torrent finished**

---

## qBittorrent External Program Command (Windows)

```text
C:\Users\YOU\.local\bin\kodi-organize.exe --content-path "%F" --name "%N" --category "%L" --save-path "%D" --root-path "%R" --kodi-root "D:\Media\Kodi"
```

---

## Standalone `.exe` Build (Optional)

If you prefer standalone PyInstaller executables with the custom app icon (`assets\icon.ico`):

```powershell
windows\build.bat
```

Outputs:
- `windows\dist\KodiMediaOrganizer.exe` (the unified Dark Slate TUI)
- `windows\dist\QbitMediaHook.exe` (the qBittorrent completion hook)

You can also double-click `windows\run_tui.bat` to launch the TUI directly.

> The legacy v1.0.0 Windows scripts (`organize_movies.py`, `organize_tv.py`, `media_manager_app.py`, etc.) are kept intact in this folder for reference.
