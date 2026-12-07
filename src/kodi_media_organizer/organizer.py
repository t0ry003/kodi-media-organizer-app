"""Turns one finished torrent into Kodi-named hardlinks."""

from __future__ import annotations

import logging
import os
import re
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
    is_extra_file,
    is_extras_dir,
    is_macos_junk,
    is_sample,
    looks_like_tv,
    normalize_show_name,
    parse_episode,
    parse_movie,
    strip_media_extension,
    subtitle_suffix,
    _REGEX_NXNN,
    _REGEX_SE_STRICT,
)

log = logging.getLogger("kodi_media_organizer")

MOVIE = "movie"
TV = "tv"

_TV_CATEGORY = re.compile(r"tv|show|series|episode|anime", re.IGNORECASE)
_MOVIE_CATEGORY = re.compile(r"movie|film", re.IGNORECASE)
_STACK_PART = re.compile(r"[\s._-](?:cd|disc|disk|part|pt)[\s._-]?([1-9])(?!\d)", re.IGNORECASE)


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

    @property
    def errors(self) -> list[LinkOutcome]:
        return [o for o in self.outcomes if o.status is LinkStatus.ERROR]

    def summary(self) -> str:
        counts = Counter(o.status.value for o in self.outcomes)
        parts = [f"{k}={v}" for k, v in sorted(counts.items())]
        parts.append(f"ignored={len(self.skipped)}")
        return ", ".join(parts)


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
    """Return ``(media_files, ignored)`` for a torrent content path (file or folder)."""
    files: list[Path] = []
    ignored: list[tuple[Path, str]] = []
    if content_path.is_file():
        reason = _file_filter_reason(content_path.name)
        (ignored.append((content_path, reason)) if reason else files.append(content_path))
        return files, ignored

    for root, dirs, names in os.walk(content_path):
        kept = []
        for d in sorted(dirs):
            if d.startswith("."):
                ignored.append((Path(root, d), "hidden directory"))
            elif is_extras_dir(d):
                ignored.append((Path(root, d), "extras/sample directory"))
            else:
                kept.append(d)
        dirs[:] = kept
        for name in sorted(names):
            path = Path(root, name)
            reason = _file_filter_reason(name)
            if reason == "not a media file":
                continue  # .nfo, .txt, .jpg ... silently ignored
            if reason:
                ignored.append((path, reason))
            else:
                files.append(path)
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
    # e.g. "Subs/Show.S01E02/2_English.srt" - strict patterns only for folders.
    for parent in _ancestors_within(path, torrent.content_path):
        m = _REGEX_SE_STRICT.search(parent.name) or _REGEX_NXNN.search(parent.name)
        if m:
            return parse_episode(m.group(0))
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

    kind = media_type if media_type in (MOVIE, TV) else classify(torrent, files)
    report = Report(media_type=kind, skipped=list(ignored))
    log.info("Detected media type: %s (%d media file(s))", kind.upper(), len(files))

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

    claimed: dict[Path, Path] = {}
    for src, dst in plans:
        if dst in claimed and claimed[dst] != src:
            log.warning("Name collision inside torrent, skipping %s (already used by %s)", src.name, claimed[dst].name)
            report.skipped.append((src, "collision"))
            continue
        claimed[dst] = src
        outcome = linker.link_file(src, dst, force=cfg.force, dry_run=cfg.dry_run)
        report.outcomes.append(outcome)
        _log_outcome(outcome)

    if not cfg.dry_run:
        linker.record_links(dest_root, map_kind, report.outcomes)
    return report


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
