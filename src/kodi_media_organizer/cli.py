"""Command-line entry point used by qBittorrent's "Run external program on torrent finished".

Example (qBittorrent > Settings > Downloads):

    /path/to/repo/.venv/bin/kodi-organize --content-path "%F" --name "%N" \
        --category "%L" --save-path "%D" --root-path "%R" \
        --kodi-root "/Volumes/MediaDrive/Kodi"
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import tomllib
import traceback
from pathlib import Path
from typing import Any

from . import __version__, linker
from .organizer import OrganizerConfig, Torrent, organize
from .platform_mac import (
    DEFAULT_CONFIG_FILE,
    DEFAULT_LOCK_FILE,
    DEFAULT_LOG_FILE,
    lower_priority,
    notify_macos,
    run_lock,
    setup_logging,
    trigger_kodi_rpc,
    unmounted_volumes,
    volume_fstype,
    volume_root,
    wait_for_settle,
)

log = logging.getLogger("kodi_media_organizer")

ENV_PREFIX = "KODI_ORGANIZER_"
EXIT_OK, EXIT_ERROR, EXIT_USAGE = 0, 1, 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="kodi-organize",
        description="qBittorrent post-download hook: hardlink finished torrents into a Kodi library.",
    )
    q = p.add_argument_group("qBittorrent parameters")
    q.add_argument("--content-path", "--path", "-F", dest="content_path", default="",
                   help='Content path, qBittorrent "%%F" (file for single-file torrents, folder otherwise)')
    q.add_argument("--name", "-N", default="", help='Torrent name, qBittorrent "%%N"')
    q.add_argument("--category", "-L", default="", help='Category, qBittorrent "%%L"')
    q.add_argument("--save-path", "-D", default="", help='Save path, qBittorrent "%%D"')
    q.add_argument("--root-path", "-R", default="", help='Root path, qBittorrent "%%R" (empty for single-file)')

    lib = p.add_argument_group("library")
    lib.add_argument("--kodi-root", help=f"Kodi library root, e.g. /Volumes/MediaDrive/Kodi (env {ENV_PREFIX}KODI_ROOT)")
    lib.add_argument("--movies-dest", help="Movies library folder (default: <kodi-root>/Movies)")
    lib.add_argument("--tv-dest", help="TV library folder (default: <kodi-root>/TV Shows)")
    lib.add_argument("--volume", help="External volume that must be mounted, e.g. /Volumes/MediaDrive "
                                      "(auto-detected from /Volumes/... paths)")
    lib.add_argument("--media-type", choices=("auto", "movie", "tv"), default="auto",
                     help="Override movie/TV detection")

    beh = p.add_argument_group("behaviour")
    beh.add_argument("--dry-run", "-n", action="store_true", help="Log what would happen; touch nothing")
    beh.add_argument("--force", action="store_true", help="Replace existing destination files")
    beh.add_argument("--no-metadata", action="store_true", help="Skip TVMaze episode-title lookup")
    beh.add_argument("--clean-orphans", "--always-clean", dest="clean_orphans", action="store_true",
                     default=None, help="Remove library links whose torrent data was deleted (enabled by default)")
    beh.add_argument("--no-clean-orphans", dest="clean_orphans", action="store_false",
                     help="Skip automatic orphan cleanup after organizing")
    beh.add_argument("--settle-timeout", type=float, default=5.0,
                     help="Seconds to wait for qBittorrent to finish renaming .!qB files (default: 5)")
    beh.add_argument("--kodi-rpc-url", help="Optional Kodi JSON-RPC URL to auto-refresh library (e.g. http://localhost:8080/jsonrpc)")
    beh.add_argument("--notify", action="store_true", default=None, help="Show a macOS notification when finished")

    maint = p.add_argument_group("maintenance")
    maint.add_argument("--cleanup-only", action="store_true",
                       help="Only clean orphaned links and empty folders in the Kodi library")
    maint.add_argument("--rebuild-mappings", action="store_true",
                       help="Rebuild .organizer_links_*.json by matching inodes against --downloads-dir")
    maint.add_argument("--downloads-dir", type=Path,
                       help="Downloads folder used by --rebuild-mappings and --doctor")
    maint.add_argument("--doctor", action="store_true",
                       help="Verify drive mount, APFS hardlink support, config, and print the qBittorrent command")

    misc = p.add_argument_group("logging / misc")
    misc.add_argument("--config", type=Path, help=f"TOML config file (default: {DEFAULT_CONFIG_FILE})")
    misc.add_argument("--log-file", type=Path, help=f"Log file (default: {DEFAULT_LOG_FILE})")
    misc.add_argument("--no-log-file", action="store_true", help="Log to stderr only")
    misc.add_argument("--lock-file", type=Path, help=f"Run-lock file (default: {DEFAULT_LOCK_FILE})")
    misc.add_argument("--verbose", "-v", action="store_true")
    misc.add_argument("--quiet", "-q", action="store_true")
    misc.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def load_config(path: Path | None) -> dict[str, Any]:
    explicit = path is not None or bool(os.environ.get(f"{ENV_PREFIX}CONFIG"))
    path = (path or Path(os.environ.get(f"{ENV_PREFIX}CONFIG", DEFAULT_CONFIG_FILE))).expanduser()
    if not path.is_file():
        if explicit:
            log.warning("Config file not found: %s", path)
        return {}
    with path.open("rb") as f:
        data = tomllib.load(f)
    log.debug("Loaded config %s", path)
    return data


def _pick(cli_value: Any, env_key: str, config: dict[str, Any], config_key: str, default: Any = None) -> Any:
    if cli_value not in (None, ""):
        return cli_value
    env = os.environ.get(ENV_PREFIX + env_key)
    if env:
        return env
    return config.get(config_key, default)


def _clean_arg(value: str) -> str:
    # qBittorrent occasionally passes stray quotes/whitespace (seen on Windows too).
    return (value or "").strip().strip('"').strip("'").strip()


def resolve_content_path(args: argparse.Namespace) -> Path | None:
    content, root, save, name = map(_clean_arg, (args.content_path, args.root_path, args.save_path, args.name))
    if content:
        return Path(content).expanduser()
    if root:
        return Path(root).expanduser()
    if save and name:
        return Path(save).expanduser() / name
    return None


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _run_doctor(
    kodi_root: Path,
    movies_dest: Path,
    tv_dest: Path,
    downloads_dir: Path | None,
    volume: str | None,
    log_file: Path | None,
) -> int:
    ok = True
    print(f"kodi-organize {__version__} — environment check")
    print("-" * 60)
    print(f"Python:      {sys.version.split()[0]} ({sys.executable})")
    print(f"Executable:  {Path(sys.argv[0]).resolve()}")
    print(f"Kodi root:   {kodi_root}")
    print(f"Movies dest: {movies_dest}")
    print(f"TV dest:     {tv_dest}")
    if downloads_dir:
        print(f"Downloads:   {downloads_dir}")
    print(f"Log file:    {log_file or '<stderr only>'}")

    missing = unmounted_volumes([kodi_root, movies_dest, tv_dest, downloads_dir or ""], volume)
    if missing:
        for v in missing:
            print(f"[FAIL] Volume is not mounted: {v}")
        ok = False
    else:
        vol = Path(volume) if volume else volume_root(kodi_root)
        if vol:
            fstype = volume_fstype(vol)
            good_fs = ("ntfs", "refs") if os.name == "nt" else ("apfs", "ext4", "btrfs", "xfs", "zfs")
            if fstype and fstype not in good_fs:
                rec = "NTFS" if os.name == "nt" else "APFS"
                print(f"[WARN] Volume {vol} is formatted as '{fstype}' ({rec} recommended for zero-space hardlinks)")
            else:
                print(f"[OK]   Volume mounted: {vol} ({fstype or 'mounted'})")

    if ok:
        try:
            kodi_root.mkdir(parents=True, exist_ok=True)
            if downloads_dir and downloads_dir.exists():
                if os.stat(downloads_dir).st_dev == os.stat(kodi_root).st_dev:
                    print("[OK]   Downloads and Kodi library are on the same volume (hardlinks will work)")
                else:
                    print("[WARN] Downloads and Kodi library are on DIFFERENT volumes (will fall back to symlinks)")

            probe_a = kodi_root / f".kmo-probe-a-{os.getpid()}"
            probe_b = kodi_root / f".kmo-probe-b-{os.getpid()}"
            probe_a.write_bytes(b"ok")
            try:
                os.link(probe_a, probe_b)
                same = os.stat(probe_a).st_ino == os.stat(probe_b).st_ino
                print(f"[OK]   Hardlink probe succeeded (shared inode: {same})")
            except OSError as exc:
                print(f"[WARN] Hardlink probe failed ({exc}); hook will fall back to symlinks")
            finally:
                probe_b.unlink(missing_ok=True)
                probe_a.unlink(missing_ok=True)
        except OSError as exc:
            print(f"[FAIL] Cannot write to {kodi_root}: {exc}")
            ok = False

    exe_name = "kodi-organize.exe" if os.name == "nt" else "kodi-organize"
    venv_bin = Path(sys.executable).parent / exe_name
    exe = venv_bin if venv_bin.exists() else Path(sys.argv[0]).resolve()
    exe_str = f'"{exe}"' if " " in str(exe) else str(exe)
    print("\nqBittorrent command (Settings -> Downloads -> Run on torrent finished):")
    print(
        f'  {exe_str} --content-path "%F" --name "%N" --category "%L" '
        f'--save-path "%D" --root-path "%R" --kodi-root "{kodi_root}"'
    )
    return EXIT_OK if ok else EXIT_ERROR


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    log_file = None if args.no_log_file else (args.log_file or Path(os.environ.get(f"{ENV_PREFIX}LOG_FILE", DEFAULT_LOG_FILE)))
    setup_logging(log_file, verbose=args.verbose, quiet=args.quiet)

    log.info("=" * 70)
    log.info("kodi-organize %s started%s", __version__, " (DRY RUN)" if args.dry_run else "")
    for label, value in (("Torrent", args.name), ("Category", args.category), ("Content path", args.content_path),
                         ("Save path", args.save_path), ("Root path", args.root_path)):
        if value:
            log.info("%s: %s", label, value)

    try:
        return _run(args, log_file)
    except Exception as exc:  # never let qBittorrent see a raw traceback with no log
        log.error("Unhandled error: %s\n%s", exc, traceback.format_exc())
        return EXIT_ERROR


def _run(args: argparse.Namespace, log_file: Path | None) -> int:
    config = load_config(args.config)

    kodi_root = _pick(args.kodi_root, "KODI_ROOT", config, "kodi_root")
    if not kodi_root:
        log.error("No Kodi library root configured. Pass --kodi-root, set %sKODI_ROOT, "
                  "or add kodi_root to %s", ENV_PREFIX, DEFAULT_CONFIG_FILE)
        return EXIT_USAGE
    kodi_root = Path(kodi_root).expanduser()
    movies_dest = Path(_pick(args.movies_dest, "MOVIES_DEST", config, "movies_dest", kodi_root / "Movies")).expanduser()
    tv_dest = Path(_pick(args.tv_dest, "TV_DEST", config, "tv_dest", kodi_root / "TV Shows")).expanduser()
    volume = _pick(args.volume, "VOLUME", config, "volume")
    downloads_dir_raw = _pick(str(args.downloads_dir) if args.downloads_dir else "", "DOWNLOADS_DIR", config, "downloads_dir")
    downloads_dir = Path(downloads_dir_raw).expanduser() if downloads_dir_raw else None

    if args.doctor:
        return _run_doctor(kodi_root, movies_dest, tv_dest, downloads_dir, volume, log_file)

    content_path = resolve_content_path(args)

    # 1. External drive mounted?
    missing = unmounted_volumes([kodi_root, movies_dest, tv_dest, content_path or "", downloads_dir or ""], volume)
    if missing:
        for v in missing:
            log.warning("Volume %s is not mounted - skipping this run. "
                        "Reconnect the drive and re-run (or 'Force recheck' in qBittorrent).", v)
        return EXIT_OK

    lock_file = args.lock_file or Path(os.environ.get(f"{ENV_PREFIX}LOCK_FILE", DEFAULT_LOCK_FILE))
    kodi_rpc_url = _pick(args.kodi_rpc_url, "KODI_RPC_URL", config, "kodi_rpc_url", "")
    kodi_rpc_user = _pick(None, "KODI_RPC_USER", config, "kodi_rpc_user", "")
    kodi_rpc_password = _pick(None, "KODI_RPC_PASSWORD", config, "kodi_rpc_password", "")

    # Maintenance mode: --cleanup-only
    if args.cleanup_only:
        lower_priority()
        with run_lock(lock_file) as acquired:
            if not acquired:
                log.error("Timed out waiting for another organizer run; skipping.")
                return EXIT_ERROR
            removed = linker.clean_orphans(movies_dest, "movies", dry_run=args.dry_run)
            removed += linker.clean_orphans(tv_dest, "tv", dry_run=args.dry_run)
            log.info("Orphan cleanup: %d link(s) removed", removed)
        if not args.dry_run and kodi_rpc_url and removed > 0:
            trigger_kodi_rpc(kodi_rpc_url, clean=True, user=kodi_rpc_user, password=kodi_rpc_password)
        return EXIT_OK

    # Maintenance mode: --rebuild-mappings
    if args.rebuild_mappings:
        if not downloads_dir:
            log.error("--rebuild-mappings requires --downloads-dir (or downloads_dir in config).")
            return EXIT_USAGE
        with run_lock(lock_file) as acquired:
            if not acquired:
                return EXIT_ERROR
            ms, mf = linker.rebuild_mappings(downloads_dir, movies_dest, "movies")
            ts, tf = linker.rebuild_mappings(downloads_dir, tv_dest, "tv")
            log.info("Rebuilt mappings: movies %d/%d matched, tv %d/%d matched", mf, ms, tf, ts)
        return EXIT_OK

    # 2. Something to process?
    if content_path is None:
        log.warning("No content path given (expected --content-path \"%%F\"); nothing to do.")
        return EXIT_OK

    # Wait briefly if qBittorrent is still finalizing .!qB renames on the external SSD.
    wait_for_settle(content_path, timeout=args.settle_timeout)

    if not content_path.exists():
        log.warning("Content path does not exist: %s; nothing to do.", content_path)
        return EXIT_OK
    for dest in (movies_dest, tv_dest):
        if _is_within(dest, content_path):
            log.error("Library folder %s is inside the torrent content path %s; refusing to run.", dest, content_path)
            return EXIT_USAGE

    cfg = OrganizerConfig(
        movies_dest=movies_dest,
        tv_dest=tv_dest,
        force=args.force,
        dry_run=args.dry_run,
        fetch_metadata=not args.no_metadata and bool(config.get("fetch_metadata", True)),
        show_overrides=config.get("show_name_overrides", {}),
    )
    torrent = Torrent(content_path=content_path, name=_clean_arg(args.name), category=_clean_arg(args.category))
    # Orphan cleanup is ON by default so deleted torrents never leave stale links behind.
    clean = args.clean_orphans if args.clean_orphans is not None else bool(config.get("clean_orphans", True))
    notify = args.notify if args.notify is not None else bool(config.get("notify", False))

    lower_priority()
    removed = 0
    with run_lock(lock_file) as acquired:
        if not acquired:
            log.error("Timed out waiting for another organizer run; skipping.")
            return EXIT_ERROR

        report = organize(torrent, cfg, media_type=args.media_type)

        if clean:
            removed = linker.clean_orphans(movies_dest, "movies", dry_run=args.dry_run)
            removed += linker.clean_orphans(tv_dest, "tv", dry_run=args.dry_run)
            log.info("Orphan cleanup: %d link(s) removed", removed)

    linked_count = sum(1 for o in report.outcomes if o.changed)
    if not args.dry_run and kodi_rpc_url and (linked_count > 0 or removed > 0):
        trigger_kodi_rpc(
            kodi_rpc_url,
            scan=linked_count > 0,
            clean=removed > 0,
            user=kodi_rpc_user,
            password=kodi_rpc_password,
        )

    if notify and not args.dry_run:
        msg = f"{torrent.display_name}: {linked_count} linked"
        if removed:
            msg += f", {removed} old link(s) cleaned"
        notify_macos("Kodi Media Organizer", msg)

    log.info("Finished: %s", report.summary())
    return EXIT_ERROR if report.errors else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
