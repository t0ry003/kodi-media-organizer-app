# Complete Beginner's Guide — Kodi Media Organizer

Welcome! This guide assumes you have **never** configured a torrent hook, hardlinks, or a Kodi media library before. Follow the 5 steps below from top to bottom — everything is designed to be **zero-maintenance, zero-duplicated space, and private-tracker safe (FileList.io)**.

---

## Step 1 — Decide Where to Store Your Media (Local Disk vs External SSD)

The single most important rule for **0-byte hardlinks** is:

> **Your `Downloads/` folder and your `Kodi/` folder MUST live on the same APFS (macOS) or NTFS (Windows) drive.**

### Which option should you pick?

| Your Computer's Internal Storage | Recommended Choice | Why? |
|---|---|---|
| **≤ 500 GB internal SSD** *(e.g. 256 GB or 512 GB MacBook Air/Pro)* | **External APFS / NTFS SSD** *(e.g. M.2 NVMe in a USB-C case)* | Store **both seeding downloads AND Kodi links** on the external SSD. Your Mac stays fast with plenty of free space, and hardlinks duplicate **0 bytes**. |
| **1 TB+ internal SSD** *(or no external SSD right now)* | **Local Disk (`~/Media`)** *or* **External SSD** | Works immediately with zero external cables, full APFS/NTFS hardlinks, and instant speed. You can move to an external SSD anytime later. |

> [!TIP]
> **Formatting a new external M.2 NVMe SSD on macOS:**
> 1. Open **Disk Utility** → click **View → Show All Devices**
> 2. Select your external SSD → click **Erase**
> 3. Format: **APFS** · Scheme: **GUID Partition Map** · Name: `MediaDrive` (avoid exFAT — exFAT does not support hardlinks!)
>
> **On Windows:** Format the drive as **NTFS** in Disk Management / Explorer.

---

## Step 2 — Install Kodi Media Organizer (1 Command)

### macOS (Terminal)
```bash
curl -LsSf https://raw.githubusercontent.com/t0ry003/kodi-media-organizer-app/main/install.sh | sh
```

### Windows (PowerShell)
```powershell
irm https://raw.githubusercontent.com/t0ry003/kodi-media-organizer-app/main/install.ps1 | iex
```

Now launch the interactive app from any terminal:
```bash
kodi-tui
```

---

## Step 3 — Run the Built-In Guided Setup Wizard

When `kodi-tui` opens for the first time, it opens straight into the **Setup Guide** tab:

1. Click **`⚙ Setup Wizard`** (or press **`4`**).
2. Read the **⚡ Storage Advisor** at the top — it automatically detects whether your internal SSD is ≤ 500 GB and highlights the best drive with **`★ REC`**.
3. Click your chosen drive (**External SSD** or **Local Disk `~/Media`**).
4. Pick your **Torrent Client** (`Transmission`, `qBittorrent`, `Deluge`, or `Auto-Sync`).
5. Click **`✓ Create Workspace & Hook`**.

This automatically creates:
```text
<YourDrive>/
├── Downloads/       ← Your torrent client downloads & seeds here (NEVER modified)
└── Kodi/
    ├── Movies/      ← Clean Kodi movie folders (0 bytes duplicated)
    └── TV Shows/    ← Clean Kodi TV folders with Season XX & episode titles
```

---

## Step 4 — Set Up Your Chosen Torrent Client

Inside `kodi-tui`, click your client in the **Setup Guide** tab (`Transmission` | `qBittorrent` | `Deluge` | `Auto-Sync`) for personalized paths and 1-click copy buttons. Here is the full reference for every client:

### Option A — Transmission *(Recommended on macOS)*

1. **Install:**
   ```bash
   brew install --cask transmission
   ```
   *(Or download from [transmissionbt.com](https://transmissionbt.com/download). Check the FileList.io FAQ for the currently whitelisted Transmission version!)*
2. Open **Transmission → Settings (`⌘,`) → Transfers → Adding**:
   - **Default location:** `<YourDrive>/Downloads`
   - ☑ **Append `.part` to incomplete files** *(prevents linking unfinished files)*
3. Open **Transfers → Management**:
   - ☑ **Call script when torrent completes**
   - Click **`⎘ Copy Hook`** in `kodi-tui`, then in Transmission's file picker press **`⌘⇧G`**, paste:
     ```text
     ~/.config/kodi-media-organizer/transmission-done.sh
     ```
     and click **Open**.
4. **macOS Permission:** If macOS pops up *"Transmission would like to access files on a removable volume"*, click **Allow**.

---

### Option B — Zero-Config macOS Auto-Sync *(Works with ANY Client + Plug-In Catch-Up)*

Don't want to configure a torrent hook — or want your library to sync automatically the instant you plug in your external M.2 SSD?

1. Point **any** client (Transmission, Folx, BiglyBT, Aria2, qBittorrent, Deluge) to save into `<YourDrive>/Downloads`.
2. In `kodi-tui` → **Setup Guide (`8`)** → click **`⚡ Auto-Sync`** *(or run `kodi-organize --install-launchagent`)*.
3. Done! macOS `launchd` watches `Downloads/` (`WatchPaths`) and automatically triggers `kodi-organize --sync-all` whenever you plug in your SSD (`StartOnMount`), at low background I/O priority with **0 MB idle RAM**.

---

### Option C — qBittorrent *(Recommended on Windows, also works on macOS)*

1. **Install:**
   - Windows: `winget install qBittorrent.qBittorrent`
   - macOS: `brew install --cask qbittorrent`
   - Or download from [qbittorrent.org](https://www.qbittorrent.org/download)
2. Open **Tools → Options → Downloads** *(Windows)* or **Settings (`⌘,`) → Downloads** *(macOS)*:
   - **Default Save Path:** `<YourDrive>\Downloads` *(Windows)* or `<YourDrive>/Downloads` *(macOS)*
   - ☑ **Append `.!qB` extension to incomplete files**
   - Leave **Keep incomplete torrents in** unchecked (or on the same drive)
3. Scroll to **Run external program** → ☑ **Run on torrent finished**:
   - In `kodi-tui`, select **qBittorrent** in **Setup Guide** and click **`⎘ Copy Hook`** (or press **`7`**), then paste the exact command into qBittorrent.

---

### Option D — Deluge *(Cross-Platform)*

1. **Install:** `brew install --cask deluge` *(macOS)* or `winget install Deluge.Deluge` *(Windows)*.
2. **Preferences → Downloads → Download to:** `<YourDrive>/Downloads`.
3. **Preferences → Plugins → ☑ Execute**.
4. Open the **Execute** tab → **Add** → Event: **Torrent Complete** → Command:
   ```text
   ~/.config/kodi-media-organizer/deluge-done.sh
   ```

---

## Step 5 — Connect Kodi & Verify Everything Works

### Add your libraries in Kodi
1. Open **Kodi → Videos → Files → Add videos… → Browse**.
2. Select `<YourDrive>/Kodi/Movies` → OK → **This directory contains: `Movies`** → OK → Refresh library.
3. Select `<YourDrive>/Kodi/TV Shows` → OK → **This directory contains: `TV shows`** → OK → Refresh library.
4. *(Optional Auto-Refresh)* In Kodi go to **Settings → Services → Control** → enable **Allow remote control via HTTP** (port `8080`), then add `kodi_rpc_url = "http://localhost:8080/jsonrpc"` to `~/.config/kodi-media-organizer/config.toml`.

### Run the 1-Click Live Self-Test
In `kodi-tui`, click **`▶ Self-Test`** (or run `kodi-organize --self-test`):
- Tests real 0-byte hardlinks (verifies `st_ino` inode equality)
- Tests FileList movie + Romanian subtitle (`.ro.srt`) + multi-episode TV parsing
- Tests automatic orphan cleanup
- Cleans up its temporary sandbox in ~15 ms with zero leftovers!

---

## Private Tracker (FileList.io) & Small-SSD Survival Tips

- **Hit & Run safe:** `kodi-organize` **never** renames, moves, or modifies files in `Downloads/`. Keep seeding for as long as FileList requires.
- **Automatic cleanup:** Once you finish seeding and delete a torrent **+ its data** in Transmission/qBittorrent, the next download (or clicking `Cleanup Orphans`) removes the Kodi link and empty folder automatically.
- **Watch your space on ≤ 500 GB drives:** Open the **`Storage`** tab in `kodi-tui` (or run `kodi-organize --storage-report`) anytime to see:
  - Live drive usage bar & how many more **1080p / 4K** releases fit
  - Exact GB saved by 0-copy hardlinks
  - **Duplicate release alerts** (e.g., if you have both a 1080p and 2160p copy of the same movie wasting space)
  - Largest titles sorted by size & seeding age in days
- **External SSD unplugged mid-download?** No problem — `kodi-organize` queues the torrent in `pending_queue.json` and catches up automatically when the SSD reconnects. Plus a built-in **mass-wipe circuit-breaker** ensures a loose USB-C cable can never accidentally wipe your Kodi library.
