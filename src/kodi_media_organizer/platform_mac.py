"""Cross-platform OS helpers (macOS APFS & Windows NTFS): mounts, rotating logs, run lock, priority."""

from __future__ import annotations

import base64
import json
import logging
import logging.handlers
import os
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if os.name != "nt":
    import fcntl
else:
    fcntl = None  # type: ignore[assignment]

log = logging.getLogger("kodi_media_organizer")


def _default_paths() -> tuple[Path, Path, Path]:
    if os.name == "nt":
        local_app = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        roaming_app = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        return (
            local_app / "kodi-media-organizer" / "logs" / "kodi-media-organizer.log",
            local_app / "kodi-media-organizer" / "hook.lock",
            roaming_app / "kodi-media-organizer" / "config.toml",
        )
    if sys.platform == "darwin":
        return (
            Path("~/Library/Logs/kodi-media-organizer.log"),
            Path("~/Library/Caches/kodi-media-organizer/hook.lock"),
            Path("~/.config/kodi-media-organizer/config.toml"),
        )
    return (
        Path("~/.local/state/kodi-media-organizer/kodi-media-organizer.log"),
        Path("~/.cache/kodi-media-organizer/hook.lock"),
        Path("~/.config/kodi-media-organizer/config.toml"),
    )


DEFAULT_LOG_FILE, DEFAULT_LOCK_FILE, DEFAULT_CONFIG_FILE = _default_paths()


def cache_dir() -> Path:
    """OS-appropriate cache directory (resolved dynamically so HOME/LOCALAPPDATA overrides work)."""
    if os.name == "nt":
        local_app = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return local_app / "kodi-media-organizer" / "cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "kodi-media-organizer"
    return Path.home() / ".cache" / "kodi-media-organizer"


def config_dir() -> Path:
    if os.name == "nt":
        roaming = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        return roaming / "kodi-media-organizer"
    return Path.home() / ".config" / "kodi-media-organizer"


@dataclass(frozen=True)
class DiskUsage:
    total: int
    used: int
    free: int

    @property
    def pct_free(self) -> float:
        return (self.free / self.total * 100.0) if self.total > 0 else 0.0

    @property
    def pct_used(self) -> float:
        return (self.used / self.total * 100.0) if self.total > 0 else 0.0


def format_bytes(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{num_bytes} B"


def disk_usage_info(path: os.PathLike | str) -> DiskUsage | None:
    """Return total/used/free bytes for the filesystem containing ``path`` (or its nearest existing ancestor)."""
    p = Path(path).expanduser()
    while not p.exists():
        if p.parent == p:
            return None
        p = p.parent
    try:
        u = shutil.disk_usage(p)
        return DiskUsage(total=u.total, used=u.used, free=u.free)
    except OSError:
        return None


# ---------------------------------------------------------------------------
# Pending catch-up queue (for downloads finished while the external SSD was unplugged)
# ---------------------------------------------------------------------------
def pending_queue_path() -> Path:
    return cache_dir() / "pending_queue.json"


def load_pending(path: Path | None = None) -> list[dict[str, str]]:
    qpath = path or pending_queue_path()
    try:
        data = json.loads(qpath.read_text(encoding="utf-8"))
        return [item for item in data if isinstance(item, dict) and item.get("content_path")] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save_pending(items: list[dict[str, str]], path: Path | None = None) -> None:
    qpath = path or pending_queue_path()
    if not items:
        qpath.unlink(missing_ok=True)
        return
    qpath.parent.mkdir(parents=True, exist_ok=True)
    tmp = qpath.with_name(qpath.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, qpath)


def enqueue_pending(
    content_path: os.PathLike | str,
    *,
    name: str = "",
    category: str = "",
    media_type: str = "auto",
    path: Path | None = None,
) -> int:
    """Record a torrent to organize automatically once the external SSD is reconnected."""
    qpath = path or pending_queue_path()
    items = load_pending(qpath)
    cp_str = str(content_path)
    for item in items:
        if item.get("content_path") == cp_str:
            return len(items)
    items.append({
        "content_path": cp_str,
        "name": name,
        "category": category,
        "media_type": media_type,
        "queued_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    })
    save_pending(items, qpath)
    return len(items)


def platform_label() -> str:
    if sys.platform == "darwin":
        return "macOS APFS"
    if os.name == "nt":
        return "Windows NTFS"
    return "Linux"


def volume_root(path: os.PathLike | str) -> Path | None:
    """Return the external volume root: ``/Volumes/<Drive>`` on macOS, ``D:\\`` on Windows."""
    raw = str(path)
    if os.name == "nt":
        drive, _ = os.path.splitdrive(os.path.abspath(raw))
        return Path(drive + "\\") if drive else None
    parts = Path(os.path.abspath(raw)).parts
    if len(parts) >= 3 and parts[0] == "/" and parts[1] == "Volumes":
        return Path("/", "Volumes", parts[2])
    return None


def unmounted_volumes(paths: list[os.PathLike | str], explicit: os.PathLike | str | None = None) -> list[Path]:
    """Return any required volumes that are currently not mounted / not connected.

    On macOS, ``os.path.ismount`` catches stale empty ``/Volumes/<X>`` folders left after
    an unclean eject. On Windows, ``os.path.exists`` checks that the drive letter is online.
    """
    volumes: list[Path] = []
    if explicit:
        volumes.append(Path(explicit))
    for p in paths:
        if p and (v := volume_root(p)) and v not in volumes:
            volumes.append(v)
    if os.name == "nt":
        return [v for v in volumes if not os.path.exists(v)]
    return [v for v in volumes if not os.path.ismount(v)]


def setup_logging(log_file: Path | None, *, verbose: bool = False, quiet: bool = False) -> Path | None:
    logger = logging.getLogger("kodi_media_organizer")
    logger.setLevel(logging.DEBUG)
    for h in list(logger.handlers):
        logger.removeHandler(h)
        h.close()
    logger.propagate = False

    fmt = logging.Formatter("%(asctime)s [%(levelname)s] [pid %(process)d] %(message)s", "%Y-%m-%d %H:%M:%S")
    stream = logging.StreamHandler(sys.stderr)
    stream.setLevel(logging.WARNING if quiet else (logging.DEBUG if verbose else logging.INFO))
    stream.setFormatter(fmt)
    logger.addHandler(stream)

    if log_file is None:
        return None
    log_file = log_file.expanduser()
    try:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=5, encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(fmt)
        logger.addHandler(fh)
        return log_file
    except OSError as exc:
        logger.warning("File logging disabled (%s): %s", log_file, exc)
        return None


@contextmanager
def run_lock(lock_file: Path, timeout: float = 1800, poll: float = 2.0) -> Iterator[bool]:
    """Serialize concurrent hook runs (qBittorrent may finish several torrents at once).

    Uses ``fcntl.flock`` on POSIX and atomic exclusive lock files with stale expiry on Windows.
    """
    lock_file = lock_file.expanduser()
    lock_file.parent.mkdir(parents=True, exist_ok=True)

    if fcntl is not None:
        fd = os.open(lock_file, os.O_RDWR | os.O_CREAT, 0o644)
        acquired = False
        try:
            deadline = time.monotonic() + timeout
            announced = False
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    acquired = True
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        break
                    if not announced:
                        log.info("Another organizer run is active; waiting for it to finish.")
                        announced = True
                    time.sleep(poll)
            if acquired:
                os.ftruncate(fd, 0)
                os.write(fd, str(os.getpid()).encode())
            yield acquired
        finally:
            if acquired:
                fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        return

    # Windows exclusive-create lock with abandoned-lock recovery
    deadline = time.monotonic() + timeout
    announced = False
    acquired = False
    try:
        while True:
            try:
                if lock_file.exists() and (time.time() - lock_file.stat().st_mtime > timeout):
                    lock_file.unlink(missing_ok=True)
                fd = os.open(lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode("ascii"))
                os.close(fd)
                acquired = True
                break
            except FileExistsError:
                if time.monotonic() >= deadline:
                    break
                if not announced:
                    log.info("Another organizer run is active; waiting for it to finish.")
                    announced = True
                time.sleep(poll)
        yield acquired
    finally:
        if acquired:
            lock_file.unlink(missing_ok=True)


def lower_priority() -> None:
    """Background-friendly priority so Kodi playback is never starved."""
    if os.name == "nt":
        try:
            import ctypes

            proc = ctypes.windll.kernel32.GetCurrentProcess()
            ctypes.windll.kernel32.SetPriorityClass(proc, 0x4000)  # BELOW_NORMAL_PRIORITY_CLASS
        except Exception:
            pass
        return
    try:
        os.nice(10)
    except OSError:
        pass


_INCOMPLETE_SUFFIXES = (".!qB", ".part", ".!ut")


def _has_incomplete_download_files(path: Path) -> bool:
    if path.is_file():
        return path.name.endswith(_INCOMPLETE_SUFFIXES)
    if not path.is_dir():
        return False
    for _root, _dirs, names in os.walk(path):
        if any(n.endswith(_INCOMPLETE_SUFFIXES) for n in names):
            return True
    return False


def wait_for_settle(content_path: Path, timeout: float = 5.0, poll: float = 0.25) -> bool:
    """Wait briefly for qBittorrent/Transmission to finish renaming ``.!qB`` / ``.part`` files.

    Returns immediately (0 ms) when the path already exists and has no incomplete suffixes.
    """
    if content_path.exists() and not _has_incomplete_download_files(content_path):
        return True
    if timeout <= 0:
        return content_path.exists()

    deadline = time.monotonic() + timeout
    log.debug("Waiting up to %.1fs for %s to settle...", timeout, content_path)
    while time.monotonic() < deadline:
        time.sleep(min(poll, max(0.0, deadline - time.monotonic())))
        if content_path.exists() and not _has_incomplete_download_files(content_path):
            log.debug("Path settled: %s", content_path)
            return True
    return content_path.exists()


def volume_fstype(volume: Path) -> str | None:
    """Return the filesystem type (e.g. ``apfs``, ``ntfs``, ``exfat``) of a mounted volume."""
    if os.name == "nt":
        try:
            import ctypes

            root_str = str(volume)
            if not root_str.endswith("\\"):
                root_str += "\\"
            fs_buf = ctypes.create_unicode_buffer(261)
            ok = ctypes.windll.kernel32.GetVolumeInformationW(
                root_str, None, 0, None, None, None, fs_buf, len(fs_buf)
            )
            return fs_buf.value.strip().lower() if ok and fs_buf.value else None
        except Exception:
            return None
    try:
        out = subprocess.run(["mount"], capture_output=True, text=True, check=False, timeout=5).stdout
    except OSError:
        return None
    target = os.path.abspath(volume)
    pattern = re.compile(r" on " + re.escape(target) + r" \(([^,\)]+)")
    for line in out.splitlines():
        m = pattern.search(line)
        if m:
            return m.group(1).strip().lower()
    return None


def notify_macos(title: str, message: str) -> None:
    """Post a non-blocking desktop notification banner (macOS native; silent no-op elsewhere)."""
    if sys.platform != "darwin":
        return
    esc_title = title.replace("\\", "\\\\").replace('"', '\\"')
    esc_msg = message.replace("\\", "\\\\").replace('"', '\\"')
    try:
        subprocess.run(
            ["osascript", "-e", f'display notification "{esc_msg}" with title "{esc_title}"'],
            capture_output=True,
            check=False,
            timeout=5,
        )
    except OSError:
        pass


notify_desktop = notify_macos


def trigger_kodi_rpc(
    url: str,
    *,
    scan: bool = False,
    clean: bool = False,
    user: str = "",
    password: str = "",
    timeout: float = 3.0,
) -> None:
    """Trigger Kodi VideoLibrary.Scan and/or VideoLibrary.Clean via JSON-RPC (best-effort)."""
    if not url or (not scan and not clean):
        return
    headers = {"Content-Type": "application/json", "User-Agent": "kodi-media-organizer/2.0"}
    if user or password:
        token = base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
        headers["Authorization"] = f"Basic {token}"

    methods: list[str] = []
    if scan:
        methods.append("VideoLibrary.Scan")
    if clean:
        methods.append("VideoLibrary.Clean")

    for method in methods:
        payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method}).encode("utf-8")
        req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                log.info("Triggered Kodi RPC %s (HTTP %s)", method, resp.status)
        except Exception as exc:
            log.warning("Could not reach Kodi RPC %s (%s): %s", method, url, exc)


# ---------------------------------------------------------------------------
# macOS / cross-client hook script generators (Transmission, Deluge, launchd)
# ---------------------------------------------------------------------------
LAUNCHAGENT_LABEL = "com.kodi-media-organizer.sync"


def _make_executable(path: Path) -> None:
    if os.name != "nt":
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _sh_quote(value: str) -> str:
    return "'" + value.replace("'", "'\"'\"'") + "'"


def write_transmission_hook(
    exe: Path,
    kodi_root: Path,
    script_path: Path | None = None,
) -> Path:
    """Write an executable Transmission completion script (macOS / Linux).

    Transmission invokes this file directly with ``TR_TORRENT_DIR``, ``TR_TORRENT_NAME``,
    and ``TR_TORRENT_LABELS`` set in the environment.
    """
    target = (script_path or (config_dir() / "transmission-done.sh")).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    body = (
        "#!/bin/sh\n"
        "# Auto-generated by kodi-media-organizer for Transmission\n"
        "# Select this file in Transmission -> Settings -> Transfers -> Management ->\n"
        "# 'Call script when torrent completes'\n"
        f"exec {_sh_quote(str(exe))} --kodi-root {_sh_quote(str(kodi_root))}\n"
    )
    target.write_text(body, encoding="utf-8")
    _make_executable(target)
    return target


def write_deluge_hook(
    exe: Path,
    kodi_root: Path,
    script_path: Path | None = None,
) -> Path:
    """Write an executable Deluge Execute-plugin completion script (``$1=id $2=name $3=dir``)."""
    target = (script_path or (config_dir() / "deluge-done.sh")).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    body = (
        "#!/bin/sh\n"
        "# Auto-generated by kodi-media-organizer for Deluge (Execute plugin -> Torrent Complete)\n"
        f"exec {_sh_quote(str(exe))} --deluge-args \"$1\" \"$2\" \"$3\" --kodi-root {_sh_quote(str(kodi_root))}\n"
    )
    target.write_text(body, encoding="utf-8")
    _make_executable(target)
    return target


def launchagent_plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LAUNCHAGENT_LABEL}.plist"


def build_launchagent_plist(
    exe: Path,
    kodi_root: Path,
    downloads_dir: Path | None = None,
) -> dict[str, Any]:
    """Build a macOS LaunchAgent plist with ``StartOnMount`` + ``WatchPaths``.

    Automatically runs ``kodi-organize --sync-all`` whenever:
    - The external M.2 NVMe SSD is plugged in / remounted (``StartOnMount``)
    - Any torrent client finishes writing into ``downloads_dir`` (``WatchPaths``)
    """
    args = [str(exe), "--sync-all", "--kodi-root", str(kodi_root)]
    if downloads_dir:
        args.extend(["--downloads-dir", str(downloads_dir)])
    plist: dict[str, Any] = {
        "Label": LAUNCHAGENT_LABEL,
        "ProgramArguments": args,
        "StartOnMount": True,
        "ThrottleInterval": 15,
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "Nice": 10,
    }
    if downloads_dir:
        plist["WatchPaths"] = [str(downloads_dir)]
    return plist


def install_launchagent(
    exe: Path,
    kodi_root: Path,
    downloads_dir: Path | None = None,
    *,
    plist_path: Path | None = None,
    load: bool = True,
) -> tuple[Path, bool]:
    """Write (and optionally ``launchctl bootstrap``) the macOS auto-sync LaunchAgent."""
    target = (plist_path or launchagent_plist_path()).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    plist = build_launchagent_plist(exe, kodi_root, downloads_dir)
    with target.open("wb") as f:
        plistlib.dump(plist, f)

    loaded = False
    if load and sys.platform == "darwin":
        domain = f"gui/{os.getuid()}"
        subprocess.run(
            ["launchctl", "bootout", domain, str(target)],
            capture_output=True,
            check=False,
            timeout=5,
        )
        res = subprocess.run(
            ["launchctl", "bootstrap", domain, str(target)],
            capture_output=True,
            check=False,
            timeout=5,
        )
        loaded = res.returncode == 0
    return target, loaded


def uninstall_launchagent(*, plist_path: Path | None = None, unload: bool = True) -> bool:
    target = (plist_path or launchagent_plist_path()).expanduser()
    existed = target.exists()
    if unload and sys.platform == "darwin" and existed:
        domain = f"gui/{os.getuid()}"
        subprocess.run(
            ["launchctl", "bootout", domain, str(target)],
            capture_output=True,
            check=False,
            timeout=5,
        )
    target.unlink(missing_ok=True)
    return existed
