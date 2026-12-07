"""Modern macOS Textual TUI for Kodi Media Organizer.

Run with ``kodi-tui`` (or ``uv run kodi-tui``).
"""

from __future__ import annotations

import contextlib
import io
import logging
import os
import queue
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
    Header,
    Input,
    Label,
    LoadingIndicator,
    RichLog,
    Static,
    TabbedContent,
    TabPane,
)

from . import __version__, cli, linker
from .organizer import MOVIE, TV, OrganizerConfig, Torrent, organize
from .parser import is_macos_junk
from .platform_mac import (
    DEFAULT_CONFIG_FILE,
    DEFAULT_LOCK_FILE,
    DEFAULT_LOG_FILE,
    run_lock,
    unmounted_volumes,
    volume_fstype,
    volume_root,
)

log = logging.getLogger("kodi_media_organizer")

_CATEGORY_FOLDERS = {
    "movies": MOVIE,
    "movie": MOVIE,
    "films": MOVIE,
    "tv": TV,
    "tvshows": TV,
    "tv shows": TV,
    "shows": TV,
    "series": TV,
}
_SKIP_TOP_FOLDERS = {"incomplete", "temp", "tmp", "partial", ".trashes", ".spotlight-v100"}


def _mounted_external_volumes() -> list[Path]:
    volumes = Path("/Volumes")
    found: list[Path] = []
    if volumes.is_dir():
        for entry in sorted(volumes.iterdir()):
            if entry.name.startswith(".") or entry.is_symlink():
                continue
            if entry.name in ("Macintosh HD", "Recovery", "Preboot", "VM", "Data"):
                continue
            if os.path.ismount(entry):
                found.append(entry)
    return found


def _detect_default_drive() -> str:
    vols = _mounted_external_volumes()
    return str(vols[0]) if vols else "/Volumes/MediaDrive"


def _kodi_organize_executable() -> Path:
    venv_bin = Path(sys.executable).parent / "kodi-organize"
    if venv_bin.exists():
        return venv_bin
    return Path("kodi-organize")


def _qbit_command(kodi_root: Path) -> str:
    exe = _kodi_organize_executable()
    return (
        f'{exe} --content-path "%F" --name "%N" --category "%L" '
        f'--save-path "%D" --root-path "%R" --kodi-root "{kodi_root}"'
    )


def _copy_to_clipboard(text: str) -> bool:
    if sys.platform != "darwin":
        return False
    try:
        subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True, timeout=3)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def _format_bytes(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{num_bytes} B"


def _compute_library_stats(movies_dest: Path | None, tv_dest: Path | None) -> dict[str, Any]:
    """Read tracked hardlink maps to compute movie/TV counts, orphans, and space saved."""
    movie_map = linker.load_mapping(linker.mapping_path(movies_dest, "movies")) if movies_dest else {}
    tv_map = linker.load_mapping(linker.mapping_path(tv_dest, "tv")) if tv_dest else {}

    movie_folders: set[str] = set()
    tv_shows: set[str] = set()
    saved_bytes = 0
    orphans = 0
    rows: list[tuple[str, str, str, str]] = []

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

            size_str = "-"
            if dst_exists and not dst_p.is_symlink():
                try:
                    st = os.stat(dst_p)
                    size_str = _format_bytes(st.st_size)
                    if src_exists and st.st_nlink >= 2:
                        saved_bytes += st.st_size
                except OSError:
                    pass
            elif dst_exists and dst_p.is_symlink():
                size_str = "symlink"

            if not src_exists:
                orphans += 1
                status = "[bold red]● Orphan[/]"
            elif not dst_exists:
                status = "[yellow]● Missing[/]"
            else:
                status = "[green]● Linked[/]"
            rows.append((kind, dst_p.name, size_str, status))

    return {
        "movies_count": len(movie_folders),
        "movie_files": len(movie_map),
        "tv_shows_count": len(tv_shows),
        "tv_files": len(tv_map),
        "saved_bytes": saved_bytes,
        "orphans": orphans,
        "rows": rows,
    }


def initialize_workspace(drive_root: Path, config_path: Path | None = None) -> dict[str, Path]:
    """Create Downloads + Kodi/{Movies,TV Shows} on the drive and write config.toml."""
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
    overrides = existing.get("show_name_overrides", {
        "That Night (2026)": "Esa noche",
        "Star Wars Maul Shadow Lord": "Star Wars: Maul - Shadow Lord",
    })

    def _toml_str(s: str) -> str:
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'

    lines = [
        "# Kodi Media Organizer macOS configuration",
        f"kodi_root = {_toml_str(str(kodi_root))}",
        f"downloads_dir = {_toml_str(str(downloads_dir))}",
        f"movies_dest = {_toml_str(str(movies_dest))}",
        f"tv_dest = {_toml_str(str(tv_dest))}",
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
    return {
        "drive_root": drive_root,
        "downloads_dir": downloads_dir,
        "kodi_root": kodi_root,
        "movies_dest": movies_dest,
        "tv_dest": tv_dest,
        "config_path": cfg_path,
    }


def scan_downloads_folder(downloads_dir: Path, cfg: OrganizerConfig) -> tuple[int, int]:
    """Organize every torrent in ``downloads_dir`` (supports flat or Movies/TV Shows subfolders)."""
    if not downloads_dir.exists():
        log.warning("Downloads folder not found: %s", downloads_dir)
        return 0, 0

    items: list[tuple[Path, str]] = []
    for entry in sorted(downloads_dir.iterdir()):
        if entry.name.startswith(".") or is_macos_junk(entry.name):
            continue
        low = entry.name.casefold()
        if entry.is_dir() and low in _SKIP_TOP_FOLDERS:
            continue
        if entry.is_dir() and low in _CATEGORY_FOLDERS:
            cat_type = _CATEGORY_FOLDERS[low]
            for child in sorted(entry.iterdir()):
                if child.name.startswith(".") or is_macos_junk(child.name):
                    continue
                items.append((child, cat_type))
        else:
            items.append((entry, "auto"))

    total_linked = 0
    total_errors = 0
    log.info("Scanning %d item(s) in %s...", len(items), downloads_dir)
    for path, media_type in items:
        torrent = Torrent(content_path=path, name=path.name)
        report = organize(torrent, cfg, media_type=media_type)
        total_linked += sum(1 for o in report.outcomes if o.changed)
        total_errors += len(report.errors)
    return total_linked, total_errors


def _style_log_line(raw: str) -> str:
    esc = rich_escape(raw)
    if "[ERROR]" in raw or "[FAIL]" in raw or raw.startswith("ERROR:"):
        return f"[bold red]{esc}[/]"
    if "[WARNING]" in raw or "[WARN]" in raw or "Skipped (" in raw:
        return f"[yellow]{esc}[/]"
    if "Hardlinked:" in raw or "Migrated old link:" in raw or "[OK]" in raw:
        return f"[green]{esc}[/]"
    if "Removing orphan" in raw or "Removing broken symlink" in raw:
        return f"[magenta]{esc}[/]"
    if "Already linked:" in raw:
        return f"[dim]{esc}[/]"
    return esc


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


class SetupScreen(ModalScreen[str | None]):
    """Modern modal to pick an external APFS SSD and initialize the workspace."""

    CSS = """
    SetupScreen {
        align: center middle;
        background: rgba(10, 14, 24, 0.72);
    }

    #panel {
        width: 78;
        height: auto;
        padding: 1 3 2 3;
        border: round #38bdf8;
        background: #111827;
    }

    #title {
        text-style: bold;
        color: #f8fafc;
        margin-bottom: 1;
    }

    #subtitle {
        color: #94a3b8;
        margin-bottom: 1;
    }

    #setup_root {
        width: 100%;
        margin-bottom: 1;
    }

    #setup_buttons {
        height: auto;
        align: right middle;
        padding-top: 1;
    }

    #setup_buttons Button {
        margin-left: 1;
    }
    """

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, default_root: str) -> None:
        super().__init__()
        self.default_root = default_root

    def compose(self) -> ComposeResult:
        with Vertical(id="panel"):
            yield Label("⚙  Setup External APFS Workspace", id="title")
            yield Static(
                "Enter your external SSD path (e.g. /Volumes/MediaDrive).\n"
                "Creates Downloads/, Kodi/Movies/, Kodi/TV Shows/, writes config.toml,\n"
                "and copies the qBittorrent hook command straight to your clipboard.",
                id="subtitle",
            )
            yield Input(value=self.default_root, id="setup_root", placeholder="/Volumes/MediaDrive")
            with Horizontal(id="setup_buttons"):
                yield Button("Cancel", id="cancel", variant="default")
                yield Button("Create & Copy Command", id="create", variant="success")

    def on_mount(self) -> None:
        self.query_one("#setup_root", Input).focus()

    def action_cancel(self) -> None:
        self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip())

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "create":
            self.dismiss(self.query_one("#setup_root", Input).value.strip())
        else:
            self.dismiss(None)


class MetricCard(Vertical):
    """Compact KPI card in the top telemetry strip."""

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
    SUB_TITLE = f"macOS APFS  •  v{__version__}"

    CSS = """
    Screen {
        background: #0b1120;
        color: #e2e8f0;
        layout: vertical;
    }

    Header {
        background: #0f172a;
        color: #f8fafc;
        border-bottom: solid #1e293b;
    }

    Footer {
        background: #0f172a;
        border-top: solid #1e293b;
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
        padding: 1 2 0 2;
    }

    /* Left sidebar */
    #sidebar {
        width: 32;
        height: 1fr;
        margin-right: 2;
        overflow-y: auto;
    }

    .panel-box {
        background: #111827;
        border: round #1e293b;
        padding: 1 2;
        height: auto;
        margin-bottom: 1;
    }

    .section-title {
        color: #38bdf8;
        text-style: bold;
        margin-bottom: 1;
    }

    #actions_box Button {
        width: 100%;
        height: 1;
        min-height: 1;
        border: none;
        padding: 0 1;
        margin-bottom: 1;
        content-align: left middle;
    }

    #actions_box Button:last-child {
        margin-bottom: 0;
    }

    #status_bar {
        height: auto;
        padding: 0 1;
        margin-bottom: 1;
    }

    #status {
        text-style: bold;
        color: #22c55e;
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
    }

    /* Right tabbed content pane */
    #main_pane {
        width: 1fr;
        height: 1fr;
        background: #111827;
        border: round #1e293b;
        padding: 0 1 1 1;
    }

    TabbedContent {
        height: 1fr;
    }

    TabPane {
        height: 1fr;
        padding: 1 0 0 0;
    }

    #log, #hook_log_view {
        height: 1fr;
        background: #0b1120;
        border: round #1e293b;
        padding: 0 1;
    }

    #library_table {
        height: 1fr;
        background: #0b1120;
    }
    """

    BINDINGS = [
        Binding("1", "run_all", "Organize+Clean"),
        Binding("2", "cleanup", "Cleanup"),
        Binding("3", "rebuild", "Rebuild"),
        Binding("4", "setup", "Setup"),
        Binding("5", "doctor", "Doctor"),
        Binding("6", "hook_log", "Hook Log"),
        Binding("7", "copy_qbit", "Copy qBit Cmd"),
        Binding("c", "clear_log", "Clear"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, config_path: Path | None = None) -> None:
        super().__init__()
        self.config_path = config_path
        self.log_queue: queue.Queue[str] = queue.Queue()
        self.worker: threading.Thread | None = None
        self.busy = False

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
        yield Header(show_clock=True)
        with Horizontal(id="metrics"):
            yield MetricCard("STORAGE VOLUME", "Checking...", "", card_id="card_drive")
            yield MetricCard("MOVIES", "0", "0 tracked links", card_id="card_movies")
            yield MetricCard("TV SHOWS", "0", "0 tracked links", card_id="card_tv")
            yield MetricCard("SPACE SAVED", "0 B", "zero-copy hardlinks", card_id="card_saved")

        with Horizontal(id="workspace"):
            with Vertical(id="sidebar"):
                with Vertical(id="actions_box", classes="panel-box"):
                    yield Static("ACTIONS", classes="section-title")
                    yield Button("▶  Organize & Clean   [1]", id="run_all", variant="success")
                    yield Button("✦  Cleanup Orphans    [2]", id="cleanup", variant="primary")
                    yield Button("↻  Rebuild Mappings   [3]", id="rebuild", variant="warning")
                    yield Button("⚙  Setup Workspace    [4]", id="setup", variant="default")
                    yield Button("✓  Run Doctor         [5]", id="doctor", variant="default")
                    yield Button("⎘  Copy qBit Command  [7]", id="copy_qbit", variant="default")
                    yield Button("⌫  Clear Log          [C]", id="clear", variant="default")

                with Vertical(id="info_box", classes="panel-box"):
                    yield Static("STATUS & CONFIG", classes="section-title")
                    with Vertical(id="status_bar"):
                        yield Label("● Ready", id="status")
                        yield LoadingIndicator(id="spinner")
                    yield Static("", id="config_summary")

            with Vertical(id="main_pane"):
                with TabbedContent(id="tabs"):
                    with TabPane("Activity Log", id="tab_activity"):
                        yield RichLog(id="log", wrap=True, highlight=False, markup=True)
                    with TabPane("Library", id="tab_library"):
                        yield DataTable(id="library_table", zebra_stripes=True)
                    with TabPane("qBit Hook Log", id="tab_hook"):
                        yield RichLog(id="hook_log_view", wrap=True, highlight=False, markup=True)

        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#library_table", DataTable)
        table.add_columns("Type", "File", "Size", "Status")
        table.cursor_type = "row"

        self._append_log("[bold cyan]Kodi Media Organizer[/] [dim]— macOS APFS Hardlink Manager[/]")
        self._append_log("[dim]Press [1] to organize & clean, [4] to configure your SSD, or [5] to run Doctor.[/]")
        self._refresh_dashboard()
        self._load_hook_log()
        self.set_interval(0.15, self._poll_logs)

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
            card_drive.update_metric("[yellow]Not Configured[/]", "Press [4] Setup")
            card_movies.update_metric("—", "no library yet")
            card_tv.update_metric("—", "no library yet")
            card_saved.update_metric("—", "zero-copy APFS")
            summary.update("[yellow]No config.toml found.[/]\nClick [bold]Setup Workspace[/] to begin.")
            return

        missing = unmounted_volumes([kodi_root, downloads_dir or ""], info["volume"])
        if missing:
            card_drive.update_metric("[bold red]● Unmounted[/]", missing[0].name)
        else:
            vol = volume_root(kodi_root)
            fstype = (volume_fstype(vol) or "mounted").upper() if vol else "LOCAL"
            vol_label = vol.name if vol else kodi_root.parent.name
            color = "green" if fstype in ("APFS", "LOCAL", "MOUNTED") else "yellow"
            card_drive.update_metric(f"[bold {color}]● {fstype}[/]", vol_label)

        stats = _compute_library_stats(info["movies_dest"], info["tv_dest"])
        card_movies.update_metric(str(stats["movies_count"]), f"{stats['movie_files']} linked file(s)")
        card_tv.update_metric(str(stats["tv_shows_count"]), f"{stats['tv_files']} linked file(s)")
        orphan_note = (
            f"[yellow]{stats['orphans']} orphan(s) pending[/]"
            if stats["orphans"]
            else "0 orphans  •  0 B duplicated"
        )
        card_saved.update_metric(f"[bold cyan]{_format_bytes(stats['saved_bytes'])}[/]", orphan_note)

        auto_clean = "[green]ON[/]" if cfg.get("clean_orphans", True) else "[yellow]OFF[/]"
        tvmaze = "[green]ON[/]" if cfg.get("fetch_metadata", True) else "[dim]OFF[/]"
        rpc = "[green]ON[/]" if cfg.get("kodi_rpc_url") else "[dim]OFF[/]"
        summary.update(
            f"[bold]Kodi:[/] {rich_escape(str(kodi_root))}\n"
            f"[bold]Downloads:[/] {rich_escape(str(downloads_dir))}\n"
            f"[bold]Auto-Clean:[/] {auto_clean}   [bold]TVMaze:[/] {tvmaze}\n"
            f"[bold]Kodi RPC:[/] {rpc}"
        )

        table = self.query_one("#library_table", DataTable)
        table.clear()
        for row in stats["rows"]:
            table.add_row(*row)

    def _load_hook_log(self) -> None:
        view = self.query_one("#hook_log_view", RichLog)
        view.clear()
        log_path = DEFAULT_LOG_FILE.expanduser()
        if not log_path.is_file():
            view.write(f"[dim]No background hook log yet at {rich_escape(str(log_path))}.[/]")
            view.write("[dim]It will populate automatically when qBittorrent finishes a torrent.[/]")
            return
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in lines[-120:]:
            view.write(_style_log_line(line))

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        if event.pane.id == "tab_hook":
            self._load_hook_log()
        elif event.pane.id == "tab_library":
            self._refresh_dashboard()

    def _set_busy(self, busy: bool, message: str) -> None:
        self.busy = busy
        status_label = self.query_one("#status", Label)
        spinner = self.query_one("#spinner", LoadingIndicator)
        if busy:
            status_label.update(f"[bold cyan]⟳ {rich_escape(message)}[/]")
            spinner.add_class("visible")
        else:
            status_label.update("[bold green]● Ready[/]")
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
        self._append_log(f"[bold cyan]━━━ {rich_escape(label)} ━━━[/]")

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
                self.log_queue.put("[bold red]ERROR:\n" + rich_escape(traceback.format_exc()) + "[/]")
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
                self._append_log("[dim]━━━ Done ━━━[/]")
            elif msg:
                self._append_log(msg)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        actions = {
            "run_all": self.action_run_all,
            "cleanup": self.action_cleanup,
            "rebuild": self.action_rebuild,
            "setup": self.action_setup,
            "doctor": self.action_doctor,
            "copy_qbit": self.action_copy_qbit,
            "clear": self.action_clear_log,
        }
        action = actions.get(event.button.id or "")
        if action:
            action()

    def _require_configured(self) -> dict[str, Any] | None:
        info = self._resolve_paths()
        if not info["kodi_root"]:
            self.notify("Configure your SSD first (press 4)", severity="warning")
            self._append_log("[yellow]Not configured yet — press [4] Setup Workspace first.[/]")
            return None
        missing = unmounted_volumes([info["kodi_root"], info["downloads_dir"] or ""], info["volume"])
        if missing:
            self.notify(f"Volume {missing[0].name} is not mounted", severity="error")
            self._append_log(f"[bold red]Drive {rich_escape(str(missing[0]))} is not mounted. Connect your SSD and try again.[/]")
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
                linked, errors = scan_downloads_folder(info["downloads_dir"], cfg)
                removed = linker.clean_orphans(info["movies_dest"], "movies")
                removed += linker.clean_orphans(info["tv_dest"], "tv")
                log.info("Summary: %d new link(s), %d old link(s) cleaned, %d error(s).", linked, removed, errors)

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
        self.push_screen(SetupScreen(default_root), self._on_setup_result)

    def _on_setup_result(self, selected_root: str | None) -> None:
        if not selected_root:
            self._append_log("[dim]Setup cancelled.[/]")
            return

        def task() -> None:
            paths = initialize_workspace(Path(selected_root), config_path=self.config_path)
            print("[OK] Workspace ready:")
            for key in ("downloads_dir", "movies_dest", "tv_dest", "config_path"):
                print(f"  {key}: {paths[key]}")
            cmd = _qbit_command(paths["kodi_root"])
            copied = _copy_to_clipboard(cmd)
            print("\nqBittorrent command (Settings -> Downloads -> Run on torrent finished):")
            print(f"  {cmd}")
            if copied:
                print("\n[OK] Copied qBittorrent command to clipboard!")

        self._run_task(f"Setup Workspace ({selected_root})", task)

    def action_doctor(self) -> None:
        info = self._resolve_paths()
        if not info["kodi_root"]:
            self.notify("Configure your SSD first (press 4)", severity="warning")
            self._append_log("[yellow]Not configured yet — press [4] Setup Workspace first.[/]")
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
        if not info["kodi_root"]:
            self.notify("Configure your SSD first (press 4)", severity="warning")
            return
        cmd = _qbit_command(info["kodi_root"])
        if _copy_to_clipboard(cmd):
            self.notify("Copied qBittorrent command to clipboard!", title="Copied")
        self._append_log(f"[bold cyan]qBittorrent command:[/]\n  {rich_escape(cmd)}")

    def action_clear_log(self) -> None:
        self.query_one("#log", RichLog).clear()
        self._append_log("[dim]Log cleared.[/]")


def main() -> None:
    app = KodiMediaTUI()
    app.run()


if __name__ == "__main__":
    main()
