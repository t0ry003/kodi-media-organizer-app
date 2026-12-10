"""Linking: POSIX hardlinks first, ``os.symlink`` fallback on ``EXDEV``.

On a single APFS volume ``os.link`` makes a second directory entry for the same
inode. qBittorrent keeps seeding the original path, Kodi reads the new one, and
no extra disk space is used. If source and destination end up on different
volumes (``EXDEV``) or the filesystem cannot hardlink (exFAT/SMB), an absolute
symlink is created instead.
"""

from __future__ import annotations

import errno
import json
import logging
import os
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from .parser import MEDIA_EXTENSIONS, is_macos_junk
from .platform_mac import unmounted_volumes, volume_root

log = logging.getLogger("kodi_media_organizer")

# Errors that mean "hardlinks are impossible here" -> fall back to a symlink.
_FALLBACK_ERRNOS = {errno.EXDEV, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EMLINK}
# Windows equivalents: INVALID_FUNCTION (exFAT), NOT_SAME_DEVICE, NOT_SUPPORTED, TOO_MANY_LINKS.
_FALLBACK_WINERRORS = {1, 17, 50, 1142}


class LinkStatus(StrEnum):
    HARDLINKED = "hardlinked"
    SYMLINKED = "symlinked"
    REPLACED = "replaced"
    ALREADY_LINKED = "already-linked"
    SKIPPED_EXISTS = "skipped-exists"
    DRY_RUN = "dry-run"
    ERROR = "error"


@dataclass(frozen=True)
class LinkOutcome:
    status: LinkStatus
    src: Path
    dst: Path
    method: str = ""  # "hardlink" | "symlink" | ""
    message: str = ""

    @property
    def changed(self) -> bool:
        return self.status in (LinkStatus.HARDLINKED, LinkStatus.SYMLINKED, LinkStatus.REPLACED)


def _same_file(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _make_link(src: Path, dst: Path) -> str:
    """Create ``dst`` -> ``src``. Returns the method used."""
    try:
        os.link(src, dst)
        return "hardlink"
    except OSError as exc:
        winerror = getattr(exc, "winerror", None)
        if exc.errno not in _FALLBACK_ERRNOS and winerror not in _FALLBACK_WINERRORS:
            raise
        log.warning("Hardlink not possible (%s: %s); falling back to symlink: %s",
                    errno.errorcode.get(exc.errno, winerror or exc.errno), exc.strerror, dst)
        os.symlink(src, dst)
        return "symlink"


def link_file(src: os.PathLike | str, dst: os.PathLike | str, *, force: bool = False,
              dry_run: bool = False) -> LinkOutcome:
    """Link ``src`` to ``dst`` and never overwrite an existing file unless ``force`` is set."""
    src = Path(os.path.abspath(src))
    dst = Path(os.path.abspath(dst))

    if not src.is_file():
        return LinkOutcome(LinkStatus.ERROR, src, dst, message="source is not a regular file")

    exists = os.path.lexists(dst)
    if exists and _same_file(src, dst):
        return LinkOutcome(LinkStatus.ALREADY_LINKED, src, dst)
    if exists and dst.is_dir() and not dst.is_symlink():
        return LinkOutcome(LinkStatus.ERROR, src, dst, message="destination is a directory")
    if exists and not force:
        return LinkOutcome(LinkStatus.SKIPPED_EXISTS, src, dst,
                           message="a different file already exists (use --force to replace)")
    if dry_run:
        return LinkOutcome(LinkStatus.DRY_RUN, src, dst, method="hardlink",
                           message="would replace" if exists else "would link")

    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not exists:
            try:
                method = _make_link(src, dst)
            except FileExistsError:
                # Raced with another process; re-evaluate without clobbering.
                if _same_file(src, dst):
                    return LinkOutcome(LinkStatus.ALREADY_LINKED, src, dst)
                return LinkOutcome(LinkStatus.SKIPPED_EXISTS, src, dst, message="appeared concurrently")
            status = LinkStatus.HARDLINKED if method == "hardlink" else LinkStatus.SYMLINKED
            return LinkOutcome(status, src, dst, method=method)

        # --force: build the link beside the target, then atomically swap it in.
        tmp = dst.with_name(f".{dst.name}.kmo-{os.getpid()}.tmp")
        if os.path.lexists(tmp):
            tmp.unlink()
        method = _make_link(src, tmp)
        try:
            os.replace(tmp, dst)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise
        return LinkOutcome(LinkStatus.REPLACED, src, dst, method=method)
    except OSError as exc:
        return LinkOutcome(LinkStatus.ERROR, src, dst, message=str(exc))


# ---------------------------------------------------------------------------
# dst -> src mapping (same format as the Windows .organizer_links_*.json files)
# ---------------------------------------------------------------------------
def mapping_path(dest_root: Path, kind: str) -> Path:
    return Path(dest_root) / f".organizer_links_{kind}.json"


def mapping_backup_path(path: Path) -> Path:
    return Path(path).with_name(Path(path).name + ".bak")


def load_mapping(path: Path) -> dict[str, str]:
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as exc:
        log.warning("Mapping %s could not be read (%s); trying backup.", path, exc)

    bak = mapping_backup_path(path)
    if bak.is_file():
        try:
            data = json.loads(bak.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                log.warning("Recovered %d tracked link(s) from backup %s", len(data), bak)
                return data
        except (OSError, ValueError):
            pass
    return {}


def _atomic_write_text(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def save_mapping(path: Path, mapping: dict[str, str]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Preserve the previous valid mapping as .bak before replacing (guards USB-C power loss).
    if path.is_file():
        try:
            prev_text = path.read_text(encoding="utf-8")
            if isinstance(json.loads(prev_text), dict):
                _atomic_write_text(mapping_backup_path(path), prev_text)
        except (OSError, ValueError):
            pass
    payload = json.dumps(mapping, indent=2, ensure_ascii=False)
    _atomic_write_text(path, payload)


def record_links(dest_root: Path, kind: str, outcomes: list[LinkOutcome]) -> None:
    pairs = {str(o.dst): str(o.src) for o in outcomes if o.changed or o.status is LinkStatus.ALREADY_LINKED}
    if not pairs:
        return
    dest_root = Path(dest_root)
    path = mapping_path(dest_root, kind)
    mapping = load_mapping(path)

    # If a source file was previously linked at a different Kodi path (e.g. before
    # TVMaze titles were fetched or before an override was added), migrate cleanly.
    new_src_to_dst = {src: dst for dst, src in pairs.items()}
    for old_dst, old_src in list(mapping.items()):
        new_dst = new_src_to_dst.get(old_src)
        if new_dst and old_dst != new_dst:
            if os.path.lexists(old_dst):
                try:
                    os.unlink(old_dst)
                    log.info("Migrated old link: removed %s", old_dst)
                    _prune_empty_dirs(Path(old_dst).parent, dest_root)
                except OSError as exc:
                    log.warning("Could not remove superseded link %s: %s", old_dst, exc)
            mapping.pop(old_dst, None)

    mapping.update(pairs)
    try:
        save_mapping(path, mapping)
    except OSError as exc:
        log.warning("Could not update mapping %s: %s", path, exc)


_MASS_WIPE_THRESHOLD = 5


def clean_orphans(
    dest_root: Path,
    kind: str,
    *,
    dry_run: bool = False,
    force_clean: bool = False,
) -> int:
    """Remove library links whose torrent source was deleted, broken symlinks, and empty folders.

    Regular unmapped files are never touched, so manually added media is safe.
    Includes external-SSD disconnect safeguards: refuses to clean if a source volume is
    unmounted or if 100% of >=5 tracked sources vanish simultaneously (unless ``force_clean``).
    """
    dest_root = Path(dest_root)
    if unmounted_volumes([dest_root]) or not dest_root.exists():
        return 0
    path = mapping_path(dest_root, kind)
    mapping = load_mapping(path)
    removed = 0
    mapping_changed = False

    # Guard 1: Check whether any source volume referenced in the mapping is offline.
    offline_src_vols = set(unmounted_volumes(list(mapping.values())))
    if offline_src_vols:
        for v in sorted(offline_src_vols):
            log.warning(
                "Source volume %s is unmounted; skipping orphan cleanup for links pointing to it.", v
            )

    # Guard 2: Mass-wipe circuit-breaker against transient USB-C NVMe enclosure disconnects.
    if not force_clean and len(mapping) >= _MASS_WIPE_THRESHOLD:
        any_present = any(os.path.exists(src) for src in mapping.values())
        if not any_present:
            log.warning(
                "Safety circuit-breaker: ALL %d tracked source file(s) for '%s' appear missing "
                "(possible external SSD sleep/disconnect). Refusing to wipe library; re-run with "
                "--force-clean if you genuinely deleted every torrent.",
                len(mapping),
                kind,
            )
            return 0

    # 1. Check tracked links against their torrent sources.
    for dst, src in list(mapping.items()):
        src_vol = volume_root(src)
        if src_vol and src_vol in offline_src_vols:
            continue
        if os.path.exists(src):
            if not os.path.lexists(dst):
                mapping.pop(dst)
                mapping_changed = True
                if not dry_run:
                    _prune_empty_dirs(Path(dst).parent, dest_root)
            continue
        if os.path.lexists(dst):
            log.info("%sRemoving orphan (source gone): %s", "[dry-run] " if dry_run else "", dst)
            if not dry_run:
                try:
                    os.unlink(dst)
                except OSError as exc:
                    log.warning("Could not remove %s: %s", dst, exc)
                    continue
                _prune_empty_dirs(Path(dst).parent, dest_root)
            removed += 1
        mapping.pop(dst)
        mapping_changed = True

    # 2. Remove broken symlinks anywhere in dest_root (e.g. EXDEV fallback links whose source vanished),
    #    skipping symlinks pointing onto an offline external volume.
    for root, _dirs, names in os.walk(dest_root):
        for name in names:
            fpath = Path(root, name)
            if fpath.is_symlink() and not fpath.exists():
                try:
                    raw_target = os.readlink(fpath)
                    if os.name == "nt" and raw_target.startswith("\\\\?\\"):
                        raw_target = raw_target[4:]
                    if unmounted_volumes([raw_target]):
                        continue
                except OSError:
                    pass
                log.info("%sRemoving broken symlink: %s", "[dry-run] " if dry_run else "", fpath)
                if not dry_run:
                    try:
                        fpath.unlink()
                    except OSError as exc:
                        log.warning("Could not remove broken symlink %s: %s", fpath, exc)
                        continue
                removed += 1

    # 3. Sweep empty directories (ignoring .DS_Store / ._* Finder litter).
    _sweep_empty_dirs(dest_root, dry_run=dry_run)

    if not dry_run and mapping_changed and (path.exists() or mapping_backup_path(path).exists()):
        save_mapping(path, mapping)
    return removed


def rebuild_mappings(source_dir: Path, dest_root: Path, kind: str) -> tuple[int, int]:
    """Rebuild ``.organizer_links_<kind>.json`` by matching inodes and symlink targets."""
    source_dir = Path(source_dir)
    dest_root = Path(dest_root)
    inode_to_src: dict[tuple[int, int], str] = {}
    if source_dir.exists():
        for root, dirs, names in os.walk(source_dir):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in names:
                if is_macos_junk(name) or not name.lower().endswith(MEDIA_EXTENSIONS):
                    continue
                p = Path(root, name)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                inode_to_src.setdefault((st.st_dev, st.st_ino), os.path.abspath(p))

    mapping: dict[str, str] = {}
    scanned = 0
    if dest_root.exists():
        for root, dirs, names in os.walk(dest_root):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in names:
                if is_macos_junk(name) or not name.lower().endswith(MEDIA_EXTENSIONS):
                    continue
                dst = Path(root, name)
                scanned += 1
                if dst.is_symlink():
                    raw_target = os.readlink(dst)
                    if os.name == "nt" and raw_target.startswith("\\\\?\\"):
                        raw_target = raw_target[4:]
                    target = os.path.abspath(raw_target)
                    if os.path.exists(target):
                        mapping[os.path.abspath(dst)] = target
                    continue
                try:
                    st = os.stat(dst)
                except OSError:
                    continue
                src = inode_to_src.get((st.st_dev, st.st_ino))
                if src:
                    mapping[os.path.abspath(dst)] = src

    save_mapping(mapping_path(dest_root, kind), mapping)
    return scanned, len(mapping)


def _is_only_macos_junk(directory: Path) -> bool:
    try:
        entries = list(directory.iterdir())
    except OSError:
        return False
    return all(not p.is_dir() and is_macos_junk(p.name) for p in entries)


def _prune_empty_dirs(start: Path, stop: Path) -> None:
    if not stop.exists():
        return
    stop_res = stop.resolve()
    current = start
    while current.exists() and current.resolve() != stop_res and stop_res in current.resolve().parents:
        try:
            if _is_only_macos_junk(current):
                for p in list(current.iterdir()):
                    p.unlink(missing_ok=True)
                current.rmdir()
            else:
                break
        except OSError:
            break
        current = current.parent


def _sweep_empty_dirs(dest_root: Path, *, dry_run: bool = False) -> None:
    stop_res = dest_root.resolve()
    for root, _dirs, _names in os.walk(dest_root, topdown=False):
        current = Path(root)
        if current.resolve() == stop_res:
            continue
        if _is_only_macos_junk(current):
            log.debug("%sRemoving empty folder: %s", "[dry-run] " if dry_run else "", current)
            if not dry_run:
                try:
                    for p in list(current.iterdir()):
                        p.unlink(missing_ok=True)
                    current.rmdir()
                except OSError:
                    pass
