"""macOS Textual TUI for Kodi Media Organizer.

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

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Footer, Header, Input, Label, RichLog, Static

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


def _detect_default_drive() -> str:
    """Suggest the first mounted external volume under /Volumes, or /Volumes/MediaDrive."""
    volumes = Path("/Volumes")
    if volumes.is_dir():
        for entry in sorted(volumes.iterdir()):
            if entry.name.startswith(".") or entry.is_symlink():
                continue
            if entry.name in ("Macintosh HD", "Recovery", "Preboot", "VM", "Data"):
                continue
            if os.path.ismount(entry):
                return str(entry)
    return "/Volumes/MediaDrive"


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


class _QueueLogHandler(logging.Handler):
    def __init__(self, target_queue: queue.Queue[str]) -> None:
        super().__init__(level=logging.INFO)
        self.target_queue = target_queue
        self.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.target_queue.put(self.format(record))
        except Exception:
            pass


class _QueueStream(io.TextIOBase):
    def __init__(self, target_queue: queue.Queue[str]) -> None:
        self.target_queue = target_queue

    def write(self, s: str) -> int:
        if s and s.strip():
            self.target_queue.put(s.rstrip("\n"))
        return len(s)


class SetupScreen(ModalScreen[str | None]):
    """Modal to pick the external APFS SSD root and initialize the workspace."""

    CSS = """
    SetupScreen {
        align: center middle;
    }

    #panel {
        width: 82;
        height: auto;
        padding: 1 2;
        border: round $accent;
        background: $surface;
    }

    #title {
        text-style: bold;
        margin-bottom: 1;
    }

    #setup_root {
        width: 100%;
        margin-top: 1;
    }

    #setup_buttons {
        height: auto;
        padding-top: 1;
    }
    """

    def __init__(self, default_root: str) -> None:
        super().__init__()
        self.default_root = default_root

    def compose(self) -> ComposeResult:
        with Vertical(id="panel"):
            yield Label("Setup Kodi Media Organizer (macOS)", id="title")
            yield Static(
                "Enter your external APFS drive path (e.g. /Volumes/MediaDrive).\n"
                "Creates Downloads/, Kodi/Movies/, Kodi/TV Shows/ and saves config.toml."
            )
            yield Input(value=self.default_root, id="setup_root", placeholder="/Volumes/MediaDrive")
            with Horizontal(id="setup_buttons"):
                yield Button("Create Workspace", id="create", variant="success")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "create":
            self.dismiss(self.query_one("#setup_root", Input).value.strip())
        else:
            self.dismiss(None)


class KodiMediaTUI(App):
    TITLE = "Kodi Media Organizer"
    SUB_TITLE = f"macOS APFS TUI v{__version__}"

    CSS = """
    Screen {
        layout: vertical;
    }

    #top {
        height: auto;
        padding: 1 2 0 2;
    }

    #status {
        color: $text;
        text-style: bold;
    }

    #paths_info {
        color: $text-muted;
        margin-top: 0;
    }

    #buttons {
        height: auto;
        padding: 1 2 0 2;
    }

    Button {
        margin-right: 1;
        min-width: 16;
    }

    #log_wrap {
        height: 1fr;
        padding: 1 2 1 2;
    }

    #log {
        border: round $accent;
    }
    """

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("1", "run_all", "Organize+Clean"),
        Binding("2", "cleanup", "Cleanup"),
        Binding("3", "rebuild", "Rebuild"),
        Binding("4", "setup", "Setup"),
        Binding("5", "doctor", "Doctor"),
        Binding("6", "hook_log", "Hook Log"),
        Binding("c", "clear_log", "Clear"),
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

    def _status_summary(self) -> str:
        info = self._resolve_paths()
        kodi_root: Path | None = info["kodi_root"]
        downloads_dir: Path | None = info["downloads_dir"]
        if not kodi_root:
            return "Not configured yet — click [Setup Workspace] (or press 4) to pick your /Volumes/<Drive>."
        missing = unmounted_volumes([kodi_root, downloads_dir or ""], info["volume"])
        if missing:
            mount_str = f"UNMOUNTED ({missing[0]})"
        else:
            vol = volume_root(kodi_root)
            fstype = volume_fstype(vol) if vol else None
            mount_str = f"Mounted ({fstype or 'ready'})" if vol else "Local path"
        return f"Kodi: {kodi_root}  |  Downloads: {downloads_dir}  |  Drive: {mount_str}"

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Vertical(id="top"):
            yield Label("Ready", id="status")
            yield Static(self._status_summary(), id="paths_info")
        with Horizontal(id="buttons"):
            yield Button("Organize + Clean", id="run_all", variant="success")
            yield Button("Cleanup Only", id="cleanup", variant="primary")
            yield Button("Rebuild Map", id="rebuild", variant="warning")
            yield Button("Setup Workspace", id="setup", variant="primary")
            yield Button("Doctor", id="doctor", variant="default")
            yield Button("Hook Log", id="hook_log", variant="default")
            yield Button("Clear", id="clear", variant="default")
        with Vertical(id="log_wrap"):
            yield RichLog(id="log", wrap=True, highlight=True, markup=False)
        yield Footer()

    def on_mount(self) -> None:
        self._append_log("Kodi Media Organizer (macOS) ready.")
        self._append_log("Hotkeys: [1] Organize+Clean  [2] Cleanup  [3] Rebuild  [4] Setup  [5] Doctor  [6] Hook Log  [C] Clear  [Q] Quit")
        self.set_interval(0.15, self._poll_logs)

    def _refresh_paths_banner(self) -> None:
        self.query_one("#paths_info", Static).update(self._status_summary())

    def _set_busy(self, busy: bool, message: str) -> None:
        self.busy = busy
        self.query_one("#status", Label).update(message)
        for btn_id in ("run_all", "cleanup", "rebuild", "setup", "doctor", "hook_log"):
            self.query_one(f"#{btn_id}", Button).disabled = busy

    def _append_log(self, text: str) -> None:
        log_widget = self.query_one("#log", RichLog)
        for line in text.splitlines():
            log_widget.write(line)

    def _run_task(self, label: str, func) -> None:
        if self.worker and self.worker.is_alive():
            self.notify("A task is already running", severity="warning")
            return

        self._set_busy(True, f"Running: {label}")
        self._append_log("")
        self._append_log(f"=== {label} ===")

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
                self.log_queue.put("ERROR:\n" + traceback.format_exc())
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
                self._refresh_paths_banner()
                self._append_log("=== Done ===")
            elif msg:
                self._append_log(msg)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        actions = {
            "run_all": self.action_run_all,
            "cleanup": self.action_cleanup,
            "rebuild": self.action_rebuild,
            "setup": self.action_setup,
            "doctor": self.action_doctor,
            "hook_log": self.action_hook_log,
            "clear": self.action_clear_log,
        }
        action = actions.get(event.button.id or "")
        if action:
            action()

    def _require_configured(self) -> dict[str, Any] | None:
        info = self._resolve_paths()
        if not info["kodi_root"]:
            self._append_log("Not configured yet — press [4] Setup Workspace first.")
            return None
        missing = unmounted_volumes([info["kodi_root"], info["downloads_dir"] or ""], info["volume"])
        if missing:
            self._append_log(f"Drive {missing[0]} is not mounted. Connect your SSD and try again.")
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

        self._run_task("Organize + Cleanup", task)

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

        self._run_task("Cleanup Only", task)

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
            self._append_log("Setup cancelled.")
            return

        def task() -> None:
            paths = initialize_workspace(Path(selected_root), config_path=self.config_path)
            print("Workspace ready:")
            for key in ("downloads_dir", "movies_dest", "tv_dest", "config_path"):
                print(f"  {key}: {paths[key]}")
            cmd = _qbit_command(paths["kodi_root"])
            copied = _copy_to_clipboard(cmd)
            print("\nqBittorrent command (Settings -> Downloads -> Run on torrent finished):")
            print(f"  {cmd}")
            if copied:
                print("\n(Copied qBittorrent command to clipboard!)")

        self._run_task(f"Setup Workspace ({selected_root})", task)

    def action_doctor(self) -> None:
        info = self._resolve_paths()
        if not info["kodi_root"]:
            self._append_log("Not configured yet — press [4] Setup Workspace first.")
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
        log_path = DEFAULT_LOG_FILE.expanduser()
        self._append_log("")
        self._append_log(f"=== Recent qBittorrent Hook Log ({log_path}) ===")
        if not log_path.is_file():
            self._append_log("No hook log yet — it will be created on the first qBittorrent download.")
            return
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in lines[-60:]:
            self._append_log(line)

    def action_clear_log(self) -> None:
        self.query_one("#log", RichLog).clear()
        self._append_log("Log cleared.")


def main() -> None:
    app = KodiMediaTUI()
    app.run()


if __name__ == "__main__":
    main()
