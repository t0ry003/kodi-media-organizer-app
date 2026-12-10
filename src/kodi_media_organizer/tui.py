"""Modern cross-platform (macOS & Windows) Dark Slate Textual TUI for Kodi Media Organizer.

Run with ``kodi-tui`` (or ``uv run kodi-tui``).
"""

from __future__ import annotations

import contextlib
import datetime
import io
import logging
import os
import queue
import shutil
import subprocess
import sys
import threading
import traceback
from pathlib import Path
from typing import Any

from rich.markup import escape as rich_escape
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Input,
    Label,
    LoadingIndicator,
    RichLog,
    Static,
    TabbedContent,
    TabPane,
)

from . import __version__, cli, guides, linker, storage
from .logo import select_logo
from .organizer import MOVIE, TV, OrganizerConfig, Torrent, organize, scan_downloads_folder, simulate_self_test
from .platform_mac import (
    DEFAULT_CONFIG_FILE,
    DEFAULT_LOCK_FILE,
    DEFAULT_LOG_FILE,
    StorageTarget,
    discover_storage_targets,
    disk_usage_info,
    format_bytes as _format_bytes,
    install_launchagent,
    launchagent_plist_path,
    load_pending,
    mounted_external_volumes as _mounted_external_volumes,
    platform_label,
    reveal_in_file_manager,
    run_lock,
    unmounted_volumes,
    volume_fstype,
    volume_root,
    write_deluge_hook,
    write_transmission_hook,
)

log = logging.getLogger("kodi_media_organizer")


def _detect_default_drive() -> str:
    targets, _ = discover_storage_targets()
    if targets:
        return str(targets[0].path)
    return r"D:\Media" if os.name == "nt" else str(Path.home() / "Media")


def _kodi_organize_executable() -> Path:
    exe_name = "kodi-organize.exe" if os.name == "nt" else "kodi-organize"
    local_bin = Path.home() / ".local" / "bin" / exe_name
    if local_bin.exists() and (os.name == "nt" or os.access(local_bin, os.X_OK)):
        return local_bin
    venv_bin = Path(sys.executable).parent / exe_name
    if venv_bin.exists():
        return venv_bin
    return Path(exe_name)


def _is_on_path(cmd: str) -> bool:
    exe = f"{cmd}.exe" if os.name == "nt" else cmd
    return shutil.which(cmd) is not None or (Path.home() / ".local" / "bin" / exe).exists()


def install_to_path(
    bin_dir: Path | None = None,
    shell_rc: Path | None = None,
) -> tuple[list[str], bool]:
    """Ensure ``kodi-tui`` and ``kodi-organize`` are callable from any terminal."""
    src_dir = Path(sys.executable).parent
    if os.name == "nt" and bin_dir is None:
        # On Windows, add the active Scripts dir to User PATH via PowerShell (no admin needed).
        found = [n for n in ("kodi-tui", "kodi-organize") if (src_dir / f"{n}.exe").exists()]
        if not found:
            return [], False
        path_entries = [p.strip().lower() for p in os.environ.get("PATH", "").split(os.pathsep)]
        if str(src_dir).lower() in path_entries:
            return found, False
        ps_cmd = (
            f'$p = [Environment]::GetEnvironmentVariable("Path", "User"); '
            f'if ($p -notlike "*{src_dir}*") {{ '
            f'[Environment]::SetEnvironmentVariable("Path", ($p.TrimEnd(";") + ";{src_dir}"), "User") }}'
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], check=True, timeout=10)
        return found, True

    target_dir = (bin_dir or (Path.home() / ".local" / "bin")).expanduser()
    target_dir.mkdir(parents=True, exist_ok=True)

    linked: list[str] = []
    for name in ("kodi-tui", "kodi-organize"):
        exe = f"{name}.exe" if os.name == "nt" else name
        src = src_dir / exe
        dst = target_dir / exe
        if not src.exists():
            continue
        if dst.exists() or dst.is_symlink():
            if dst.resolve() == src.resolve():
                linked.append(name)
                continue
            dst.unlink()
        dst.symlink_to(src)
        linked.append(name)

    rc_path = (shell_rc or (Path.home() / ".zshrc")).expanduser()
    updated_rc = False
    path_entries = os.environ.get("PATH", "").split(os.pathsep)
    already_in_env = str(target_dir) in path_entries
    export_line = f'export PATH="{target_dir}:$PATH"'
    rc_text = rc_path.read_text(encoding="utf-8", errors="replace") if rc_path.is_file() else ""
    if not already_in_env and str(target_dir) not in rc_text and "$HOME/.local/bin" not in rc_text:
        prefix = "\n" if rc_text and not rc_text.endswith("\n") else ""
        rc_path.write_text(rc_text + f"{prefix}# Added by kodi-media-organizer\n{export_line}\n", encoding="utf-8")
        updated_rc = True
    return linked, updated_rc


def _qbit_command(kodi_root: Path) -> str:
    exe = _kodi_organize_executable()
    exe_str = f'"{exe}"' if " " in str(exe) else str(exe)
    return (
        f'{exe_str} --content-path "%F" --name "%N" --category "%L" '
        f'--save-path "%D" --root-path "%R" --kodi-root "{kodi_root}"'
    )


def _copy_to_clipboard(text: str) -> bool:
    try:
        if sys.platform == "darwin":
            subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True, timeout=3)
            return True
        if os.name == "nt":
            subprocess.run(["clip"], input=text.encode("utf-8"), check=True, timeout=3)
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def _short_path(path: Path | None, max_len: int = 21) -> str:
    """Keep paths crisp on a single line inside the sidebar (e.g. '…/MediaDrive/Kodi')."""
    if path is None:
        return "—"
    text = str(path)
    home = str(Path.home())
    if text.startswith(home):
        text = "~" + text[len(home):]
    if len(text) <= max_len:
        return text
    parts = Path(text).parts
    if len(parts) >= 2:
        tail = "/".join(parts[-2:])
        if len(tail) + 2 <= max_len:
            return "…/" + tail
    return "…" + text[-(max_len - 1):]


def _compute_library_stats(movies_dest: Path | None, tv_dest: Path | None) -> dict[str, Any]:
    """Read tracked hardlink maps to compute movie/TV counts, orphans, and space saved."""
    movie_map = linker.load_mapping(linker.mapping_path(movies_dest, "movies")) if movies_dest else {}
    tv_map = linker.load_mapping(linker.mapping_path(tv_dest, "tv")) if tv_dest else {}

    movie_folders: set[str] = set()
    tv_shows: set[str] = set()
    saved_bytes = 0
    orphans = 0
    rows: list[tuple[str, str, str, str, str]] = []

    for kind, dest_root, mapping in (("Movie", movies_dest, movie_map), ("TV", tv_dest, tv_map)):
        if not dest_root:
            continue
        for dst_str, src_str in sorted(mapping.items()):
            dst_p = Path(dst_str)
            src_exists = os.path.exists(src_str)
            dst_exists = os.path.lexists(dst_str)
            try:
                rel = dst_p.relative_to(dest_root)
                top = rel.parts[0] if rel.parts else dst_p.name
            except ValueError:
                top = dst_p.parent.name
            if kind == "Movie":
                movie_folders.add(top)
            else:
                tv_shows.add(top)

            size_str = "—"
            try:
                lst = os.lstat(dst_str)
                dst_exists = True
            except OSError:
                lst = None
                dst_exists = False

            if dst_exists and lst is not None:
                if os.path.islink(dst_str):
                    size_str = "symlink"
                else:
                    size_str = _format_bytes(lst.st_size)
                    if src_exists and lst.st_nlink >= 2:
                        saved_bytes += lst.st_size

            kind_badge = "[#38bdf8]Movie[/]" if kind == "Movie" else "[#a78bfa]TV[/]"
            if not src_exists:
                orphans += 1
                status = "[bold #f87171]● Orphan[/]"
                status_plain = "orphan"
            elif not dst_exists:
                status = "[#fbbf24]● Missing[/]"
                status_plain = "missing"
            else:
                status = "[#34d399]● Linked[/]"
                status_plain = "linked"
            search_key = f"{kind} {top} {dst_p.name} {status_plain}".casefold()
            rows.append((kind_badge, rich_escape(dst_p.name), size_str, status, search_key))

    return {
        "movies_count": len(movie_folders),
        "movie_files": len(movie_map),
        "tv_shows_count": len(tv_shows),
        "tv_files": len(tv_map),
        "saved_bytes": saved_bytes,
        "orphans": orphans,
        "rows": rows,
    }


def initialize_workspace(
    drive_root: Path,
    config_path: Path | None = None,
    *,
    preferred_client: str | None = None,
) -> dict[str, Path]:
    """Create Downloads + Kodi/{Movies,TV Shows} on the chosen drive (external or local) and write config.toml."""
    drive_root = drive_root.expanduser().resolve()
    downloads_dir = drive_root / "Downloads"
    kodi_root = drive_root / "Kodi"
    movies_dest = kodi_root / "Movies"
    tv_dest = kodi_root / "TV Shows"

    for folder in (downloads_dir, movies_dest, tv_dest):
        folder.mkdir(parents=True, exist_ok=True)

    cfg_path = (config_path or DEFAULT_CONFIG_FILE).expanduser()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)

    existing = cli.load_config(cfg_path) if cfg_path.is_file() else {}
    fetch_metadata = bool(existing.get("fetch_metadata", True))
    clean_orphans = bool(existing.get("clean_orphans", True))
    notify = bool(existing.get("notify", False))
    kodi_rpc_url = str(existing.get("kodi_rpc_url", ""))
    client_id = guides.normalize_client_id(preferred_client or existing.get("preferred_client"))
    storage_mode = (
        "external"
        if (str(drive_root).startswith("/Volumes/") if os.name != "nt" else not str(drive_root).lower().startswith("c:\\"))
        else "local"
    )
    overrides = existing.get("show_name_overrides", {
        "That Night (2026)": "Esa noche",
        "Star Wars Maul Shadow Lord": "Star Wars: Maul - Shadow Lord",
    })

    def _toml_str(s: str) -> str:
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'

    lines = [
        "# Kodi Media Organizer configuration",
        f"kodi_root = {_toml_str(str(kodi_root))}",
        f"downloads_dir = {_toml_str(str(downloads_dir))}",
        f"movies_dest = {_toml_str(str(movies_dest))}",
        f"tv_dest = {_toml_str(str(tv_dest))}",
        f"preferred_client = {_toml_str(client_id)}",
        f"storage_mode = {_toml_str(storage_mode)}",
        f"fetch_metadata = {'true' if fetch_metadata else 'false'}",
        f"clean_orphans = {'true' if clean_orphans else 'false'}",
        f"notify = {'true' if notify else 'false'}",
    ]
    if kodi_rpc_url:
        lines.append(f"kodi_rpc_url = {_toml_str(kodi_rpc_url)}")
    lines.append("")
    lines.append("[show_name_overrides]")
    for k, v in overrides.items():
        lines.append(f"{_toml_str(str(k))} = {_toml_str(str(v))}")
    lines.append("")

    cfg_path.write_text("\n".join(lines), encoding="utf-8")
    result: dict[str, Path] = {
        "drive_root": drive_root,
        "downloads_dir": downloads_dir,
        "kodi_root": kodi_root,
        "movies_dest": movies_dest,
        "tv_dest": tv_dest,
        "config_path": cfg_path,
    }
    if os.name != "nt":
        exe = _kodi_organize_executable()
        result["transmission_hook"] = write_transmission_hook(exe, kodi_root)
        result["deluge_hook"] = write_deluge_hook(exe, kodi_root)
    return result


def _render_usage_bar(pct_used: float, width: int = 28) -> str:
    filled = max(0, min(width, int(round(pct_used / 100.0 * width))))
    color = "#f87171" if pct_used >= 95.0 else ("#fbbf24" if pct_used >= 85.0 else "#38bdf8")
    return f"[{color}]{'█' * filled}[/][#1e293b]{'░' * (width - filled)}[/]"


def _style_log_line(raw: str) -> str:
    esc = rich_escape(raw)
    if "[ERROR]" in raw or "[FAIL]" in raw or raw.startswith("ERROR:"):
        return f"[bold #f87171]{esc}[/]"
    if "[WARNING]" in raw or "[WARN]" in raw or "Skipped (" in raw:
        return f"[#fbbf24]{esc}[/]"
    if "Hardlinked:" in raw or "Migrated old link:" in raw or "[OK]" in raw:
        return f"[#34d399]{esc}[/]"
    if "Removing orphan" in raw or "Removing broken symlink" in raw:
        return f"[#c084fc]{esc}[/]"
    if "Already linked:" in raw:
        return f"[#64748b]{esc}[/]"
    return f"[#cbd5e1]{esc}[/]"


class _QueueLogHandler(logging.Handler):
    def __init__(self, target_queue: queue.Queue[str]) -> None:
        super().__init__(level=logging.INFO)
        self.target_queue = target_queue
        self.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.target_queue.put(_style_log_line(self.format(record)))
        except Exception:
            pass


class _QueueStream(io.TextIOBase):
    def __init__(self, target_queue: queue.Queue[str]) -> None:
        self.target_queue = target_queue

    def write(self, s: str) -> int:
        if s and s.strip():
            for line in s.rstrip("\n").splitlines():
                self.target_queue.put(_style_log_line(line))
        return len(s)


class SetupScreen(ModalScreen[tuple[str, str] | None]):
    """Interactive Guided Setup Wizard: pick External SSD or Local Disk + your Torrent Client."""

    CSS = """
    SetupScreen {
        align: center middle;
        background: rgba(6, 10, 20, 0.80);
    }

    #panel {
        width: 84;
        max-height: 90%;
        height: auto;
        padding: 1 3 1 3;
        border: round #38bdf8;
        border-title-color: #38bdf8;
        border-title-style: bold;
        background: #0f172a;
        overflow-y: auto;
    }

    #wiz_advice {
        color: #cbd5e1;
        background: #111827;
        border: round #1e293b;
        padding: 0 1;
        margin-bottom: 1;
    }

    .wiz-section {
        color: #38bdf8;
        text-style: bold;
        margin-top: 0;
        margin-bottom: 0;
    }

    #drive_choices {
        height: auto;
        margin-bottom: 1;
    }

    #drive_choices Button {
        width: 100%;
        height: 1;
        min-height: 1;
        border: none;
        background: #111827;
        color: #cbd5e1;
        padding: 0 1;
        content-align: left middle;
        text-align: left;
    }

    #drive_choices Button:hover {
        background: #1e293b;
        color: #f8fafc;
    }

    #drive_choices Button.-selected {
        background: #064e3b;
        color: #ecfdf5;
        text-style: bold;
    }

    #setup_root {
        width: 100%;
        height: 3;
        padding: 0 1;
        scrollbar-size: 0 0;
        background: #090e1a;
        border: round #334155;
        color: #f8fafc;
        margin-bottom: 1;
    }

    #setup_root:focus {
        border: round #38bdf8;
    }

    #wiz_clients {
        height: 1;
        margin-bottom: 1;
    }

    #wiz_clients Button {
        height: 1;
        min-height: 1;
        min-width: 8;
        width: auto;
        border: none;
        padding: 0 2;
        margin-right: 1;
        background: #1e293b;
        color: #cbd5e1;
    }

    #wiz_clients Button:hover {
        background: #334155;
        color: #f8fafc;
    }

    #wiz_clients Button.-selected {
        background: #0284c7;
        color: #f8fafc;
        text-style: bold;
    }

    #wiz_client_note {
        color: #94a3b8;
        margin-bottom: 1;
    }

    #setup_buttons {
        height: auto;
        align: right middle;
        padding-top: 0;
    }

    #setup_buttons Button {
        height: 3;
        min-width: 12;
        margin-left: 1;
        border: none;
    }

    #cancel {
        background: #1e293b;
        color: #cbd5e1;
    }

    #cancel:hover {
        background: #334155;
        color: #f8fafc;
    }

    #create {
        background: #059669;
        color: #ffffff;
        text-style: bold;
    }

    #create:hover {
        background: #10b981;
    }
    """

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, default_root: str, default_client: str | None = None) -> None:
        super().__init__()
        self.default_root = default_root
        self.selected_client = guides.normalize_client_id(default_client)
        self.targets, self.advice = discover_storage_targets()

    def compose(self) -> ComposeResult:
        panel = Vertical(id="panel")
        panel.border_title = " ⚙ Guided Setup Wizard — Storage & Torrent Client "
        with panel:
            yield Static(f"[bold #34d399]⚡ Storage Advisor:[/] {rich_escape(self.advice)}", id="wiz_advice")
            yield Static("1. Pick Storage Location (External SSD or Local Disk)", classes="wiz-section")
            with Vertical(id="drive_choices"):
                for idx, t in enumerate(self.targets[:4]):
                    badge = "★ REC" if t.recommended else ("  EXT" if t.kind == "external" else "  LOC")
                    hl = "0B links" if t.hardlink_ready else "symlink"
                    label = (
                        f"{badge}  {t.label[:20]:<20}  {t.fstype.upper():<4}  "
                        f"{_format_bytes(t.free_bytes)} / {_format_bytes(t.total_bytes)} free · {hl}"
                    )
                    cls = "-selected" if str(t.path) == self.default_root or (idx == 0 and not self.default_root) else ""
                    yield Button(label, id=f"drv_{idx}", classes=cls)
            yield Input(
                value=self.default_root,
                id="setup_root",
                placeholder="/Volumes/MediaDrive  or  ~/Media",
            )
            yield Static("2. Pick Your Torrent Client", classes="wiz-section")
            with Horizontal(id="wiz_clients"):
                for cid in guides.CLIENT_ORDER:
                    prof = guides.CLIENT_PROFILES[cid]
                    cls = "-selected" if cid == self.selected_client else ""
                    yield Button(prof.short_label, id=f"wiz_cli_{cid}", classes=cls)
            yield Static(
                rich_escape(guides.CLIENT_PROFILES[self.selected_client].tagline),
                id="wiz_client_note",
            )
            with Horizontal(id="setup_buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("✓ Create Workspace & Hook", id="create")

    def on_mount(self) -> None:
        self.query_one("#setup_root", Input).focus()

    def action_cancel(self) -> None:
        self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        val = event.value.strip()
        self.dismiss((val, self.selected_client) if val else None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid.startswith("drv_"):
            idx = int(bid.split("_", 1)[1])
            if 0 <= idx < len(self.targets):
                chosen = self.targets[idx]
                self.query_one("#setup_root", Input).value = str(chosen.path)
                for i in range(min(4, len(self.targets))):
                    btn = self.query_one(f"#drv_{i}", Button)
                    btn.set_class(i == idx, "-selected")
            return
        if bid.startswith("wiz_cli_"):
            cid = bid.removeprefix("wiz_cli_")
            if cid in guides.CLIENT_PROFILES:
                self.selected_client = cid
                for c in guides.CLIENT_ORDER:
                    self.query_one(f"#wiz_cli_{c}", Button).set_class(c == cid, "-selected")
                self.query_one("#wiz_client_note", Static).update(
                    rich_escape(guides.CLIENT_PROFILES[cid].tagline)
                )
            return
        if bid == "create":
            val = self.query_one("#setup_root", Input).value.strip()
            self.dismiss((val, self.selected_client) if val else None)
        else:
            self.dismiss(None)


class MetricCard(Vertical):
    """Compact 3-line KPI card with titled border styling."""

    def __init__(self, label: str, value: str, sub: str = "", *, card_id: str) -> None:
        super().__init__(id=card_id, classes="metric-card")
        self._label = label
        self._value = value
        self._sub = sub

    def compose(self) -> ComposeResult:
        yield Static(self._label, classes="metric-label")
        yield Static(self._value, id=f"{self.id}_val", classes="metric-value")
        yield Static(self._sub, id=f"{self.id}_sub", classes="metric-sub")

    def update_metric(self, value: str, sub: str = "") -> None:
        self.query_one(f"#{self.id}_val", Static).update(value)
        self.query_one(f"#{self.id}_sub", Static).update(sub)


class KodiMediaTUI(App):
    TITLE = "Kodi Media Organizer"
    SUB_TITLE = f"{platform_label()} v{__version__}"

    CSS = """
    * {
        scrollbar-size: 1 1;
        scrollbar-background: #090e1a;
        scrollbar-color: #334155;
        scrollbar-color-hover: #38bdf8;
        scrollbar-color-active: #38bdf8;
    }

    Screen {
        background: #090e1a;
        color: #e2e8f0;
        layout: vertical;
    }

    /* Custom sleek top bar */
    #topbar {
        height: 3;
        background: #0f172a;
        border-bottom: solid #1e293b;
        padding: 1 2 0 2;
        align-vertical: middle;
    }

    #brand {
        width: 1fr;
        color: #f8fafc;
    }

    #top_status {
        width: auto;
        margin-right: 2;
    }

    #clock {
        width: auto;
        color: #64748b;
    }

    /* Top KPI metric strip */
    #metrics {
        height: 5;
        padding: 0 2;
        margin-top: 1;
    }

    .metric-card {
        width: 1fr;
        height: 5;
        background: #111827;
        border: round #1e293b;
        padding: 0 2;
        margin-right: 1;
    }

    .metric-card:last-child {
        margin-right: 0;
    }

    .metric-label {
        color: #64748b;
        text-style: bold;
    }

    .metric-value {
        color: #f8fafc;
        text-style: bold;
    }

    .metric-sub {
        color: #94a3b8;
    }

    /* Main two-column workspace */
    #workspace {
        height: 1fr;
        padding: 1 2 1 2;
    }

    /* Left sidebar */
    #sidebar {
        width: 31;
        height: 1fr;
        margin-right: 2;
        overflow-y: auto;
    }

    .panel-box {
        background: #111827;
        border: round #1e293b;
        border-title-color: #38bdf8;
        border-title-style: bold;
        border-title-align: left;
        padding: 0 1;
        height: auto;
        margin-bottom: 1;
    }

    #info_box {
        padding: 0 1;
        margin-bottom: 1;
    }

    #brand_card {
        background: #111827;
        border: round #1e293b;
        height: 1fr;
        min-height: 11;
        padding: 0 1;
        margin-bottom: 0;
        align: center middle;
    }

    #brand_logo {
        width: 100%;
        height: auto;
        text-align: center;
        content-align: center middle;
    }

    #brand_meta {
        width: 100%;
        height: 3;
        text-align: center;
        content-align: center middle;
    }

    /* Uniform, sleek borderless sidebar action rows */
    #actions_box Button {
        width: 100%;
        height: 1;
        min-height: 1;
        min-width: 10;
        border: none;
        background: #111827;
        color: #cbd5e1;
        padding: 0 1;
        margin-bottom: 0;
        content-align: left middle;
        text-align: left;
        text-style: none;
    }

    #actions_box Button:hover {
        background: #1e293b;
        color: #f8fafc;
    }

    #actions_box Button:focus {
        background: #1e3a5f;
        color: #f8fafc;
        text-style: bold;
    }

    #actions_box Button.-primary-cta {
        background: #064e3b;
        color: #ecfdf5;
        text-style: bold;
        margin-bottom: 0;
    }

    #actions_box Button.-primary-cta:hover {
        background: #047857;
        color: #ffffff;
    }

    #actions_box Button.-primary-cta:focus {
        background: #059669;
        color: #ffffff;
    }

    #actions_box Button:disabled {
        opacity: 0.45;
    }

    .action-sep {
        height: 1;
        color: #1e293b;
        padding: 0 1;
    }

    #spinner {
        height: 1;
        width: 100%;
        color: #38bdf8;
        display: none;
    }

    #spinner.visible {
        display: block;
    }

    #config_summary {
        color: #94a3b8;
        padding: 0 1;
    }

    /* Right tabbed main pane — single clean border, no nested box clutter */
    #main_pane {
        width: 1fr;
        height: 1fr;
        background: #111827;
        border: round #1e293b;
        padding: 0 1 1 1;
    }

    TabbedContent {
        height: 1fr;
        background: #111827;
    }

    Tabs {
        background: #111827;
        border-bottom: solid #1e293b;
    }

    Tab {
        color: #64748b;
        background: #111827;
        padding: 0 2;
    }

    Tab:hover {
        color: #cbd5e1;
    }

    Tab.-active {
        color: #f8fafc;
        text-style: bold;
    }

    Underline > .underline--bar {
        color: #38bdf8;
        background: #1e293b;
    }

    TabPane {
        height: 1fr;
        padding: 1 0 0 0;
        background: #111827;
    }

    #log, #hook_log_view, #guide_view {
        height: 1fr;
        background: #090e1a;
        border: none;
        padding: 0 1;
        overflow-x: hidden;
        overflow-y: auto;
    }

    #client_bar {
        height: 1;
        margin-bottom: 1;
        background: #0f172a;
    }

    #client_bar_label {
        width: auto;
        height: 1;
        color: #64748b;
        padding: 0 1;
        content-align: left middle;
    }

    #client_bar Button {
        height: 1;
        min-height: 1;
        min-width: 8;
        width: auto;
        border: none;
        padding: 0 2;
        margin-right: 1;
        background: #1e293b;
        color: #94a3b8;
    }

    #client_bar Button:hover {
        background: #334155;
        color: #f8fafc;
    }

    #client_bar Button.-client-active {
        background: #0284c7;
        color: #ffffff;
        text-style: bold;
    }

    #guide_bar, #storage_bar {
        height: 1;
        margin-bottom: 1;
        background: #111827;
    }

    #guide_bar Button, #storage_bar Button {
        height: 1;
        min-height: 1;
        min-width: 8;
        width: auto;
        border: none;
        padding: 0 1;
        margin-right: 1;
        background: #1e293b;
        color: #e2e8f0;
    }

    #guide_bar Button:hover, #storage_bar Button:hover {
        background: #334155;
        color: #f8fafc;
    }

    #guide_bar Button.-guide-primary, #storage_bar Button.-guide-primary {
        background: #059669;
        color: #ffffff;
        text-style: bold;
    }

    #guide_bar Button.-guide-primary:hover, #storage_bar Button.-guide-primary:hover {
        background: #10b981;
    }

    #storage_summary {
        height: auto;
        background: #090e1a;
        border: round #1e293b;
        padding: 0 1;
        margin-bottom: 1;
    }

    #storage_table {
        height: 1fr;
        background: #090e1a;
        border: none;
    }

    #library_bar {
        height: 1;
        margin-bottom: 1;
        background: #0f172a;
    }

    #lib_filter {
        width: 1fr;
        height: 1;
        border: none;
        background: #0f172a;
        color: #f8fafc;
        padding: 0 1;
        scrollbar-size: 0 0;
    }

    #lib_filter:focus {
        background: #1e293b;
        border: none;
    }

    #lib_count {
        width: auto;
        height: 1;
        color: #64748b;
        padding: 0 1;
        content-align: right middle;
    }

    #library_table {
        height: 1fr;
        background: #090e1a;
        border: none;
    }

    DataTable > .datatable--header {
        background: #0f172a;
        color: #38bdf8;
        text-style: bold;
    }

    DataTable > .datatable--cursor {
        background: #1e3a5f;
        color: #f8fafc;
    }

    DataTable > .datatable--even-row {
        background: #0b1220;
    }

    DataTable > .datatable--odd-row {
        background: #090e1a;
    }

    /* Crisp bottom shortcut bar (height 1 -> no border so keys aren't clipped) */
    Footer {
        height: 1;
        border: none;
        background: #0f172a;
        color: #94a3b8;
    }

    FooterKey > .footer-key--key {
        background: #1e293b;
        color: #38bdf8;
        text-style: bold;
    }

    FooterKey > .footer-key--description {
        color: #94a3b8;
    }
    """

    BINDINGS = [
        Binding("1", "run_all", "Organize"),
        Binding("2", "cleanup", "Cleanup"),
        Binding("3", "rebuild", "Rebuild"),
        Binding("4", "setup", "Setup"),
        Binding("5", "doctor", "Doctor"),
        Binding("6", "hook_log", "Hook Log"),
        Binding("7", "copy_qbit", "Copy Hook"),
        Binding("8", "open_guide", "Guide"),
        Binding("c", "clear_log", "Clear"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, config_path: Path | None = None) -> None:
        super().__init__()
        self.config_path = config_path
        self.log_queue: queue.Queue[str] = queue.Queue()
        self.worker: threading.Thread | None = None
        self.busy = False
        self._all_library_rows: list[tuple[str, str, str, str, str]] = []
        cfg = cli.load_config(self.config_path)
        self.selected_client = guides.normalize_client_id(cfg.get("preferred_client"))

    def _resolve_paths(self) -> dict[str, Any]:
        cfg = cli.load_config(self.config_path)
        kodi_raw = os.environ.get(f"{cli.ENV_PREFIX}KODI_ROOT") or cfg.get("kodi_root")
        kodi_root = Path(kodi_raw).expanduser() if kodi_raw else None
        movies_dest = Path(cfg.get("movies_dest", kodi_root / "Movies")).expanduser() if kodi_root else None
        tv_dest = Path(cfg.get("tv_dest", kodi_root / "TV Shows")).expanduser() if kodi_root else None
        dl_raw = os.environ.get(f"{cli.ENV_PREFIX}DOWNLOADS_DIR") or cfg.get("downloads_dir")
        if dl_raw:
            downloads_dir = Path(dl_raw).expanduser()
        elif kodi_root:
            downloads_dir = kodi_root.parent / "Downloads"
        else:
            downloads_dir = None
        return {
            "config": cfg,
            "kodi_root": kodi_root,
            "movies_dest": movies_dest,
            "tv_dest": tv_dest,
            "downloads_dir": downloads_dir,
            "volume": cfg.get("volume"),
        }

    def compose(self) -> ComposeResult:
        plat = platform_label()
        with Horizontal(id="topbar"):
            yield Static(
                f"[bold #38bdf8]◆[/] [bold #f8fafc]Kodi Media Organizer[/]  "
                f"[#475569]│[/]  [#94a3b8]{plat}[/]  [#475569]v{__version__}[/]",
                id="brand",
            )
            yield Label("[bold #34d399]● READY[/]", id="top_status")
            yield Static(datetime.datetime.now().strftime("%H:%M:%S"), id="clock")

        with Horizontal(id="metrics"):
            yield MetricCard("STORAGE VOLUME", "Checking…", "", card_id="card_drive")
            yield MetricCard("MOVIES", "0", "0 linked", card_id="card_movies")
            yield MetricCard("TV SHOWS", "0", "0 linked", card_id="card_tv")
            yield MetricCard("SPACE SAVED", "0 B", "zero-copy links", card_id="card_saved")

        with Horizontal(id="workspace"):
            with Vertical(id="sidebar"):
                actions_box = Vertical(id="actions_box", classes="panel-box")
                actions_box.border_title = " ACTIONS "
                with actions_box:
                    yield Button("[bold #6ee7b7]1[/]  ▶ Organize & Clean", id="run_all", classes="-primary-cta")
                    yield Button("[#38bdf8]2[/]  ✦ Cleanup Orphans", id="cleanup")
                    yield Button("[#38bdf8]3[/]  ↻ Rebuild Mappings", id="rebuild")
                    yield Static("─────────────────────────", classes="action-sep")
                    yield Button("[#38bdf8]4[/]  ⚙ Setup Workspace", id="setup")
                    yield Button("[#38bdf8]5[/]  ✓ Run Doctor", id="doctor")
                    hook_btn_label = "[#38bdf8]7[/]  ⎘ Copy qBit Hook" if os.name == "nt" else "[#38bdf8]7[/]  ⎘ Copy TR Hook"
                    yield Button(hook_btn_label, id="copy_qbit")
                    yield Button("[#64748b]C[/]  ⌫ Clear Log", id="clear")

                info_box = Vertical(id="info_box", classes="panel-box")
                info_box.border_title = " WORKSPACE "
                with info_box:
                    yield LoadingIndicator(id="spinner")
                    yield Static("", id="config_summary")

                fs_tag = "NTFS" if os.name == "nt" else ("APFS" if sys.platform == "darwin" else "POSIX")
                client_tag = "qBit" if os.name == "nt" else "TR/qBit"
                with Vertical(id="brand_card"):
                    yield Static(select_logo(42), id="brand_logo")
                    yield Static(
                        f"[bold #f8fafc]Kodi Media[/] [bold #38bdf8]Organizer[/]\n"
                        f"[#38bdf8]{client_tag}[/] [#475569]─▶[/] [#34d399]{fs_tag} 0B[/] [#475569]─▶[/] [#f8fafc]Kodi[/]\n"
                        f"[bold #34d399]v{__version__}[/] [#475569]·[/] [#94a3b8]{plat}[/] [#475569]·[/] [#64748b]MIT[/]",
                        id="brand_meta",
                    )

            with Vertical(id="main_pane"):
                with TabbedContent(id="tabs"):
                    with TabPane("Activity Log", id="tab_activity"):
                        yield RichLog(id="log", wrap=True, highlight=False, markup=True, max_lines=1000)
                    with TabPane("Library", id="tab_library"):
                        with Horizontal(id="library_bar"):
                            yield Input(
                                placeholder="Filter movies & TV shows (title, S01, 2024, orphan)…",
                                id="lib_filter",
                            )
                            yield Static("", id="lib_count")
                        yield DataTable(id="library_table", zebra_stripes=True)
                    with TabPane("Storage", id="tab_storage"):
                        yield Static("", id="storage_summary")
                        with Horizontal(id="storage_bar"):
                            yield Button("✦ Clean Orphans", id="st_clean", classes="-guide-primary")
                            yield Button("⌫ Prune Cache", id="st_prune")
                            yield Button("▶ Self-Test", id="st_selftest")
                            yield Button("↗ Open Folder", id="st_reveal")
                        yield DataTable(id="storage_table", zebra_stripes=True)
                    with TabPane("Hook Log", id="tab_hook"):
                        yield RichLog(id="hook_log_view", wrap=True, highlight=False, markup=True, max_lines=1000)
                    with TabPane("Setup Guide", id="tab_guide"):
                        with Horizontal(id="client_bar"):
                            yield Static("Client:", id="client_bar_label")
                            for cid in guides.CLIENT_ORDER:
                                prof = guides.CLIENT_PROFILES[cid]
                                cls = "-client-active" if cid == self.selected_client else ""
                                yield Button(prof.short_label, id=f"client_{cid}", classes=cls)
                        with Horizontal(id="guide_bar"):
                            yield Button("⚙ Setup Wizard", id="guide_setup", classes="-guide-primary")
                            yield Button("⎘ Copy Hook", id="guide_copy")
                            yield Button("▶ Self-Test", id="guide_selftest")
                            if sys.platform == "darwin":
                                yield Button("⚡ Auto-Sync", id="guide_agent")
                            yield Button("⇣ PATH", id="guide_path")
                        yield RichLog(id="guide_view", wrap=True, highlight=False, markup=True, auto_scroll=False, max_lines=1000)

        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#library_table", DataTable)
        table.add_columns("Type", "File", "Size", "Status")
        table.cursor_type = "row"

        st_table = self.query_one("#storage_table", DataTable)
        st_table.add_columns("Type", "Title", "Size", "Files", "Age", "Status")
        st_table.cursor_type = "row"

        self._append_log(f"[bold #38bdf8]Kodi Media Organizer[/] [#64748b]— {platform_label()} Hardlink Manager[/]")
        self._append_log("[#64748b]Press [bold #cbd5e1]1[/] to organize & clean, [bold #cbd5e1]4[/] to setup your drive, or [bold #cbd5e1]8[/] for the Setup Guide.[/]")
        self._refresh_dashboard()
        self._render_storage_tab()
        self._load_hook_log()
        self._render_setup_guide()
        if not self._resolve_paths()["kodi_root"]:
            self.query_one("#tabs", TabbedContent).active = "tab_guide"
        self._fit_logo()
        self.set_interval(0.15, self._poll_logs)
        self.set_interval(1.0, self._tick_clock)

    def on_resize(self) -> None:
        self._fit_logo()

    def _fit_logo(self) -> None:
        self.query_one("#brand_logo", Static).update(select_logo(self.size.height))

    def _tick_clock(self) -> None:
        self.query_one("#clock", Static).update(datetime.datetime.now().strftime("%H:%M:%S"))

    def _refresh_dashboard(self) -> None:
        info = self._resolve_paths()
        kodi_root: Path | None = info["kodi_root"]
        downloads_dir: Path | None = info["downloads_dir"]
        cfg = info["config"]

        card_drive = self.query_one("#card_drive", MetricCard)
        card_movies = self.query_one("#card_movies", MetricCard)
        card_tv = self.query_one("#card_tv", MetricCard)
        card_saved = self.query_one("#card_saved", MetricCard)
        summary = self.query_one("#config_summary", Static)

        if not kodi_root:
            card_drive.update_metric("[#fbbf24]● Unconfigured[/]", "Press 4 for Setup")
            card_movies.update_metric("—", "no library yet")
            card_tv.update_metric("—", "no library yet")
            card_saved.update_metric("—", "zero-copy links")
            summary.update("[#fbbf24]No config.toml yet[/]\nPress [bold #f8fafc]4[/] to pick drive.")
            return

        missing = unmounted_volumes([kodi_root, downloads_dir or ""], info["volume"])
        if missing:
            card_drive.update_metric("[bold #f87171]● Unmounted[/]", (missing[0].name or str(missing[0]))[:20])
            if not self.busy:
                self.query_one("#top_status", Label).update("[bold #f87171]▲ UNMOUNTED[/]")
        else:
            vol = volume_root(kodi_root)
            fstype = (volume_fstype(vol) or "mounted").upper() if vol else "LOCAL"
            vol_label = (vol.name or str(vol) if vol else kodi_root.parent.name)[:11]
            usage = disk_usage_info(kodi_root)
            fs_good = fstype in ("APFS", "NTFS", "REFS", "LOCAL", "MOUNTED")
            if usage is not None:
                free_color = "#f87171" if usage.pct_free < 5.0 else ("#fbbf24" if usage.pct_free < 15.0 else "#94a3b8")
                val = f"[bold {'#f87171' if usage.pct_free < 5.0 else ('#34d399' if fs_good else '#fbbf24')}]● {fstype}[/] [#64748b]{rich_escape(vol_label)}[/]"
                sub = f"[{free_color}]{_format_bytes(usage.free)} free[/] [#64748b]({usage.pct_free:.0f}%)[/]"
            else:
                color = "#34d399" if fs_good else "#fbbf24"
                val = f"[bold {color}]● {fstype}[/]"
                sub = rich_escape(vol_label)
            card_drive.update_metric(val, sub)
            if not self.busy:
                self.query_one("#top_status", Label).update("[bold #34d399]● READY[/]")

        stats = _compute_library_stats(info["movies_dest"], info["tv_dest"])
        card_movies.update_metric(str(stats["movies_count"]), f"{stats['movie_files']} linked file(s)")
        card_tv.update_metric(str(stats["tv_shows_count"]), f"{stats['tv_files']} linked file(s)")
        orphan_note = (
            f"[#fbbf24]{stats['orphans']} orphan(s) pending[/]"
            if stats["orphans"]
            else "0 orphans · zero-copy"
        )
        card_saved.update_metric(f"[bold #38bdf8]{_format_bytes(stats['saved_bytes'])}[/]", orphan_note)

        auto_clean = "[#34d399]ON[/]" if cfg.get("clean_orphans", True) else "[#fbbf24]OFF[/]"
        tvmaze = "[#34d399]ON[/]" if cfg.get("fetch_metadata", True) else "[#64748b]OFF[/]"
        rpc = "[#34d399]ON[/]" if cfg.get("kodi_rpc_url") else "[#64748b]OFF[/]"
        pending_count = len(load_pending())
        status_line = (
            f"[#fbbf24]Pending {pending_count}[/] [#64748b]TV[/] {tvmaze}"
            if pending_count
            else f"[#64748b]Clean[/] {auto_clean} [#64748b]TV[/] {tvmaze} [#64748b]RPC[/] {rpc}"
        )
        summary.update(
            f"[#64748b]Kodi[/] [#e2e8f0]{rich_escape(_short_path(kodi_root, 18))}[/]\n"
            f"[#64748b]DL[/]   [#e2e8f0]{rich_escape(_short_path(downloads_dir, 18))}[/]\n"
            f"{status_line}"
        )

        self._all_library_rows = stats["rows"]
        self._apply_library_filter(self.query_one("#lib_filter", Input).value)

    def _apply_library_filter(self, query: str) -> None:
        needle = query.strip().casefold()
        table = self.query_one("#library_table", DataTable)
        table.clear()
        matched = 0
        for kind_badge, name, size_str, status, search_key in self._all_library_rows:
            if not needle or needle in search_key:
                table.add_row(kind_badge, name, size_str, status)
                matched += 1
        total = len(self._all_library_rows)
        count_label = f"{matched} / {total}" if needle else f"{total} items"
        self.query_one("#lib_count", Static).update(count_label)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "lib_filter":
            self._apply_library_filter(event.value)

    def _load_hook_log(self) -> None:
        view = self.query_one("#hook_log_view", RichLog)
        view.clear()
        log_path = DEFAULT_LOG_FILE.expanduser()
        if not log_path.is_file():
            view.write(f"[#64748b]No background hook log yet at {rich_escape(str(log_path))}.[/]")
            view.write("[#64748b]It populates automatically whenever qBittorrent finishes a torrent.[/]")
            return
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in lines[-120:]:
            view.write(_style_log_line(line))

    def _render_storage_tab(self) -> None:
        info = self._resolve_paths()
        summary = self.query_one("#storage_summary", Static)
        table = self.query_one("#storage_table", DataTable)
        table.clear()

        if not info["kodi_root"]:
            summary.update(
                "[#fbbf24]No storage configured yet.[/] Open [bold #38bdf8]Setup Guide (8)[/] or press [bold #38bdf8]4[/] "
                "to pick an External SSD or Local Disk."
            )
            return

        rep = storage.analyze_storage(
            info["kodi_root"],
            info["movies_dest"],
            info["tv_dest"],
            info["downloads_dir"],
        )
        lines: list[str] = []
        if rep.disk:
            bar = _render_usage_bar(rep.disk.pct_used, width=26)
            free_c = "#f87171" if rep.disk.pct_free < 5.0 else ("#fbbf24" if rep.disk.pct_free < 15.0 else "#34d399")
            lines.append(
                f"{bar}  [bold {free_c}]{_format_bytes(rep.disk.free)} free[/] "
                f"[#64748b]of {_format_bytes(rep.disk.total)} ({rep.disk.pct_free:.0f}% free)[/]"
            )
            lines.append(
                f"[#94a3b8]Fits[/] [bold #f8fafc]~{rep.est_1080p_fit}×1080p[/] [#475569]│[/] "
                f"[bold #f8fafc]~{rep.est_4k_fit}×4K[/] [#475569]│[/] "
                f"[#94a3b8]Saved[/] [bold #38bdf8]{_format_bytes(rep.saved_bytes)}[/] "
                f"[#64748b]({_format_bytes(rep.without_hardlinks_bytes)} w/o links)[/]"
            )
        if rep.duplicates:
            dup_wasted = sum(w for _, _, w in rep.duplicates)
            lines.append(
                f"[bold #fbbf24]▲ {len(rep.duplicates)} duplicate release(s) in Downloads/[/] "
                f"[#94a3b8](~{_format_bytes(dup_wasted)} reclaimable)[/]"
            )
        elif rep.orphan_files:
            lines.append(
                f"[#fbbf24]● {rep.orphan_files} orphaned link(s) pending — click ✦ Clean Orphans to sweep.[/]"
            )
        else:
            lines.append("[#34d399]✓ Zero duplicate releases · 0 bytes duplicated by Kodi library[/]")

        summary.update("\n".join(lines))

        for t in rep.titles:
            kind_badge = "[#38bdf8]Movie[/]" if t.kind == "Movie" else "[#a78bfa]TV[/]"
            age = f"{t.age_days:.0f}d" if t.age_days >= 1.0 else "<1d"
            if t.orphans:
                status = f"[bold #f87171]● Orphan ({t.orphans})[/]"
            elif t.duplicate_copies > 1:
                status = f"[bold #fbbf24]▲ {t.duplicate_copies}x Dup[/]"
            elif t.hardlinked:
                status = "[#34d399]● 0B Link[/]"
            else:
                status = "[#94a3b8]● Linked[/]"
            table.add_row(
                kind_badge,
                rich_escape(t.title),
                _format_bytes(t.total_bytes),
                str(t.file_count),
                age,
                status,
            )

    def _render_setup_guide(self) -> None:
        view = self.query_one("#guide_view", RichLog)
        view.clear()
        info = self._resolve_paths()
        kodi_root: Path | None = info["kodi_root"]
        ssd_ok = bool(kodi_root) and not unmounted_volumes([kodi_root], info["volume"])
        path_ok = _is_on_path("kodi-tui") and _is_on_path("kodi-organize")
        targets, advice = discover_storage_targets()

        for cid in guides.CLIENT_ORDER:
            try:
                self.query_one(f"#client_{cid}", Button).set_class(cid == self.selected_client, "-client-active")
            except Exception:
                pass

        lines = guides.render_setup_guide_lines(
            client_id=self.selected_client,
            exe=_kodi_organize_executable(),
            kodi_root=kodi_root,
            downloads_dir=info["downloads_dir"],
            movies_dest=info["movies_dest"],
            tv_dest=info["tv_dest"],
            storage_targets=targets,
            storage_advice=advice,
            ssd_ok=ssd_ok,
            path_ok=path_ok,
        )
        for line in lines:
            view.write(line)

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        if event.pane.id == "tab_hook":
            self._load_hook_log()
        elif event.pane.id == "tab_library":
            self._refresh_dashboard()
        elif event.pane.id == "tab_storage":
            self._render_storage_tab()
        elif event.pane.id == "tab_guide":
            self._render_setup_guide()

    def _set_busy(self, busy: bool, message: str) -> None:
        self.busy = busy
        top_status = self.query_one("#top_status", Label)
        spinner = self.query_one("#spinner", LoadingIndicator)
        if busy:
            top_status.update(f"[bold #38bdf8]⟳ {rich_escape(message.upper())}[/]")
            spinner.add_class("visible")
        else:
            top_status.update("[bold #34d399]● READY[/]")
            spinner.remove_class("visible")
        for btn_id in ("run_all", "cleanup", "rebuild", "setup", "doctor"):
            self.query_one(f"#{btn_id}", Button).disabled = busy

    def _append_log(self, markup_text: str) -> None:
        log_widget = self.query_one("#log", RichLog)
        for line in markup_text.splitlines():
            log_widget.write(line)

    def _run_task(self, label: str, func) -> None:
        if self.worker and self.worker.is_alive():
            self.notify("A task is already running", severity="warning")
            return

        self.query_one("#tabs", TabbedContent).active = "tab_activity"
        self._set_busy(True, label)
        self._append_log("")
        self._append_log(f"[bold #38bdf8]━━━ {rich_escape(label)} ━━━[/]")

        def worker_target() -> None:
            handler = _QueueLogHandler(self.log_queue)
            logger = logging.getLogger("kodi_media_organizer")
            logger.setLevel(logging.INFO)
            logger.addHandler(handler)
            stream = _QueueStream(self.log_queue)
            try:
                with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
                    func()
            except Exception:
                self.log_queue.put("[bold #f87171]ERROR:\n" + rich_escape(traceback.format_exc()) + "[/]")
            finally:
                logger.removeHandler(handler)
                self.log_queue.put("__DONE__")

        self.worker = threading.Thread(target=worker_target, daemon=True)
        self.worker.start()

    def _poll_logs(self) -> None:
        while True:
            try:
                msg = self.log_queue.get_nowait()
            except queue.Empty:
                break

            if msg == "__DONE__":
                self._set_busy(False, "Ready")
                self._refresh_dashboard()
                self._render_storage_tab()
                self._render_setup_guide()
                self._append_log("[#475569]━━━ Done ━━━[/]")
            elif msg:
                self._append_log(msg)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid.startswith("client_"):
            self.action_select_client(bid.removeprefix("client_"))
            return
        actions = {
            "run_all": self.action_run_all,
            "cleanup": self.action_cleanup,
            "rebuild": self.action_rebuild,
            "setup": self.action_setup,
            "doctor": self.action_doctor,
            "copy_qbit": self.action_copy_qbit,
            "clear": self.action_clear_log,
            "guide_setup": self.action_setup,
            "guide_agent": self.action_install_launchagent,
            "guide_copy": self.action_copy_qbit,
            "guide_selftest": self.action_self_test,
            "guide_path": self.action_install_path,
            "st_clean": self.action_cleanup,
            "st_prune": self.action_prune_cache,
            "st_selftest": self.action_self_test,
            "st_reveal": self.action_reveal_folder,
        }
        action = actions.get(bid)
        if action:
            action()

    def action_select_client(self, client_id: str) -> None:
        cid = guides.normalize_client_id(client_id)
        self.selected_client = cid
        info = self._resolve_paths()
        if info["kodi_root"]:
            # Persist preferred_client into config.toml seamlessly
            try:
                initialize_workspace(
                    info["kodi_root"].parent,
                    config_path=self.config_path,
                    preferred_client=cid,
                )
            except OSError:
                pass
        self._render_setup_guide()
        prof = guides.CLIENT_PROFILES[cid]
        self.notify(f"Setup guide switched to {prof.label}", title="Client Selected")

    def action_self_test(self) -> None:
        info = self._require_configured()
        if not info:
            return

        def task() -> None:
            ok, lines = simulate_self_test(info["kodi_root"])
            for line in lines:
                print(line)
            if not ok:
                print("[FAIL] One or more self-test checks failed.")

        self._run_task("Live Hardlink & Parser Self-Test", task)

    def action_prune_cache(self) -> None:
        removed, freed = storage.prune_caches()
        if removed:
            msg = f"Pruned {removed} old cache/log file(s) ({_format_bytes(freed)} freed)"
        else:
            msg = "Caches & logs are already spotless (0 bytes to prune)"
        self.notify(msg, title="Cache Pruned")
        self._append_log(f"[#34d399][OK] {rich_escape(msg)}[/]")
        self._render_storage_tab()

    def action_reveal_folder(self) -> None:
        info = self._resolve_paths()
        target = info["kodi_root"].parent if info["kodi_root"] else Path.home()
        if reveal_in_file_manager(target):
            self.notify(f"Opened {target}", title="File Manager")
        else:
            self.notify(f"Path: {target}", title="Workspace Path")

    def action_install_launchagent(self) -> None:
        info = self._resolve_paths()
        if not info["kodi_root"]:
            self.notify("Configure your SSD first (press 4)", severity="warning")
            return
        try:
            plist, loaded = install_launchagent(
                _kodi_organize_executable(),
                info["kodi_root"],
                info["downloads_dir"],
            )
            state = "installed & active" if loaded else "written"
            self.notify(f"macOS Auto-Sync {state} (StartOnMount + WatchPaths)", title="Auto-Sync Ready")
            self._append_log(f"[#34d399][OK] LaunchAgent {state}: {rich_escape(str(plist))}[/]")
        except OSError as exc:
            self.notify(f"Could not install LaunchAgent: {exc}", severity="error")
        self._render_setup_guide()

    def action_open_guide(self) -> None:
        self._render_setup_guide()
        self.query_one("#tabs", TabbedContent).active = "tab_guide"

    def action_install_path(self) -> None:
        try:
            linked, updated_rc = install_to_path()
        except OSError as exc:
            self.notify(f"Failed to install to PATH: {exc}", severity="error")
            return
        if linked:
            msg = f"Installed {', '.join(linked)} to ~/.local/bin"
            if updated_rc:
                msg += " (updated ~/.zshrc — restart terminal)"
            self.notify(msg, title="PATH Updated")
            self._append_log(f"[#34d399][OK] {rich_escape(msg)}[/]")
        else:
            self.notify("Could not find CLI binaries next to Python executable", severity="warning")
        self._render_setup_guide()

    def _require_configured(self) -> dict[str, Any] | None:
        info = self._resolve_paths()
        if not info["kodi_root"]:
            self.notify("Configure your SSD first (press 4)", severity="warning")
            self._append_log("[#fbbf24]Not configured yet — press 4 (Setup Workspace) first.[/]")
            return None
        missing = unmounted_volumes([info["kodi_root"], info["downloads_dir"] or ""], info["volume"])
        if missing:
            self.notify(f"Volume {missing[0].name} is not mounted", severity="error")
            self._append_log(f"[bold #f87171]Drive {rich_escape(str(missing[0]))} is not mounted. Connect your SSD and try again.[/]")
            return None
        return info

    def action_run_all(self) -> None:
        info = self._require_configured()
        if not info:
            return

        def task() -> None:
            cfg = OrganizerConfig(
                movies_dest=info["movies_dest"],
                tv_dest=info["tv_dest"],
                fetch_metadata=bool(info["config"].get("fetch_metadata", True)),
                show_overrides=info["config"].get("show_name_overrides", {}),
            )
            with run_lock(DEFAULT_LOCK_FILE) as acquired:
                if not acquired:
                    log.error("Timed out waiting for another organizer run.")
                    return
                p_linked, p_errors = cli._drain_pending_queue(cfg)
                linked, errors = scan_downloads_folder(info["downloads_dir"], cfg)
                removed = linker.clean_orphans(info["movies_dest"], "movies")
                removed += linker.clean_orphans(info["tv_dest"], "tv")
                log.info(
                    "Summary: %d new link(s), %d old link(s) cleaned, %d error(s).",
                    p_linked + linked,
                    removed,
                    p_errors + errors,
                )

        self._run_task("Organize & Cleanup", task)

    def action_cleanup(self) -> None:
        info = self._require_configured()
        if not info:
            return

        def task() -> None:
            with run_lock(DEFAULT_LOCK_FILE) as acquired:
                if not acquired:
                    log.error("Timed out waiting for another organizer run.")
                    return
                m = linker.clean_orphans(info["movies_dest"], "movies")
                t = linker.clean_orphans(info["tv_dest"], "tv")
                log.info("Cleanup complete: removed %d movie orphan(s), %d TV orphan(s).", m, t)

        self._run_task("Cleanup Orphans", task)

    def action_rebuild(self) -> None:
        info = self._require_configured()
        if not info:
            return

        def task() -> None:
            with run_lock(DEFAULT_LOCK_FILE) as acquired:
                if not acquired:
                    log.error("Timed out waiting for another organizer run.")
                    return
                ms, mf = linker.rebuild_mappings(info["downloads_dir"], info["movies_dest"], "movies")
                ts, tf = linker.rebuild_mappings(info["downloads_dir"], info["tv_dest"], "tv")
                log.info("Rebuilt mappings: movies %d/%d matched, TV %d/%d matched.", mf, ms, tf, ts)

        self._run_task("Rebuild Mappings", task)

    def action_setup(self) -> None:
        info = self._resolve_paths()
        default_root = str(info["kodi_root"].parent) if info["kodi_root"] else _detect_default_drive()
        self.push_screen(SetupScreen(default_root, self.selected_client), self._on_setup_result)

    def _on_setup_result(self, result: tuple[str, str] | str | None) -> None:
        if not result:
            self._append_log("[#64748b]Setup cancelled.[/]")
            return
        if isinstance(result, tuple):
            selected_root, selected_client = result
        else:
            selected_root, selected_client = result, self.selected_client
        self.selected_client = guides.normalize_client_id(selected_client)

        def task() -> None:
            paths = initialize_workspace(
                Path(selected_root),
                config_path=self.config_path,
                preferred_client=self.selected_client,
            )
            print("[OK] Workspace ready:")
            for key in ("downloads_dir", "movies_dest", "tv_dest", "config_path"):
                print(f"  {key}: {paths[key]}")
            payload, label = guides.copy_payload_for_client(
                self.selected_client,
                _kodi_organize_executable(),
                paths["kodi_root"],
            )
            copied = _copy_to_clipboard(payload)
            print(f"\nSelected client: {guides.CLIENT_PROFILES[self.selected_client].label}")
            print(f"{label}:")
            print(f"  {payload}")
            if copied:
                print(f"\n[OK] Copied {label} to clipboard!")
            print("Tip: Open Setup Guide (press 8) for exact step-by-step instructions.")

        self._run_task(f"Setup Workspace ({selected_root})", task)

    def action_doctor(self) -> None:
        info = self._resolve_paths()
        if not info["kodi_root"]:
            self.notify("Configure your SSD first (press 4)", severity="warning")
            self._append_log("[#fbbf24]Not configured yet — press 4 (Setup Workspace) first.[/]")
            return

        def task() -> None:
            cli._run_doctor(
                info["kodi_root"],
                info["movies_dest"],
                info["tv_dest"],
                info["downloads_dir"],
                info["volume"],
                DEFAULT_LOG_FILE.expanduser(),
            )

        self._run_task("Doctor Check", task)

    def action_hook_log(self) -> None:
        self._load_hook_log()
        self.query_one("#tabs", TabbedContent).active = "tab_hook"

    def action_copy_qbit(self) -> None:
        info = self._resolve_paths()
        kodi_root = info["kodi_root"] or Path(r"D:\Media\Kodi" if os.name == "nt" else str(Path.home() / "Media" / "Kodi"))
        to_copy, label = guides.copy_payload_for_client(
            self.selected_client,
            _kodi_organize_executable(),
            kodi_root,
        )
        if _copy_to_clipboard(to_copy):
            if info["kodi_root"]:
                self.notify(f"Copied {label} to clipboard!", title="Copied")
            else:
                self.notify(f"Copied template {label} (run Setup [4] to personalize)", title="Copied")
        self._append_log(f"[bold #38bdf8]{label}:[/]\n  {rich_escape(to_copy)}")

    def action_clear_log(self) -> None:
        self.query_one("#log", RichLog).clear()
        self._append_log("[#64748b]Log cleared.[/]")


def main() -> None:
    app = KodiMediaTUI()
    app.run()


if __name__ == "__main__":
    main()
