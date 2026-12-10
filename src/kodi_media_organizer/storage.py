"""High-performance storage & seeding analyzer built for compact (<=500 GB) and external SSDs.

Computes exact unique-inode disk footprint (never double-counting hardlinks!), space saved
by zero-copy linking, per-title seeding age, remaining movie capacity estimates, duplicate
quality releases wasting space, and safe cache pruning.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import linker
from .parser import VIDEO_EXTENSIONS, is_macos_junk, normalize_show_name, parse_movie
from .platform_mac import (
    DEFAULT_LOG_FILE,
    DiskUsage,
    cache_dir,
    disk_usage_info,
    format_bytes,
)

log = logging.getLogger("kodi_media_organizer")

_AVG_1080P_BYTES = 10 * 1024**3   # ~10 GB average 1080p movie
_AVG_4K_BYTES = 45 * 1024**3      # ~45 GB average 4K UHD / remux


@dataclass(frozen=True)
class TitleFootprint:
    title: str
    kind: str           # "Movie" | "TV"
    total_bytes: int    # unique inode bytes for this title
    file_count: int
    age_days: float
    orphans: int
    hardlinked: bool
    duplicate_copies: int = 1


@dataclass
class StorageReport:
    disk: DiskUsage | None
    library_unique_bytes: int = 0
    saved_bytes: int = 0
    total_tracked_files: int = 0
    orphan_files: int = 0
    titles: list[TitleFootprint] = field(default_factory=list)
    duplicates: list[tuple[str, list[str], int]] = field(default_factory=list)  # (title, paths, wasted_bytes)

    @property
    def est_1080p_fit(self) -> int:
        return int(self.disk.free // _AVG_1080P_BYTES) if self.disk else 0

    @property
    def est_4k_fit(self) -> int:
        return int(self.disk.free // _AVG_4K_BYTES) if self.disk else 0

    @property
    def without_hardlinks_bytes(self) -> int:
        return self.library_unique_bytes + self.saved_bytes


def _title_bucket(kind: str, dest_root: Path, dst: Path) -> str:
    try:
        rel = dst.relative_to(dest_root)
        return rel.parts[0] if rel.parts else dst.name
    except ValueError:
        return dst.parent.name


def detect_duplicate_releases(downloads_dir: Path | None) -> list[tuple[str, list[str], int]]:
    """Find multiple downloads in ``downloads_dir`` representing the same Movie or TV Show.

    Common space killer on 256 GB / 500 GB SSDs: downloading a 1080p WEB-DL and later grabbing
    a 2160p REMUX while forgetting to delete the older release.
    """
    if not downloads_dir or not downloads_dir.is_dir():
        return []

    groups: dict[str, list[tuple[str, int]]] = {}
    _skip = {"incomplete", "temp", "tmp", "partial", ".trashes", ".spotlight-v100"}
    _cats = {"movies", "movie", "films", "film", "filme", "tv", "tvshows", "tv shows", "shows", "series", "serial", "seriale", "anime"}

    def _entry_video_size(path: Path) -> int:
        if path.is_file():
            try:
                return path.stat().st_size if path.suffix.lower() in VIDEO_EXTENSIONS else 0
            except OSError:
                return 0
        total = 0
        seen: set[tuple[int, int]] = set()
        stack = [path]
        while stack:
            cur = stack.pop()
            try:
                with os.scandir(cur) as it:
                    for e in it:
                        if e.name.startswith(".") or is_macos_junk(e.name):
                            continue
                        if e.is_dir(follow_symlinks=False):
                            stack.append(Path(e.path))
                        elif e.name.lower().endswith(VIDEO_EXTENSIONS):
                            try:
                                st = e.stat(follow_symlinks=False)
                                key = (st.st_dev, st.st_ino)
                                if key not in seen:
                                    seen.add(key)
                                    total += st.st_size
                            except OSError:
                                pass
            except OSError:
                pass
        return total

    def _canonical_key(name: str) -> str | None:
        mov = parse_movie(name, allow_trailing_year=True)
        if mov:
            return f"{mov[0]} ({mov[1]})"
        show = normalize_show_name(name)
        return show if show and len(show) >= 2 else None

    candidates: list[Path] = []
    try:
        with os.scandir(downloads_dir) as it:
            for e in it:
                if e.name.startswith(".") or is_macos_junk(e.name):
                    continue
                low = e.name.casefold()
                if e.is_dir(follow_symlinks=False) and low in _skip:
                    continue
                if e.is_dir(follow_symlinks=False) and low in _cats:
                    try:
                        with os.scandir(e.path) as sub:
                            for ce in sub:
                                if not ce.name.startswith(".") and not is_macos_junk(ce.name):
                                    candidates.append(Path(ce.path))
                    except OSError:
                        pass
                else:
                    candidates.append(Path(e.path))
    except OSError:
        return []

    for c in candidates:
        key = _canonical_key(c.name)
        if not key:
            continue
        size = _entry_video_size(c)
        if size <= 0:
            continue
        groups.setdefault(key, []).append((c.name, size))

    dups: list[tuple[str, list[str], int]] = []
    for title, entries in groups.items():
        if len(entries) >= 2:
            entries.sort(key=lambda x: -x[1])
            # Wasted bytes = everything except the single largest release.
            wasted = sum(sz for _, sz in entries[1:])
            dups.append((title, [n for n, _ in entries], wasted))
    dups.sort(key=lambda d: -d[2])
    return dups


def analyze_storage(
    kodi_root: Path | None,
    movies_dest: Path | None,
    tv_dest: Path | None,
    downloads_dir: Path | None = None,
) -> StorageReport:
    """Fast single-pass storage & seeding audit across tracked Kodi library links."""
    disk = disk_usage_info(kodi_root) if kodi_root else None
    report = StorageReport(disk=disk)
    if not kodi_root:
        return report

    movie_map = linker.load_mapping(linker.mapping_path(movies_dest, "movies")) if movies_dest else {}
    tv_map = linker.load_mapping(linker.mapping_path(tv_dest, "tv")) if tv_dest else {}

    now = time.time()
    seen_global_inodes: set[tuple[int, int]] = set()
    # title_key -> mutable accumulator
    buckets: dict[tuple[str, str], dict] = {}

    for kind, dest_root, mapping in (("Movie", movies_dest, movie_map), ("TV", tv_dest, tv_map)):
        if not dest_root:
            continue
        for dst_str, src_str in mapping.items():
            report.total_tracked_files += 1
            dst_p = Path(dst_str)
            title = _title_bucket(kind, dest_root, dst_p)
            bkey = (kind, title)
            acc = buckets.setdefault(
                bkey,
                {
                    "bytes": 0,
                    "files": 0,
                    "oldest_mtime": now,
                    "orphans": 0,
                    "hardlinked": False,
                    "inodes": set(),
                },
            )
            acc["files"] += 1

            src_exists = os.path.exists(src_str)
            if not src_exists:
                acc["orphans"] += 1
                report.orphan_files += 1

            try:
                st = os.lstat(dst_str)
            except OSError:
                continue

            is_sym = os.path.islink(dst_str)
            if not is_sym:
                inode = (st.st_dev, st.st_ino)
                if inode not in acc["inodes"]:
                    acc["inodes"].add(inode)
                    acc["bytes"] += st.st_size
                if inode not in seen_global_inodes:
                    seen_global_inodes.add(inode)
                    report.library_unique_bytes += st.st_size
                    if src_exists and st.st_nlink >= 2:
                        report.saved_bytes += st.st_size
                if src_exists and st.st_nlink >= 2:
                    acc["hardlinked"] = True
                if st.st_mtime < acc["oldest_mtime"]:
                    acc["oldest_mtime"] = st.st_mtime

    dups = detect_duplicate_releases(downloads_dir)
    dup_counts = {title: len(names) for title, names, _ in dups}
    report.duplicates = dups

    for (kind, title), acc in buckets.items():
        age_days = max(0.0, (now - acc["oldest_mtime"]) / 86400.0)
        report.titles.append(
            TitleFootprint(
                title=title,
                kind=kind,
                total_bytes=acc["bytes"],
                file_count=acc["files"],
                age_days=age_days,
                orphans=acc["orphans"],
                hardlinked=acc["hardlinked"],
                duplicate_copies=dup_counts.get(title, 1),
            )
        )
    report.titles.sort(key=lambda t: (-t.total_bytes, t.title.casefold()))
    return report


def prune_caches() -> tuple[int, int]:
    """Safely prune expired TVMaze cache entries & rotated backup logs. Returns ``(files_removed, bytes_freed)``."""
    removed = 0
    freed = 0

    # 1. Remove old rotated log backups (.log.1 .. .log.5) while keeping the active log.
    log_path = DEFAULT_LOG_FILE.expanduser()
    if log_path.parent.is_dir():
        for i in range(1, 10):
            rot = log_path.with_name(f"{log_path.name}.{i}")
            if rot.is_file():
                try:
                    sz = rot.stat().st_size
                    rot.unlink()
                    removed += 1
                    freed += sz
                except OSError:
                    pass

    # 2. Remove stray .tmp files in cache_dir.
    cdir = cache_dir()
    if cdir.is_dir():
        try:
            with os.scandir(cdir) as it:
                for entry in it:
                    if entry.name.endswith(".tmp") and entry.is_file(follow_symlinks=False):
                        try:
                            sz = entry.stat().st_size
                            Path(entry.path).unlink()
                            removed += 1
                            freed += sz
                        except OSError:
                            pass
        except OSError:
            pass

    return removed, freed


def format_storage_report_text(report: StorageReport) -> str:
    """Plain-text CLI summary for ``kodi-organize --storage-report``."""
    lines = ["Kodi Media Organizer - Storage & Seeding Audit", "-" * 60]
    if report.disk:
        d = report.disk
        lines.append(
            f"Drive capacity:   {format_bytes(d.used)} used / {format_bytes(d.total)} total "
            f"({format_bytes(d.free)} free, {d.pct_free:.1f}%)"
        )
        lines.append(
            f"Remaining room:   ~{report.est_1080p_fit} x 1080p movies  OR  ~{report.est_4k_fit} x 4K UHD releases"
        )
    lines.append(f"Library footprint:{format_bytes(report.library_unique_bytes)} ({report.total_tracked_files} tracked files)")
    lines.append(
        f"Hardlink savings: {format_bytes(report.saved_bytes)} saved "
        f"(would need {format_bytes(report.without_hardlinks_bytes)} without hardlinks)"
    )
    if report.orphan_files:
        lines.append(f"Orphans pending:  {report.orphan_files} file(s) ready to clean")

    if report.duplicates:
        lines.append("\n[WARN] Duplicate releases detected in Downloads/ (taking double space!):")
        for title, names, wasted in report.duplicates:
            lines.append(f"  - {title}: {len(names)} copies (~{format_bytes(wasted)} reclaimable)")
            for n in names:
                lines.append(f"      * {n}")

    if report.titles:
        lines.append("\nTop space consumers:")
        for t in report.titles[:10]:
            flag = " [ORPHAN]" if t.orphans else (" [DUP]" if t.duplicate_copies > 1 else "")
            lines.append(
                f"  {format_bytes(t.total_bytes):>10}  {t.kind:<5}  {t.age_days:4.0f}d  {t.title}{flag}"
            )
    return "\n".join(lines)
