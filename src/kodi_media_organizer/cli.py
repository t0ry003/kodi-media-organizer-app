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

from . import __version__, linker, storage
from .organizer import OrganizerConfig, Torrent, organize, scan_downloads_folder, simulate_self_test
from .platform_mac import (
    DEFAULT_CONFIG_FILE,
    DEFAULT_LOCK_FILE,
    DEFAULT_LOG_FILE,
    disk_usage_info,
    enqueue_pending,
    format_bytes,
    install_launchagent,
    launchagent_plist_path,
    load_pending,
    lower_priority,
    notify_macos,
    run_lock,
    save_pending,
    setup_logging,
    trigger_kodi_rpc,
    uninstall_launchagent,
    unmounted_volumes,
    volume_fstype,
    volume_root,
    wait_for_settle,
    write_deluge_hook,
    write_transmission_hook,
)

log = logging.getLogger("kodi_media_organizer")

ENV_PREFIX = "KODI_ORGANIZER_"
EXIT_OK, EXIT_ERROR, EXIT_USAGE = 0, 1, 2
_LOW_DISK_BYTES = 50 * 1024**3  # warn below 50 GB free (4K remuxes are 50-90 GB)
_LOW_DISK_PCT = 5.0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="kodi-organize",
        description="qBittorrent post-download hook: hardlink finished torrents into a Kodi library.",
    )
    q = p.add_argument_group("torrent client parameters (Transmission, qBittorrent, Deluge)")
    q.add_argument("--content-path", "--path", "-F", dest="content_path", default="",
                   help='Content path, qBittorrent "%%F" (file for single-file torrents, folder otherwise)')
    q.add_argument("--name", "-N", default="", help='Torrent name, qBittorrent "%%N" (auto-read from TR_TORRENT_NAME)')
    q.add_argument("--category", "-L", default="", help='Category/label, qBittorrent "%%L" (auto-read from TR_TORRENT_LABELS)')
    q.add_argument("--save-path", "-D", default="", help='Save path, qBittorrent "%%D" (auto-read from TR_TORRENT_DIR)')
    q.add_argument("--root-path", "-R", default="", help='Root path, qBittorrent "%%R" (empty for single-file)')
    q.add_argument("--deluge-args", nargs=3, metavar=("ID", "NAME", "SAVE_PATH"),
                   help="Deluge Execute plugin arguments: torrent_id torrent_name save_path")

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
    beh.add_argument("--force-clean", action="store_true",
                     help="Override the 100%%-missing external-SSD safety guard during orphan cleanup")
    beh.add_argument("--settle-timeout", type=float, default=5.0,
                     help="Seconds to wait for client to finish renaming .!qB / .part files (default: 5)")
    beh.add_argument("--kodi-rpc-url", help="Optional Kodi JSON-RPC URL to auto-refresh library (e.g. http://localhost:8080/jsonrpc)")
    beh.add_argument("--notify", action="store_true", default=None, help="Show a macOS notification when finished")

    maint = p.add_argument_group("maintenance & macOS integration")
    maint.add_argument("--sync-all", action="store_true",
                       help="Drain pending queue, scan --downloads-dir, organize everything, and clean orphans")
    maint.add_argument("--cleanup-only", action="store_true",
                       help="Only clean orphaned links and empty folders in the Kodi library")
    maint.add_argument("--rebuild-mappings", action="store_true",
                       help="Rebuild .organizer_links_*.json by matching inodes against --downloads-dir")
    maint.add_argument("--downloads-dir", type=Path,
                       help="Downloads folder used by --sync-all, --rebuild-mappings, and --doctor")
    maint.add_argument("--write-hooks", action="store_true",
                       help="Generate executable Transmission and Deluge completion hook scripts")
    maint.add_argument("--install-launchagent", action="store_true",
                       help="Install macOS LaunchAgent (auto-syncs on external SSD mount & Downloads changes)")
    maint.add_argument("--uninstall-launchagent", action="store_true",
                       help="Remove the macOS auto-sync LaunchAgent")
    maint.add_argument("--doctor", action="store_true",
                       help="Verify drive mount, SSD free space, hardlink support, and print client hook commands")
    maint.add_argument("--storage-report", action="store_true",
                       help="Audit SSD free space, hardlink savings, top space consumers & duplicate releases")
    maint.add_argument("--self-test", action="store_true",
                       help="Run a safe, zero-footprint live hardlink, parsing & orphan-cleanup self-test on your drive")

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


def resolve_torrent_args(args: argparse.Namespace) -> tuple[Path | None, str, str, str]:
    """Resolve ``(content_path, name, category, client_source)`` across qBittorrent, Transmission, and Deluge."""
    if getattr(args, "deluge_args", None):
        _tid, d_name, d_save = map(_clean_arg, args.deluge_args)
        cp = (Path(d_save).expanduser() / d_name) if (d_save and d_name) else None
        return cp, d_name, _clean_arg(args.category), "deluge"

    content, root, save, name, category = map(
        _clean_arg, (args.content_path, args.root_path, args.save_path, args.name, args.category)
    )
    if content:
        return Path(content).expanduser(), name, category, "cli"
    if root:
        return Path(root).expanduser(), name, category, "cli"
    if save and name:
        return Path(save).expanduser() / name, name, category, "cli"

    # Transmission sets TR_TORRENT_DIR, TR_TORRENT_NAME, TR_TORRENT_LABELS in the environment.
    tr_dir = _clean_arg(os.environ.get("TR_TORRENT_DIR", ""))
    tr_name = _clean_arg(os.environ.get("TR_TORRENT_NAME", ""))
    tr_labels = _clean_arg(os.environ.get("TR_TORRENT_LABELS", ""))
    if tr_dir and tr_name:
        return Path(tr_dir).expanduser() / tr_name, name or tr_name, category or tr_labels, "transmission"

    return None, name, category, "cli"


def resolve_content_path(args: argparse.Namespace) -> Path | None:
    cp, _name, _cat, _src = resolve_torrent_args(args)
    return cp


def _current_executable() -> Path:
    exe_name = "kodi-organize.exe" if os.name == "nt" else "kodi-organize"
    local_bin = Path.home() / ".local" / "bin" / exe_name
    if local_bin.exists() and (os.name == "nt" or os.access(local_bin, os.X_OK)):
        return local_bin
    venv_bin = Path(sys.executable).parent / exe_name
    if venv_bin.exists():
        return venv_bin
    return Path(sys.argv[0]).resolve()


def _check_disk_space(kodi_root: Path) -> None:
    usage = disk_usage_info(kodi_root)
    if usage is None:
        return
    if usage.free < _LOW_DISK_BYTES or usage.pct_free < _LOW_DISK_PCT:
        log.warning(
            "Low SSD space on %s: only %s free (%.1f%% of %s). "
            "Large 4K FileList remuxes may fail to download.",
            kodi_root,
            format_bytes(usage.free),
            usage.pct_free,
            format_bytes(usage.total),
        )


def _drain_pending_queue(cfg: OrganizerConfig, *, exclude: Path | None = None) -> tuple[int, int]:
    """Process any torrents queued while the external SSD was disconnected."""
    pending = load_pending()
    if not pending:
        return 0, 0
    remaining: list[dict[str, str]] = []
    linked = 0
    errors = 0
    exclude_abs = os.path.abspath(exclude) if exclude else None
    log.info("Draining %d pending torrent(s) queued while SSD was offline...", len(pending))
    for item in pending:
        cp = Path(item["content_path"]).expanduser()
        if exclude_abs and os.path.abspath(cp) == exclude_abs:
            continue  # being processed in the current run
        if unmounted_volumes([cp]):
            remaining.append(item)
            continue
        if not cp.exists():
            log.info("Pending torrent no longer exists (dropping): %s", cp)
            continue
        t = Torrent(content_path=cp, name=item.get("name", ""), category=item.get("category", ""))
        rep = organize(t, cfg, media_type=item.get("media_type", "auto"))
        linked += sum(1 for o in rep.outcomes if o.changed)
        errors += len(rep.errors)
        if rep.errors:
            remaining.append(item)
    if not cfg.dry_run:
        save_pending(remaining)
    return linked, errors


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
    print(f"kodi-organize {__version__} - environment check")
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
        usage = disk_usage_info(kodi_root)
        if usage is not None:
            level = "WARN" if (usage.free < _LOW_DISK_BYTES or usage.pct_free < _LOW_DISK_PCT) else "OK"
            print(
                f"[{level:<4}] SSD space: {format_bytes(usage.free)} free / "
                f"{format_bytes(usage.total)} total ({usage.pct_free:.1f}% free)"
            )
        pending_count = len(load_pending())
        if pending_count:
            print(f"[INFO] Pending catch-up queue: {pending_count} torrent(s) waiting for next sync")
        if sys.platform == "darwin":
            plist = launchagent_plist_path()
            if plist.exists():
                print(f"[OK]   macOS LaunchAgent installed: {plist}")
            else:
                print("[INFO] macOS auto-sync LaunchAgent not installed (optional: kodi-organize --install-launchagent)")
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

    exe = _current_executable()
    exe_str = f'"{exe}"' if " " in str(exe) else str(exe)
    if os.name != "nt":
        tr_hook = write_transmission_hook(exe, kodi_root)
        dl_hook = write_deluge_hook(exe, kodi_root)
        print("\nTransmission (macOS native - Settings -> Transfers -> Management -> Call script):")
        print(f"  {tr_hook}")
        print("\nDeluge (Execute plugin -> Torrent Complete):")
        print(f"  {dl_hook}")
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

    if args.uninstall_launchagent:
        existed = uninstall_launchagent()
        msg = "Removed macOS auto-sync LaunchAgent." if existed else "macOS auto-sync LaunchAgent was not installed."
        log.info(msg)
        print(msg)
        return EXIT_OK

    if args.write_hooks:
        exe = _current_executable()
        tr_hook = write_transmission_hook(exe, kodi_root)
        dl_hook = write_deluge_hook(exe, kodi_root)
        print(f"Transmission hook: {tr_hook}")
        print(f"Deluge hook:       {dl_hook}")
        return EXIT_OK

    if args.install_launchagent:
        if sys.platform != "darwin":
            log.error("--install-launchagent is only supported on macOS.")
            return EXIT_USAGE
        exe = _current_executable()
        plist, loaded = install_launchagent(exe, kodi_root, downloads_dir)
        log.info("Installed macOS LaunchAgent: %s (loaded=%s)", plist, loaded)
        print(f"Installed LaunchAgent: {plist} ({'loaded' if loaded else 'written'})")
        print("It will automatically run --sync-all whenever your external SSD mounts or Downloads changes.")
        return EXIT_OK

    if args.doctor:
        return _run_doctor(kodi_root, movies_dest, tv_dest, downloads_dir, volume, log_file)

    if args.storage_report:
        rep = storage.analyze_storage(kodi_root, movies_dest, tv_dest, downloads_dir)
        print(storage.format_storage_report_text(rep))
        return EXIT_OK

    if args.self_test:
        if unmounted_volumes([kodi_root], volume):
            print(f"[FAIL] Volume for {kodi_root} is not mounted.")
            return EXIT_ERROR
        kodi_root.mkdir(parents=True, exist_ok=True)
        ok, lines = simulate_self_test(kodi_root)
        for line in lines:
            print(line)
        return EXIT_OK if ok else EXIT_ERROR

    content_path, torrent_name, torrent_category, client_src = resolve_torrent_args(args)
    if client_src in ("transmission", "deluge"):
        log.info("Detected %s hook: name=%s category=%s path=%s",
                 client_src.capitalize(), torrent_name, torrent_category or "<none>", content_path)

    # 1. External drive mounted?
    missing = unmounted_volumes([kodi_root, movies_dest, tv_dest, content_path or "", downloads_dir or ""], volume)
    if missing:
        for v in missing:
            log.warning("Volume %s is not mounted - skipping this run. "
                        "Reconnect the drive and re-run (or plug it back in with LaunchAgent).", v)
        if content_path is not None and not args.dry_run:
            queued = enqueue_pending(
                content_path,
                name=torrent_name,
                category=torrent_category,
                media_type=args.media_type,
            )
            log.info("Queued '%s' for automatic catch-up when the drive reconnects (%d pending).",
                     torrent_name or content_path.name, queued)
        return EXIT_OK

    _check_disk_space(kodi_root)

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
            removed = linker.clean_orphans(movies_dest, "movies", dry_run=args.dry_run, force_clean=args.force_clean)
            removed += linker.clean_orphans(tv_dest, "tv", dry_run=args.dry_run, force_clean=args.force_clean)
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

    cfg = OrganizerConfig(
        movies_dest=movies_dest,
        tv_dest=tv_dest,
        force=args.force,
        dry_run=args.dry_run,
        fetch_metadata=not args.no_metadata and bool(config.get("fetch_metadata", True)),
        show_overrides=config.get("show_name_overrides", {}),
    )
    # Orphan cleanup is ON by default so deleted torrents never leave stale links behind.
    clean = args.clean_orphans if args.clean_orphans is not None else bool(config.get("clean_orphans", True))
    notify = args.notify if args.notify is not None else bool(config.get("notify", False))

    # Maintenance / catch-up mode: --sync-all
    if args.sync_all:
        if not downloads_dir:
            log.error("--sync-all requires --downloads-dir (or downloads_dir in config).")
            return EXIT_USAGE
        lower_priority()
        total_linked = 0
        total_errors = 0
        removed = 0
        with run_lock(lock_file) as acquired:
            if not acquired:
                log.error("Timed out waiting for another organizer run; skipping.")
                return EXIT_ERROR
            p_linked, p_errors = _drain_pending_queue(cfg)
            s_linked, s_errors = scan_downloads_folder(downloads_dir, cfg)
            total_linked = p_linked + s_linked
            total_errors = p_errors + s_errors
            if clean:
                removed = linker.clean_orphans(movies_dest, "movies", dry_run=args.dry_run, force_clean=args.force_clean)
                removed += linker.clean_orphans(tv_dest, "tv", dry_run=args.dry_run, force_clean=args.force_clean)
                log.info("Orphan cleanup: %d link(s) removed", removed)
        if not args.dry_run and kodi_rpc_url and (total_linked > 0 or removed > 0):
            trigger_kodi_rpc(
                kodi_rpc_url,
                scan=total_linked > 0,
                clean=removed > 0,
                user=kodi_rpc_user,
                password=kodi_rpc_password,
            )
        if notify and not args.dry_run and (total_linked > 0 or removed > 0):
            notify_macos("Kodi Media Organizer", f"Sync complete: {total_linked} linked, {removed} cleaned")
        log.info("Sync-all finished: linked=%d, errors=%d, removed=%d", total_linked, total_errors, removed)
        return EXIT_ERROR if total_errors else EXIT_OK

    # 2. Something to process?
    if content_path is None:
        log.warning("No content path given (expected --content-path \"%%F\" or Transmission TR_TORRENT_* env); nothing to do.")
        return EXIT_OK

    # Wait briefly if client is still finalizing .!qB / .part renames on the external SSD.
    wait_for_settle(content_path, timeout=args.settle_timeout)

    if not content_path.exists():
        log.warning("Content path does not exist: %s; nothing to do.", content_path)
        return EXIT_OK
    for dest in (movies_dest, tv_dest):
        if _is_within(dest, content_path):
            log.error("Library folder %s is inside the torrent content path %s; refusing to run.", dest, content_path)
            return EXIT_USAGE

    torrent = Torrent(content_path=content_path, name=torrent_name, category=torrent_category)

    lower_priority()
    removed = 0
    pending_linked = 0
    with run_lock(lock_file) as acquired:
        if not acquired:
            log.error("Timed out waiting for another organizer run; skipping.")
            return EXIT_ERROR

        pending_linked, _pending_errors = _drain_pending_queue(cfg, exclude=content_path)
        report = organize(torrent, cfg, media_type=args.media_type)

        if clean:
            removed = linker.clean_orphans(movies_dest, "movies", dry_run=args.dry_run, force_clean=args.force_clean)
            removed += linker.clean_orphans(tv_dest, "tv", dry_run=args.dry_run, force_clean=args.force_clean)
            log.info("Orphan cleanup: %d link(s) removed", removed)

    linked_count = pending_linked + sum(1 for o in report.outcomes if o.changed)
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
