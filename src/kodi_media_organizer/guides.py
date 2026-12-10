"""Beginner-proof, interactive per-client & per-storage setup guide renderer.

Powers the Setup Guide Studio in ``kodi-tui`` so someone who has never configured a
torrent hook or Kodi library before can pick their storage (External SSD vs Local Disk)
and their torrent client (Transmission, qBittorrent, Deluge, or Auto-Sync) and follow
tailored, exact click-by-click instructions.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from rich.markup import escape as rich_escape

from .platform_mac import (
    StorageTarget,
    format_bytes,
    launchagent_plist_path,
    write_deluge_hook,
    write_transmission_hook,
)


@dataclass(frozen=True)
class ClientProfile:
    id: str
    label: str
    short_label: str
    tagline: str
    install_mac: str
    install_win: str
    download_url: str


CLIENT_PROFILES: dict[str, ClientProfile] = {
    "transmission": ClientProfile(
        id="transmission",
        label="Transmission",
        short_label="Transmission",
        tagline="Native macOS app — lightweight, Apple Silicon ready, built-in hook",
        install_mac="brew install --cask transmission",
        install_win="winget install Transmission.Transmission",
        download_url="https://transmissionbt.com/download",
    ),
    "qbittorrent": ClientProfile(
        id="qbittorrent",
        label="qBittorrent",
        short_label="qBittorrent",
        tagline="Best on Windows (also macOS) — full FileList.io whitelist support",
        install_mac="brew install --cask qbittorrent",
        install_win="winget install qBittorrent.qBittorrent",
        download_url="https://www.qbittorrent.org/download",
    ),
    "deluge": ClientProfile(
        id="deluge",
        label="Deluge",
        short_label="Deluge",
        tagline="Lightweight cross-platform client with Execute plugin hooks",
        install_mac="brew install --cask deluge",
        install_win="winget install Deluge.Deluge",
        download_url="https://deluge-torrent.org/download/",
    ),
    "autosync": ClientProfile(
        id="autosync",
        label="Any Client (Auto-Sync)",
        short_label="Auto-Sync",
        tagline="Zero client setup — macOS LaunchAgent syncs on download & SSD plug-in",
        install_mac="Click ⚡ Auto-Sync above (or: kodi-organize --install-launchagent)",
        install_win="Run kodi-organize --sync-all anytime (or Task Scheduler)",
        download_url="",
    ),
}

CLIENT_ORDER: tuple[str, ...] = ("transmission", "qbittorrent", "deluge", "autosync")


def default_client_id() -> str:
    return "qbittorrent" if os.name == "nt" else "transmission"


def normalize_client_id(raw: str | None) -> str:
    key = (raw or "").strip().lower()
    return key if key in CLIENT_PROFILES else default_client_id()


def qbit_hook_command(exe: Path, kodi_root: Path) -> str:
    exe_str = f'"{exe}"' if " " in str(exe) else str(exe)
    return (
        f'{exe_str} --content-path "%F" --name "%N" --category "%L" '
        f'--save-path "%D" --root-path "%R" --kodi-root "{kodi_root}"'
    )


def copy_payload_for_client(client_id: str, exe: Path, kodi_root: Path) -> tuple[str, str]:
    """Return ``(clipboard_text, human_label)`` tailored to the currently selected client."""
    cid = normalize_client_id(client_id)
    if cid == "transmission":
        if os.name == "nt":
            return qbit_hook_command(exe, kodi_root), "kodi-organize command"
        hook = write_transmission_hook(exe, kodi_root)
        return str(hook), "Transmission hook script path"
    if cid == "deluge":
        if os.name == "nt":
            return f'"{exe}" --deluge-args "$1" "$2" "$3" --kodi-root "{kodi_root}"', "Deluge hook command"
        hook = write_deluge_hook(exe, kodi_root)
        return str(hook), "Deluge hook script path"
    if cid == "autosync":
        return f'"{exe}" --sync-all --kodi-root "{kodi_root}"', "Auto-Sync command"
    return qbit_hook_command(exe, kodi_root), "qBittorrent hook command"


def render_setup_guide_lines(
    *,
    client_id: str,
    exe: Path,
    kodi_root: Path | None,
    downloads_dir: Path | None,
    movies_dest: Path | None,
    tv_dest: Path | None,
    storage_targets: list[StorageTarget],
    storage_advice: str,
    ssd_ok: bool,
    path_ok: bool,
) -> list[str]:
    """Build Rich-markup lines for the interactive Setup Guide tab."""
    is_win = os.name == "nt"
    cid = normalize_client_id(client_id)
    prof = CLIENT_PROFILES[cid]
    fs_name = "NTFS" if is_win else "APFS"
    default_base = (storage_targets[0].path if storage_targets else (Path(r"D:\Media") if is_win else Path.home() / "Media"))

    eff_kodi = kodi_root or (default_base / "Kodi")
    eff_dl = downloads_dir or (default_base / "Downloads")
    eff_movies = movies_dest or (eff_kodi / "Movies")
    eff_tv = tv_dest or (eff_kodi / "TV Shows")

    is_external = (
        (str(eff_kodi).startswith("/Volumes/"))
        if not is_win
        else (not str(eff_kodi).lower().startswith("c:\\"))
    )
    storage_tag = "External SSD" if is_external else "Local Disk"
    agent_ok = (sys.platform == "darwin") and launchagent_plist_path().exists()

    s_storage = "[bold #34d399]✓ READY[/]" if ssd_ok else "[bold #fbbf24]○ CLICK ⚙ SETUP WIZARD[/]"
    s_path = "[bold #34d399]✓ ON PATH[/]" if path_ok else "[bold #fbbf24]○ OPTIONAL[/]"
    s_agent = "[bold #34d399]✓ ACTIVE[/]" if agent_ok else "[bold #fbbf24]○ CLICK ⚡ AUTO-SYNC[/]"

    lines: list[str] = [
        f"[bold #f8fafc]Selected Client:[/] [bold #38bdf8]{rich_escape(prof.label)}[/]  "
        f"[#64748b]— {rich_escape(prof.tagline)}[/]",
        f"[bold #f8fafc]Storage Advisor:[/] [#cbd5e1]{rich_escape(storage_advice)}[/]",
        "",
        f"[bold #38bdf8]Step 1 — Choose Storage ({storage_tag})[/]  {s_storage}",
        "  [#cbd5e1]Click [bold #f8fafc]⚙ Setup Wizard[/] above (or press [bold #38bdf8]4[/]) to pick either an [bold #34d399]External SSD[/] or [bold #38bdf8]Local Disk[/].[/]",
        f"  [#64748b]Rule of thumb:[/] [#94a3b8]If your internal drive is ≤ 500 GB, store BOTH seeding Downloads & Kodi on your external {fs_name} SSD (0 B duplicated). Larger 1 TB+ Macs/PCs can use Local Disk (~/Media) too![/]",
        f"  [#64748b]Downloads:[/] [#38bdf8]{rich_escape(str(eff_dl))}[/]   [#64748b]Kodi:[/] [#e2e8f0]{rich_escape(str(eff_kodi))}[/]",
        "",
    ]

    # Step 2: Client-specific beginner walkthrough
    install_cmd = prof.install_win if is_win else prof.install_mac
    if cid == "transmission":
        tr_hook = str(write_transmission_hook(exe, eff_kodi)) if not is_win else qbit_hook_command(exe, eff_kodi)
        lines.extend([
            "[bold #38bdf8]Step 2 — Install & Set Up Transmission (Beginner Guide)[/]",
            f"  [#cbd5e1]1. Install Transmission:[/] [#34d399]{rich_escape(install_cmd)}[/] [#64748b](or {prof.download_url})[/]",
            "  [#cbd5e1]2. Open [bold #f8fafc]Transmission → Settings (⌘,) → Transfers → Adding[/]:[/]",
            f"     • Set [bold #f8fafc]Default location[/] to: [#38bdf8]{rich_escape(str(eff_dl))}[/]",
            "     • Tick [bold #f8fafc]Append \".part\" to incomplete files[/] [#64748b](prevents linking half-finished files)[/]",
            "  [#cbd5e1]3. Open [bold #f8fafc]Transfers → Management[/] and tick [bold #f8fafc]Call script when torrent completes[/]:[/]",
            "     [#cbd5e1]• Click [bold #f8fafc]⎘ Copy Hook[/] above, press [bold #f8fafc]⌘⇧G[/] in the file picker, and paste:[/]",
            f"     [bold #34d399]{rich_escape(tr_hook)}[/]",
            "  [#64748b]FileList.io tip: Check FileList FAQ for the latest whitelisted Transmission version, keep seeding in Downloads/ (never auto-move across drives), and click Allow if macOS asks for Removable Volumes access.[/]",
        ])
    elif cid == "qbittorrent":
        q_menu = "Tools → Options → Downloads" if is_win else "Settings (⌘,) → Downloads"
        cmd = qbit_hook_command(exe, eff_kodi)
        lines.extend([
            "[bold #38bdf8]Step 2 — Install & Set Up qBittorrent (Beginner Guide)[/]",
            f"  [#cbd5e1]1. Install qBittorrent:[/] [#34d399]{rich_escape(install_cmd)}[/] [#64748b](or {prof.download_url})[/]",
            f"  [#cbd5e1]2. Open [bold #f8fafc]qBittorrent → {q_menu}[/]:[/]",
            f"     • Set [bold #f8fafc]Default Save Path[/] to: [#38bdf8]{rich_escape(str(eff_dl))}[/]",
            "     • Tick [bold #f8fafc]Append .!qB extension to incomplete files[/]",
            "     • Keep [bold #f8fafc]Keep incomplete torrents in[/] OFF (or on the SAME drive) so hardlinks stay 0 B",
            "  [#cbd5e1]3. Scroll to [bold #f8fafc]Run external program[/] → tick [bold #f8fafc]Run on torrent finished[/]:[/]",
            "     [#cbd5e1]• Click [bold #f8fafc]⎘ Copy Hook[/] above (or press [bold #38bdf8]7[/]) and paste this exact command:[/]",
            f"     [bold #34d399]{rich_escape(cmd)}[/]",
            "  [#64748b]FileList.io tip: Disable DHT/PeX only if desired (private flag handles it automatically) and leave seeding intact — deleting a torrent + data later auto-cleans Kodi.[/]",
        ])
    elif cid == "deluge":
        dl_hook = str(write_deluge_hook(exe, eff_kodi)) if not is_win else f'"{exe}" --deluge-args "$1" "$2" "$3" --kodi-root "{eff_kodi}"'
        lines.extend([
            "[bold #38bdf8]Step 2 — Install & Set Up Deluge (Beginner Guide)[/]",
            f"  [#cbd5e1]1. Install Deluge:[/] [#34d399]{rich_escape(install_cmd)}[/] [#64748b](or {prof.download_url})[/]",
            "  [#cbd5e1]2. Open [bold #f8fafc]Deluge → Preferences → Downloads[/]:[/]",
            f"     • Set [bold #f8fafc]Download to[/] to: [#38bdf8]{rich_escape(str(eff_dl))}[/]",
            "  [#cbd5e1]3. Open [bold #f8fafc]Preferences → Plugins[/] → enable [bold #f8fafc]☑ Execute[/]:[/]",
            "     • Open the new [bold #f8fafc]Execute[/] tab → [bold #f8fafc]Add[/] → Event: [bold #f8fafc]Torrent Complete[/]",
            "     [#cbd5e1]• Click [bold #f8fafc]⎘ Copy Hook[/] above and paste this auto-generated script path:[/]",
            f"     [bold #34d399]{rich_escape(dl_hook)}[/]",
        ])
    else:  # autosync
        lines.extend([
            f"[bold #38bdf8]Step 2 — Zero-Config Auto-Sync (Works With ANY Client)[/]  {s_agent}",
            "  [#cbd5e1]1. Point ANY torrent client (Transmission, Folx, BiglyBT, Aria2, qBittorrent) to save into:[/]",
            f"     [#38bdf8]{rich_escape(str(eff_dl))}[/]",
            f"  [#cbd5e1]2. Activate Auto-Sync:[/] [bold #34d399]{rich_escape(install_cmd)}[/]",
            "  [#cbd5e1]3. What happens automatically:[/]",
            "     • [bold #34d399]WatchPaths[/] detects new completed downloads in Downloads/ and hardlinks them in milliseconds",
            "     • [bold #34d399]StartOnMount[/] fires the instant you plug in your external M.2 SSD (catches up missed downloads!)",
            "     • Zero idle RAM — macOS runs it on demand at low I/O priority so 4K playback never stutters",
        ])

    lines.extend([
        "",
        "[bold #38bdf8]Step 3 — Add Clean Library Folders in Kodi[/]",
        "  [#cbd5e1]1. Open [bold #f8fafc]Kodi → Videos → Files → Add videos… → Browse[/][/]",
        f"  [#cbd5e1]2. Add Movies:   [/][#e2e8f0]{rich_escape(str(eff_movies))}[/]  [#64748b]→ Set content: Movies[/]",
        f"  [#cbd5e1]3. Add TV Shows: [/][#e2e8f0]{rich_escape(str(eff_tv))}[/]  [#64748b]→ Set content: TV shows[/]",
        "  [#64748b]Pro tip: Enable Kodi → Settings → Services → Control → HTTP (port 8080) and set kodi_rpc_url in config.toml for instant auto-refresh.[/]",
        "",
        f"[bold #38bdf8]Step 4 — Verify Everything Works[/]  {s_path}",
        "  [#cbd5e1]• Click [bold #f8fafc]▶ Self-Test[/] above to test real 0-byte hardlinks, FileList naming, RO subtitles & auto-cleanup in <50 ms.[/]",
        "  [#cbd5e1]• Click [bold #f8fafc]⇣ Add to PATH[/] so you can launch [bold #f8fafc]kodi-tui[/] from any terminal window.[/]",
        "  [#cbd5e1]• Check the [bold #f8fafc]Storage[/] tab anytime to see space saved, remaining 4K/1080p capacity & duplicate-release alerts.[/]",
    ])

    if storage_targets:
        lines.append("")
        lines.append("[bold #64748b]Detected Drives on This Machine:[/]")
        for t in storage_targets:
            badge = "[bold #34d399]★ REC[/]" if t.recommended else "[#64748b]  OPT[/]"
            hl = "[#34d399]0B hardlinks[/]" if t.hardlink_ready else "[#fbbf24]symlink fallback[/]"
            lines.append(
                f"  {badge} [#e2e8f0]{rich_escape(t.label)}[/] "
                f"[#64748b]({t.fstype.upper()}, {format_bytes(t.free_bytes)} free / {format_bytes(t.total_bytes)})[/] "
                f"· {hl}"
            )
    return lines
