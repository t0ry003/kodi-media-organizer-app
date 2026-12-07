"""Optional TVMaze episode-title lookup (ported from organize_tv.py)."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping

from .parser import normalize_show_name

log = logging.getLogger("kodi_media_organizer")

TVMAZE_API = "https://api.tvmaze.com"

# Map "Folder Name" -> "Search Term for TVMaze" (original overrides).
SHOW_NAME_OVERRIDES: dict[str, str] = {
    "That Night (2026)": "Esa noche",
    "Star Wars Maul Shadow Lord": "Star Wars: Maul - Shadow Lord",
}

EpisodeMap = dict[tuple[int, int], str]
_CACHE: dict[str, EpisodeMap] = {}


def _get_override(show_name: str, overrides: Mapping[str, str]) -> str | None:
    normalized = normalize_show_name(show_name).casefold()
    for key, value in overrides.items():
        if normalize_show_name(key).casefold() == normalized:
            return value
    return None


def get_show_episodes(show_name: str, *, overrides: Mapping[str, str] | None = None,
                      timeout: float = 10.0) -> EpisodeMap:
    """Return ``{(season, episode): title}``. Any failure gives ``{}`` and is cached."""
    if show_name in _CACHE:
        return _CACHE[show_name]
    merged = {**SHOW_NAME_OVERRIDES, **(overrides or {})}
    search_term = _get_override(show_name, merged) or normalize_show_name(show_name) or show_name
    url = f"{TVMAZE_API}/singlesearch/shows?q={urllib.parse.quote(search_term)}&embed=episodes"
    log.info("Fetching TVMaze metadata for: %s", search_term)

    episode_map: EpisodeMap = {}
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "kodi-media-organizer/2.0"})
        with urllib.request.urlopen(req, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
        for ep in data.get("_embedded", {}).get("episodes", []):
            s, e, title = ep.get("season"), ep.get("number"), ep.get("name")
            if s and e and title:
                episode_map[(s, e)] = title
        log.info("  > Found %d episodes for '%s'", len(episode_map), data.get("name"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            log.info("  > Show not found on TVMaze: %s", search_term)
        else:
            log.warning("  > TVMaze API error %s: %s", exc.code, exc.reason)
    except Exception as exc:  # network down, DNS, timeout, bad JSON...
        log.warning("  > Error fetching metadata: %s", exc)

    _CACHE[show_name] = episode_map
    return episode_map
