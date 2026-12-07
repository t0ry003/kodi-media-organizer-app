"""macOS specifics: external-volume mount checks, rotating log file, single-run lock."""

from __future__ import annotations

import base64
import fcntl
import json
import logging
import logging.handlers
import os
import re
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

log = logging.getLogger("kodi_media_organizer")

DEFAULT_LOG_FILE = Path("~/Library/Logs/kodi-media-organizer.log")
DEFAULT_LOCK_FILE = Path("~/Library/Caches/kodi-media-organizer/hook.lock")
DEFAULT_CONFIG_FILE = Path("~/.config/kodi-media-organizer/config.toml")


def volume_root(path: os.PathLike | str) -> Path | None:
    """``/Volumes/MediaDrive/Kodi/Movies`` -> ``/Volumes/MediaDrive``; ``None`` if not on /Volumes."""
    parts = Path(os.path.abspath(path)).parts
    if len(parts) >= 3 and parts[0] == "/" and parts[1] == "Volumes":
        return Path("/", "Volumes", parts[2])
    return None


def unmounted_volumes(paths: list[os.PathLike | str], explicit: os.PathLike | str | None = None) -> list[Path]:
    """Return the volumes (explicit + any ``/Volumes/<X>`` prefix of ``paths``) that are not mounted.

    ``os.path.ismount`` is used rather than ``exists`` because macOS can leave a
    stale empty ``/Volumes/<X>`` directory behind after an unclean eject, and
    writing into it would quietly fill the internal disk.
    """
    volumes: list[Path] = []
    if explicit:
        volumes.append(Path(explicit))
    for p in paths:
        if p and (v := volume_root(p)) and v not in volumes:
            volumes.append(v)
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

    Uses ``fcntl.flock`` so the lock is released by the kernel when the
    process dies, which means a crash never leaves a stale lock behind.
    Yields ``False`` if the lock could not be acquired within ``timeout``.
    """
    lock_file = lock_file.expanduser()
    lock_file.parent.mkdir(parents=True, exist_ok=True)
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


def lower_priority() -> None:
    """Background-friendly niceness so Kodi playback is never starved (Windows did BELOW_NORMAL)."""
    try:
        os.nice(10)
    except OSError:
        pass


def _has_incomplete_qbit_files(path: Path) -> bool:
    if path.is_file():
        return path.name.endswith(".!qB")
    if not path.is_dir():
        return False
    for _root, _dirs, names in os.walk(path):
        if any(n.endswith(".!qB") for n in names):
            return True
    return False


def wait_for_settle(content_path: Path, timeout: float = 5.0, poll: float = 0.25) -> bool:
    """Wait briefly for qBittorrent to finish renaming ``.!qB`` files or flushing to APFS.

    Returns immediately (0 ms) when the path already exists and has no ``.!qB`` files.
    """
    if content_path.exists() and not _has_incomplete_qbit_files(content_path):
        return True
    if timeout <= 0:
        return content_path.exists()

    deadline = time.monotonic() + timeout
    log.debug("Waiting up to %.1fs for %s to settle...", timeout, content_path)
    while time.monotonic() < deadline:
        time.sleep(min(poll, max(0.0, deadline - time.monotonic())))
        if content_path.exists() and not _has_incomplete_qbit_files(content_path):
            log.debug("Path settled: %s", content_path)
            return True
    return content_path.exists()


def volume_fstype(volume: Path) -> str | None:
    """Return the filesystem type (e.g. ``apfs``, ``exfat``) of a mounted volume on macOS."""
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
    """Post a non-blocking macOS notification banner (best-effort, never raises)."""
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
