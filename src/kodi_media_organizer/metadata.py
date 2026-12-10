"""Optional TVMaze episode-title lookup with persistent disk cache & HTTP 429 retry."""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .parser import normalize_show_name
from .platform_mac import cache_dir

log = logging.getLogger("kodi_media_organizer")

TVMAZE_API = "https://api.tvmaze.com"
_FOUND_TTL_SECONDS = 7 * 86400   # 7 days for found shows
_MISS_TTL_SECONDS = 6 * 3600     # 6 hours for 404 / empty results

# Map "Folder Name" -> "Search Term for TVMaze" (original overrides).
SHOW_NAME_OVERRIDES: dict[str, str] = {
    "That Night (2026)": "Esa noche",
    "Star Wars Maul Shadow Lord": "Star Wars: Maul - Shadow Lord",
}

EpisodeMap = dict[tuple[int, int], str]
_CACHE: dict[str, EpisodeMap] = {}


def cache_file_path() -> Path:
    return cache_dir() / "tvmaze_cache.json"


def clear_cache() -> None:
    """Clear the in-memory TVMaze cache (useful in tests)."""
    _CACHE.clear()


def _load_disk_cache(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_disk_cache(path: Path, data: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        log.debug("Could not persist TVMaze cache %s: %s", path, exc)


def _decode_episodes(raw: Mapping[str, Any]) -> EpisodeMap:
    result: EpisodeMap = {}
    for key, title in raw.items():
        if not isinstance(title, str) or ":" not in key:
            continue
        s_str, e_str = key.split(":", 1)
        if s_str.isdigit() and e_str.isdigit():
            result[(int(s_str), int(e_str))] = title
    return result


def _encode_episodes(episodes: EpisodeMap) -> dict[str, str]:
    return {f"{s}:{e}": title for (s, e), title in episodes.items()}


def _get_override(show_name: str, overrides: Mapping[str, str]) -> str | None:
    normalized = normalize_show_name(show_name).casefold()
    for key, value in overrides.items():
        if normalize_show_name(key).casefold() == normalized:
            return value
    return None


def get_show_episodes(
    show_name: str,
    *,
    overrides: Mapping[str, str] | None = None,
    timeout: float = 10.0,
    cache_path: Path | None = None,
    max_retries: int = 2,
) -> EpisodeMap:
    """Return ``{(season, episode): title}``. Results are cached in memory and on disk."""
    merged = {**SHOW_NAME_OVERRIDES, **(overrides or {})}
    search_term = _get_override(show_name, merged) or normalize_show_name(show_name) or show_name
    cache_key = search_term.casefold()

    if cache_key in _CACHE:
        return _CACHE[cache_key]

    disk_path = cache_path if cache_path is not None else cache_file_path()
    disk_data = _load_disk_cache(disk_path)
    entry = disk_data.get(cache_key)
    now = time.time()
    if isinstance(entry, dict):
        ts = float(entry.get("ts", 0))
        eps_raw = entry.get("episodes")
        if isinstance(eps_raw, dict):
            ttl = _FOUND_TTL_SECONDS if eps_raw else _MISS_TTL_SECONDS
            if now - ts < ttl:
                ep_map = _decode_episodes(eps_raw)
                _CACHE[cache_key] = ep_map
                log.debug("TVMaze cache hit for '%s' (%d episodes)", search_term, len(ep_map))
                return ep_map

    url = f"{TVMAZE_API}/singlesearch/shows?q={urllib.parse.quote(search_term)}&embed=episodes"
    log.info("Fetching TVMaze metadata for: %s", search_term)

    episode_map: EpisodeMap = {}
    should_cache_disk = False
    for attempt in range(max_retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "kodi-media-organizer/2.0"})
            with urllib.request.urlopen(req, timeout=timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
            for ep in data.get("_embedded", {}).get("episodes", []):
                s, e, title = ep.get("season"), ep.get("number"), ep.get("name")
                if s and e and title:
                    episode_map[(s, e)] = title
            log.info("  > Found %d episodes for '%s'", len(episode_map), data.get("name"))
            should_cache_disk = True
            break
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                log.info("  > Show not found on TVMaze: %s", search_term)
                should_cache_disk = True
                break
            if exc.code == 429 and attempt < max_retries:
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                try:
                    delay = min(5.0, max(0.5, float(retry_after))) if retry_after else (1.0 * (attempt + 1))
                except ValueError:
                    delay = 1.0 * (attempt + 1)
                log.warning("  > TVMaze rate-limited (HTTP 429); retrying in %.1fs...", delay)
                time.sleep(delay)
                continue
            log.warning("  > TVMaze API error %s: %s", exc.code, exc.reason)
            break
        except Exception as exc:  # network down, DNS, timeout, bad JSON...
            log.warning("  > Error fetching metadata: %s", exc)
            break

    _CACHE[cache_key] = episode_map
    if should_cache_disk:
        disk_data[cache_key] = {"ts": now, "episodes": _encode_episodes(episode_map)}
        _save_disk_cache(disk_path, disk_data)
    return episode_map
