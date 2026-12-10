"""Turns one finished torrent into Kodi-named hardlinks."""

from __future__ import annotations

import logging
import os
import re
import shutil
import time
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from . import linker, metadata
from .linker import LinkOutcome, LinkStatus
from .parser import (
    MEDIA_EXTENSIONS,
    SUBTITLE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    EpisodeInfo,
    clean_filename,
    is_archive,
    is_extra_file,
    is_extras_dir,
    is_macos_junk,
    is_sample,
    looks_like_tv,
    normalize_show_name,
    parse_episode,
    parse_movie,
    parse_season_from_folder,
    strip_media_extension,
    subtitle_suffix,
    _REGEX_NXNN,
    _REGEX_SE_STRICT,
)

log = logging.getLogger("kodi_media_organizer")

MOVIE = "movie"
TV = "tv"

_TV_CATEGORY = re.compile(r"tv|show|series|seriale?|episode|anime", re.IGNORECASE)
_MOVIE_CATEGORY = re.compile(r"movie|filme?", re.IGNORECASE)
_STACK_PART = re.compile(r"[\s._-](?:cd|disc|disk|part|pt)[\s._-]?([1-9])(?!\d)", re.IGNORECASE)

_CATEGORY_FOLDERS = {
    "movies": MOVIE,
    "movie": MOVIE,
    "films": MOVIE,
    "film": MOVIE,
    "filme": MOVIE,
    "tv": TV,
    "tvshows": TV,
    "tv shows": TV,
    "shows": TV,
    "series": TV,
    "serial": TV,
    "seriale": TV,
    "anime": TV,
}
_SKIP_TOP_FOLDERS = {"incomplete", "temp", "tmp", "partial", ".trashes", ".spotlight-v100"}


@dataclass
class OrganizerConfig:
    movies_dest: Path
    tv_dest: Path
    force: bool = False
    dry_run: bool = False
    fetch_metadata: bool = True
    show_overrides: Mapping[str, str] = field(default_factory=dict)
    # Injection point for tests / alternative metadata sources.
    episode_lookup: Callable[[str], Mapping[tuple[int, int], str]] | None = None


@dataclass
class Torrent:
    content_path: Path
    name: str = ""
    category: str = ""

    @property
    def display_name(self) -> str:
        return self.name or self.content_path.name


@dataclass
class Report:
    media_type: str
    outcomes: list[LinkOutcome] = field(default_factory=list)
    skipped: list[tuple[Path, str]] = field(default_factory=list)
    has_archives: bool = False

    @property
    def errors(self) -> list[LinkOutcome]:
        return [o for o in self.outcomes if o.status is LinkStatus.ERROR]

    def summary(self) -> str:
        counts = Counter(o.status.value for o in self.outcomes)
        parts = [f"{k}={v}" for k, v in sorted(counts.items())]
        parts.append(f"ignored={len(self.skipped)}")
        if self.has_archives:
            parts.append("packed-archives=yes")
        return ", ".join(parts)


def _safe_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return -1


def _contains_archives(content_path: Path) -> bool:
    if content_path.is_file():
        return is_archive(content_path.name)
    if not content_path.is_dir():
        return False
    for _root, dirs, names in os.walk(content_path):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        if any(is_archive(n) for n in names):
            return True
    return False


def _is_bdmv_stream(path: Path, root: Path) -> bool:
    if path.suffix.lower() != ".m2ts":
        return False
    parents = [p.name.casefold() for p in _ancestors_within(path, root)]
    return len(parents) >= 2 and parents[0] == "stream" and parents[1] == "bdmv"


def _filter_bdmv_streams(
    files: list[Path], root: Path
) -> tuple[list[Path], list[tuple[Path, str]]]:
    """For full Blu-ray BDMV/STREAM rips, keep only the largest .m2ts main feature."""
    bdmv = [f for f in files if _is_bdmv_stream(f, root)]
    if len(bdmv) <= 1:
        return files, []
    main_stream = max(bdmv, key=lambda p: (_safe_size(p), p.name))
    kept: list[Path] = []
    skipped: list[tuple[Path, str]] = []
    for f in files:
        if f in bdmv and f != main_stream:
            skipped.append((f, "BDMV secondary stream"))
        else:
            kept.append(f)
    log.info("Blu-ray BDMV detected: selected main feature %s (skipped %d secondary stream(s))",
             main_stream.name, len(skipped))
    return kept, skipped


# ---------------------------------------------------------------------------
# File discovery
# ---------------------------------------------------------------------------
def _file_filter_reason(name: str) -> str | None:
    if is_macos_junk(name):
        return "macOS metadata file"
    if not name.lower().endswith(MEDIA_EXTENSIONS):
        return "not a media file"
    if is_sample(name):
        return "sample"
    if is_extra_file(name):
        return "extra"
    return None


def collect_files(content_path: Path) -> tuple[list[Path], list[tuple[Path, str]]]:
    """Return ``(media_files, ignored)`` for a torrent content path using fast ``os.scandir``."""
    files: list[Path] = []
    ignored: list[tuple[Path, str]] = []
    if content_path.is_file():
        reason = _file_filter_reason(content_path.name)
        (ignored.append((content_path, reason)) if reason else files.append(content_path))
        return files, ignored

    def _walk(directory: Path) -> None:
        try:
            with os.scandir(directory) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            return
        subdirs: list[Path] = []
        for entry in entries:
            name = entry.name
            path = Path(entry.path)
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if is_dir:
                if name.startswith("."):
                    ignored.append((path, "hidden directory"))
                elif is_extras_dir(name):
                    ignored.append((path, "extras/sample directory"))
                else:
                    subdirs.append(path)
            else:
                reason = _file_filter_reason(name)
                if reason == "not a media file":
                    continue  # .nfo, .txt, .jpg ... silently ignored
                if reason:
                    ignored.append((path, reason))
                else:
                    files.append(path)
        for sd in subdirs:
            _walk(sd)

    _walk(content_path)
    return files, ignored


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------
def classify(torrent: Torrent, files: list[Path]) -> str:
    """Movie vs TV: category first, then name patterns, defaulting to movie."""
    category = torrent.category.strip()
    if category:
        if _TV_CATEGORY.search(category):
            return TV
        if _MOVIE_CATEGORY.search(category):
            return MOVIE
    if looks_like_tv(torrent.display_name):
        return TV
    videos = [f for f in files if f.name.lower().endswith(VIDEO_EXTENSIONS)]
    if videos and any(_REGEX_SE_STRICT.search(f.name) or _REGEX_NXNN.search(f.name) for f in videos):
        return TV
    if videos and any(
        parse_season_from_folder(parent.name) is not None
        for f in videos
        for parent in _ancestors_within(f, torrent.content_path)
    ):
        return TV
    return MOVIE


def _ancestors_within(path: Path, root: Path) -> list[Path]:
    """Parent directories of ``path`` up to and including ``root`` (nearest first)."""
    result = []
    if path == root:
        return result
    for parent in path.parents:
        result.append(parent)
        if parent == root:
            break
    else:
        return []
    return result


# ---------------------------------------------------------------------------
# Destination planning
# ---------------------------------------------------------------------------
def plan_movie(path: Path, torrent: Torrent, cfg: OrganizerConfig, stacked: bool) -> Path | None:
    ident = parse_movie(path.name)  # original: filename first
    if not ident:
        for parent in _ancestors_within(path, torrent.content_path):  # original: then folder
            ident = parse_movie(parent.name, allow_trailing_year=True)
            if ident:
                break
    if not ident and torrent.name:
        ident = parse_movie(strip_media_extension(torrent.name), allow_trailing_year=True)
    if not ident:
        return None

    title, year = ident
    base = f"{title} ({year})"
    ext = path.suffix.lower()
    suffix = ""
    if stacked and ext in VIDEO_EXTENSIONS:
        m = _STACK_PART.search(path.stem)
        if m:
            suffix = f"-cd{m.group(1)}"
    if ext in SUBTITLE_EXTENSIONS:
        suffix = subtitle_suffix(path.name)
    return cfg.movies_dest / base / f"{base}{suffix}{ext}"


def _episode_for(path: Path, torrent: Torrent) -> EpisodeInfo | None:
    ep = parse_episode(path.name)
    if ep:
        return ep
    # e.g. "Subs/Show.S01E02/2_English.srt" - strict patterns first for folders.
    ancestors = _ancestors_within(path, torrent.content_path)
    default_season: int | None = None
    for parent in ancestors:
        m = _REGEX_SE_STRICT.search(parent.name) or _REGEX_NXNN.search(parent.name)
        if m:
            return parse_episode(m.group(0))
        if default_season is None:
            default_season = parse_season_from_folder(parent.name)
    if default_season is None and torrent.name:
        default_season = parse_season_from_folder(torrent.name)
    season = default_season if default_season is not None else 1

    # Mini-series / episode-only fallback ("Chernobyl.Part.1.mkv", "Season 2/Ep03.mkv").
    ep = parse_episode(path.name, allow_ep_only=True, default_season=season)
    if ep:
        return ep
    # Subtitle inside a mini-series episode folder ("Subs/Part.1/English.srt").
    if path.suffix.lower() in SUBTITLE_EXTENSIONS and ancestors:
        for parent in ancestors:
            if parent.name.casefold() in ("subs", "subtitles"):
                continue
            ep = parse_episode(parent.name, allow_ep_only=True, default_season=season)
            if ep:
                return ep
    return None


def show_name_for(torrent: Torrent, path: Path) -> str:
    for candidate in (torrent.name, torrent.content_path.name, path.name):
        name = normalize_show_name(strip_media_extension(candidate or ""))
        if name:
            return name
    return ""


def plan_episode(path: Path, torrent: Torrent, cfg: OrganizerConfig, show: str,
                 episode_map: Mapping[tuple[int, int], str]) -> Path | None:
    ep = _episode_for(path, torrent)
    if not ep or not show:
        return None
    ext = path.suffix.lower()
    titles = [episode_map.get((ep.season, e)) for e in ep.episodes]
    name = f"{show} - {ep.tag}"
    if titles and all(titles):
        name += " - " + clean_filename(" & ".join(titles))  # type: ignore[arg-type]
    if ext in SUBTITLE_EXTENSIONS:
        name += subtitle_suffix(path.name)
    return cfg.tv_dest / show / f"Season {ep.season:02d}" / f"{name}{ext}"


# ---------------------------------------------------------------------------
# Main entry
# ---------------------------------------------------------------------------
def organize(torrent: Torrent, cfg: OrganizerConfig, media_type: str = "auto") -> Report:
    files, ignored = collect_files(torrent.content_path)
    for path, reason in ignored:
        log.debug("Ignoring %s (%s)", path, reason)

    files, bdmv_skipped = _filter_bdmv_streams(files, torrent.content_path)
    ignored.extend(bdmv_skipped)

    kind = media_type if media_type in (MOVIE, TV) else classify(torrent, files)
    report = Report(media_type=kind, skipped=list(ignored))
    log.info("Detected media type: %s (%d media file(s))", kind.upper(), len(files))

    if not files and _contains_archives(torrent.content_path):
        report.has_archives = True
        log.warning(
            "Torrent '%s' contains compressed archives (.rar/.zip) and no playable video files. "
            "Extract it (or enable qBittorrent/external unpack) so Kodi can play it.",
            torrent.display_name,
        )

    plans: list[tuple[Path, Path]] = []
    if kind == MOVIE:
        video_count = sum(1 for f in files if f.suffix.lower() in VIDEO_EXTENSIONS)
        for f in files:
            dst = plan_movie(f, torrent, cfg, stacked=video_count > 1)
            if dst is None:
                log.warning("Could not find 'Title (Year)' for: %s", f.name)
                report.skipped.append((f, "no title/year"))
            else:
                plans.append((f, dst))
        dest_root, map_kind = cfg.movies_dest, "movies"
    else:
        show = show_name_for(torrent, files[0] if files else torrent.content_path)
        episode_map: Mapping[tuple[int, int], str] = {}
        if show and files:
            if cfg.episode_lookup is not None:
                episode_map = cfg.episode_lookup(show)
            elif cfg.fetch_metadata:
                episode_map = metadata.get_show_episodes(show, overrides=cfg.show_overrides)
        log.info("Show: %s", show or "<unknown>")
        for f in files:
            dst = plan_episode(f, torrent, cfg, show, episode_map)
            if dst is None:
                log.warning("No season/episode found for: %s", f.name)
                report.skipped.append((f, "no SxxEyy"))
            else:
                plans.append((f, dst))
        dest_root, map_kind = cfg.tv_dest, "tv"

    # Resolve collisions inside the torrent by preferring the largest file by size
    # (main feature over bonus clip; full subtitle track over tiny stub).
    grouped: dict[Path, list[Path]] = {}
    for src, dst in plans:
        grouped.setdefault(dst, []).append(src)

    for dst, candidates in grouped.items():
        if len(candidates) > 1:
            candidates.sort(key=lambda p: (-_safe_size(p), str(p)))
        winner = candidates[0]
        for loser in candidates[1:]:
            if loser == winner:
                continue
            log.warning(
                "Name collision inside torrent, skipping smaller %s (%d B; kept %s, %d B)",
                loser.name,
                max(0, _safe_size(loser)),
                winner.name,
                max(0, _safe_size(winner)),
            )
            report.skipped.append((loser, "collision"))
        outcome = linker.link_file(winner, dst, force=cfg.force, dry_run=cfg.dry_run)
        report.outcomes.append(outcome)
        _log_outcome(outcome)

    if not cfg.dry_run:
        linker.record_links(dest_root, map_kind, report.outcomes)
    return report


def scan_downloads_folder(downloads_dir: Path, cfg: OrganizerConfig) -> tuple[int, int]:
    """Organize every torrent in ``downloads_dir`` (supports flat or Movies/TV/Filme/Seriale subfolders)."""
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


def simulate_self_test(kodi_root: Path) -> tuple[bool, list[str]]:
    """Run a zero-footprint live end-to-end self-test on ``kodi_root``'s drive.

    Creates a temporary hidden sandbox folder inside ``kodi_root``, runs Movie + RO subtitle
    linking, TV multi-episode linking, inode verification, and orphan cleanup, then removes
    the sandbox completely so zero test files remain.
    """
    t0 = time.perf_counter()
    lines: list[str] = []
    sandbox = Path(kodi_root) / f".kmo-selftest-{os.getpid()}"
    ok = True
    try:
        dl = sandbox / "Downloads"
        movies = sandbox / "Kodi" / "Movies"
        tv = sandbox / "Kodi" / "TV Shows"
        (dl / "Dune.Part.Two.2024.2160p.WEB-DL-PlayWEB" / "Subs").mkdir(parents=True, exist_ok=True)
        (dl / "Severance.S02.2160p.ATVP-PlayWEB").mkdir(parents=True, exist_ok=True)

        m_src = dl / "Dune.Part.Two.2024.2160p.WEB-DL-PlayWEB" / "Dune.Part.Two.2024.2160p.mkv"
        s_src = dl / "Dune.Part.Two.2024.2160p.WEB-DL-PlayWEB" / "Subs" / "Romana.srt"
        t_src = dl / "Severance.S02.2160p.ATVP-PlayWEB" / "Severance.S02E01E02.2160p.mkv"
        m_src.write_bytes(b"kmo-selftest-movie")
        s_src.write_text("1\n00:00:01,000 --> 00:00:02,000\nTest\n", encoding="utf-8")
        t_src.write_bytes(b"kmo-selftest-tv")

        cfg = OrganizerConfig(movies_dest=movies, tv_dest=tv, fetch_metadata=False)
        r_mov = organize(Torrent(m_src.parent, name=m_src.parent.name), cfg)
        r_tv = organize(Torrent(t_src.parent, name=t_src.parent.name), cfg)

        m_dst = movies / "Dune Part Two (2024)" / "Dune Part Two (2024).mkv"
        s_dst = movies / "Dune Part Two (2024)" / "Dune Part Two (2024).ro.srt"
        t_dst = tv / "Severance" / "Season 02" / "Severance - S02E01E02.mkv"

        if m_dst.exists() and s_dst.exists():
            same_ino = (not m_dst.is_symlink()) and (os.stat(m_src).st_ino == os.stat(m_dst).st_ino)
            mode = "hardlink (0 bytes duplicated!)" if same_ino else "symlink fallback (non-APFS/NTFS)"
            lines.append(f"[OK] Movie + RO subtitle linked via {mode}")
        else:
            ok = False
            lines.append(f"[FAIL] Movie link check failed ({r_mov.summary()})")

        if t_dst.exists():
            lines.append("[OK] Multi-episode TV pack parsed -> Severance/Season 02/Severance - S02E01E02.mkv")
        else:
            ok = False
            lines.append(f"[FAIL] TV pack check failed ({r_tv.summary()})")

        # Verify automatic orphan cleanup
        m_src.unlink()
        s_src.unlink()
        cleaned = linker.clean_orphans(movies, "movies")
        if cleaned == 2 and not (movies / "Dune Part Two (2024)").exists():
            lines.append("[OK] Auto-cleanup removed deleted movie links & empty folder cleanly")
        else:
            ok = False
            lines.append(f"[FAIL] Orphan cleanup check removed {cleaned} link(s)")

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        lines.append(f"[OK] Self-test finished in {elapsed_ms:.0f} ms — sandbox cleaned up")
    except OSError as exc:
        ok = False
        lines.append(f"[FAIL] Self-test I/O error on {kodi_root}: {exc}")
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)
    return ok, lines


def _log_outcome(o: LinkOutcome) -> None:
    match o.status:
        case LinkStatus.HARDLINKED | LinkStatus.SYMLINKED | LinkStatus.REPLACED:
            log.info("%s: %s -> %s", o.status.value.capitalize(), o.src, o.dst)
        case LinkStatus.DRY_RUN:
            log.info("[dry-run] %s: %s -> %s", o.message, o.src, o.dst)
        case LinkStatus.ALREADY_LINKED:
            log.info("Already linked: %s", o.dst)
        case LinkStatus.SKIPPED_EXISTS:
            log.warning("Skipped (%s): %s", o.message, o.dst)
        case LinkStatus.ERROR:
            log.error("Failed to link %s -> %s: %s", o.src, o.dst, o.message)
