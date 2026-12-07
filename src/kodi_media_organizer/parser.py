"""Name parsing rules.

Ported from the Windows scripts (``windows/organize_movies.py`` and
``windows/organize_tv.py``). The original regexes, ``IGNORE_TERMS``, ``LANG_MAP``,
``clean_title`` and ``normalize_show_name`` behaviour are kept as they were.
The additions (multi-episode, ``NxNN``, extras and macOS junk detection) only
apply where the original rules found no match.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# File extensions
# ---------------------------------------------------------------------------
# Original: ('.mkv', '.mp4', '.avi', '.mov', '.wmv', '.iso') + a few common extras.
VIDEO_EXTENSIONS: tuple[str, ...] = (
    ".mkv", ".mp4", ".avi", ".mov", ".wmv", ".iso", ".m4v", ".ts", ".m2ts",
)
# Original: ('.srt', '.sub', '.idx') + Advanced SubStation formats.
SUBTITLE_EXTENSIONS: tuple[str, ...] = (".srt", ".sub", ".idx", ".ass", ".ssa")
MEDIA_EXTENSIONS: tuple[str, ...] = VIDEO_EXTENSIONS + SUBTITLE_EXTENSIONS

# ---------------------------------------------------------------------------
# Movie rules (verbatim from organize_movies.py)
# ---------------------------------------------------------------------------
# Matches: "Movie.Name.2025...", "Movie Name (2025)...", "Blade.Runner.2049.2017.2160p..."
# Greedy title group picks the release year when the title itself contains a year (e.g. 1917, 2049).
REGEX_MOVIE = re.compile(r"^(.+?)[.\s\(\[]+(19\d{2}|20\d{2})[.\s\)\]]+", re.IGNORECASE)
_REGEX_MOVIE_GREEDY = re.compile(r"^(.+)[.\s\(\[]+(19\d{2}|20\d{2})[.\s\)\]]+", re.IGNORECASE)

IGNORE_TERMS = ["2160p", "1080p", "WEB-DL", "HDR", "Atmos"]

LANG_MAP = {
    "english": "en", "eng": "en", "en": "en",
    "spanish": "es", "spa": "es", "es": "es", "español": "es",
    "french": "fr", "fre": "fr", "fra": "fr", "fr": "fr", "français": "fr",
    "german": "de", "ger": "de", "deu": "de", "de": "de", "deutsch": "de",
    "italian": "it", "ita": "it", "it": "it", "italiano": "it",
    "romanian": "ro", "rum": "ro", "ron": "ro", "ro": "ro", "română": "ro",
    "portuguese": "pt", "por": "pt", "pt": "pt", "pt-br": "pt", "ptbr": "pt",
    "dutch": "nl", "dut": "nl", "nld": "nl", "nl": "nl",
    "polish": "pl", "pol": "pl", "pl": "pl",
    "russian": "ru", "rus": "ru", "ru": "ru",
    "japanese": "ja", "jpn": "ja", "ja": "ja",
    "korean": "ko", "kor": "ko", "ko": "ko",
    "chinese": "zh", "chi": "zh", "zho": "zh", "zh": "zh",
    "arabic": "ar", "ara": "ar", "ar": "ar",
    "swedish": "sv", "swe": "sv", "sv": "sv",
    "norwegian": "no", "nor": "no", "nob": "no", "no": "no",
    "danish": "da", "dan": "da", "da": "da",
    "finnish": "fi", "fin": "fi", "fi": "fi",
    "czech": "cs", "cze": "cs", "ces": "cs", "cs": "cs",
    "hungarian": "hu", "hun": "hu", "hu": "hu",
    "turkish": "tr", "tur": "tr", "tr": "tr",
    "greek": "el", "gre": "el", "ell": "el", "el": "el",
    "hebrew": "he", "heb": "he", "he": "he",
    "ukrainian": "uk", "ukr": "uk", "uk": "uk",
}

_REGEX_SUB_FORCED = re.compile(r"(?:^|[.\-_ \[\(])forced(?:$|[.\-_ \]\)]|\.[a-z]{2,4}$)", re.IGNORECASE)
_REGEX_SUB_SDH = re.compile(
    r"(?:^|[.\-_ \[\(])(?:sdh|hearing[._ -]?impaired)(?:$|[.\-_ \]\)]|\.[a-z]{2,4}$)"
    r"|[.\-_ \[\(](?:hi|cc)[\]\)]?$",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# TV rules
# ---------------------------------------------------------------------------
# Original loose regex from organize_tv.py, kept as the last-resort fallback.
REGEX_SEASON_EPISODE = re.compile(
    r"(?:s|season)\s?(\d{1,2}).*?(?:e|x|episode)\s?(\d{1,2})", re.IGNORECASE
)

# Strict SxxEyy with optional multi-episode tail:
#   S01E01, S01E01E02, S01E01-E03, S01E01-03, S01.E01, S01 E01 E02
_REGEX_SE_STRICT = re.compile(
    r"(?<![a-z0-9])s(?P<season>\d{1,2})[\s._-]*e(?P<first>\d{1,3})"
    r"(?P<rest>(?:[\s._]*-?[\s._]*e\d{1,3}|-\d{1,3}(?![\dp]))*)(?!\d)",
    re.IGNORECASE,
)
# 1x05, 1x05-06, 1x05x06
_REGEX_NXNN = re.compile(
    r"(?<![a-z0-9])(?P<season>\d{1,2})x(?P<first>\d{2,3})"
    r"(?P<rest>(?:[x-]\d{2,3})*)(?![\dp])",
    re.IGNORECASE,
)
_REGEX_REST_TOKEN = re.compile(r"[\s._]*(?P<dash>-)?[\s._]*[ex]?(?P<num>\d{1,3})", re.IGNORECASE)

# Season packs: "Show.S01.1080p", "Show Season 2", "Show.S01-S03", "Complete Series"
_REGEX_SEASON_PACK = re.compile(
    r"(?<![a-z0-9])s\d{1,2}(?![\de])|\bseason[\s._-]?\d{1,2}\b|\bcomplete[\s._-]series\b",
    re.IGNORECASE,
)

_RELEASE_NOISE_PATTERN = re.compile(
    r"\b(?:"
    r"2160p|1080p|720p|480p|4k|hdr10\+?|hdr10|hdr|dovi|dv|atmos|dsnp|disney\+|"
    r"web[- ]dl|webrip|bluray|bdrip|h\.265|h265|x265|h\.264|x264|ddp\+?\d+(?:\.\d+)?|dd\+?\d+(?:\.\d+)?|"
    r"playweb|amzn|nf|hmax|ma|proper|repack|hybrid|remux"
    r")\b",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Filtering
# ---------------------------------------------------------------------------
_REGEX_SAMPLE = re.compile(r"(?<![a-z])samples?(?![a-z])", re.IGNORECASE)

EXTRAS_DIR_NAMES = frozenset({
    "extras", "extra", "featurettes", "featurette", "behind the scenes",
    "deleted scenes", "interviews", "scenes", "shorts", "trailers", "trailer",
    "bonus", "bonus features", "sample", "samples",
})
# Kodi/Plex style local-extra suffixes: "Movie-trailer.mkv"
_REGEX_EXTRA_SUFFIX = re.compile(
    r"-(?:trailer|featurette|behindthescenes|deleted|deletedscene|interview|scene|short|extra)$",
    re.IGNORECASE,
)

MACOS_JUNK_NAMES = frozenset({".DS_Store", ".localized", "Icon\r", ".apdisk"})


@dataclass(frozen=True)
class EpisodeInfo:
    season: int
    episodes: tuple[int, ...]

    @property
    def tag(self) -> str:
        """Kodi multi-episode tag: S01E01 or S01E01E02."""
        return f"S{self.season:02d}" + "".join(f"E{e:02d}" for e in self.episodes)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def clean_title(raw_title: str) -> str:
    """Clean up the title extracted from REGEX_MOVIE (original behaviour)."""
    title = re.sub(r"[._]", " ", raw_title)
    title = re.sub(r"[\[\]\(\)]", "", title)
    for term in IGNORE_TERMS:
        title = re.sub(term, "", title, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", title).strip()


def clean_filename(name: str) -> str:
    """Remove characters that are illegal on Windows/SMB shares (original) - also
    keeps Kodi happy when the library is shared to other devices."""
    return re.sub(r'[<>:"/\\|?*]', "", name).strip()


def parse_movie(name: str, *, allow_trailing_year: bool = False) -> tuple[str, str] | None:
    """Return ``(title, year)`` or ``None``.

    ``allow_trailing_year`` lets a bare folder/torrent name such as
    ``"Movie Name (2020)"`` (nothing after the year) match too.
    """
    text = name + " " if allow_trailing_year else name
    match = _REGEX_MOVIE_GREEDY.search(text)
    if not match:
        return None
    title = clean_filename(clean_title(match.group(1)))
    if not title:
        return None
    return title, match.group(2)


def subtitle_language(filename: str) -> str | None:
    """Detect a language code in a subtitle filename (e.g. ``.en.``, ``.English.``, ``-eng``)."""
    for key, code in LANG_MAP.items():
        # Original rule: key surrounded by separators.
        if re.search(r"[.\-_ ]" + re.escape(key) + r"[.\-_ ]", filename, re.IGNORECASE):
            return code
    for key, code in LANG_MAP.items():
        # Addition: "English.srt" (key at the very start) for unambiguous full names only,
        # so titles such as "It.Follows" are not mistaken for Italian.
        if len(key) >= 4 and re.match(re.escape(key) + r"[.\-_ ]", filename, re.IGNORECASE):
            return code
    return None


def subtitle_suffix(filename: str) -> str:
    """Build Kodi subtitle suffix including language and forced/sdh flags, e.g. ``.en.forced``."""
    parts: list[str] = []
    lang = subtitle_language(filename)
    if lang:
        parts.append(lang)
    stem = filename.rsplit(".", 1)[0]
    if _REGEX_SUB_FORCED.search(stem):
        parts.append("forced")
    elif _REGEX_SUB_SDH.search(stem):
        parts.append("sdh")
    return ("." + ".".join(parts)) if parts else ""


def _expand_episodes(first: int, rest: str) -> tuple[int, ...]:
    episodes = [first]
    for tok in _REGEX_REST_TOKEN.finditer(rest):
        num = int(tok.group("num"))
        last = episodes[-1]
        if num <= last:
            break
        if tok.group("dash") and num - last <= 20:
            episodes.extend(range(last + 1, num + 1))  # E01-E03 -> 1, 2, 3
        else:
            episodes.append(num)
    return tuple(episodes)


def parse_episode(filename: str) -> EpisodeInfo | None:
    """Extract season/episode(s) from a filename."""
    for regex in (_REGEX_SE_STRICT, _REGEX_NXNN):
        m = regex.search(filename)
        if m:
            return EpisodeInfo(int(m.group("season")), _expand_episodes(int(m.group("first")), m.group("rest") or ""))
    m = REGEX_SEASON_EPISODE.search(filename)  # original fallback
    if m:
        return EpisodeInfo(int(m.group(1)), (int(m.group(2)),))
    return None


def looks_like_tv(name: str) -> bool:
    """True if a name contains an episode marker or a season-pack marker."""
    return bool(
        _REGEX_SE_STRICT.search(name) or _REGEX_NXNN.search(name) or _REGEX_SEASON_PACK.search(name)
    )


def normalize_show_name(name: str) -> str:
    """Turn a noisy folder/file name into a clean show name (original + multi-ep/NxNN)."""
    if not name:
        return ""
    value = re.sub(r"[._]+", " ", name)
    value = re.sub(r"[\[\]\(\)]", " ", value)
    value = re.sub(r"\bS\d{1,2}(?:[\s-]*E\d{1,3})*\b.*$", "", value, flags=re.IGNORECASE)
    value = re.sub(r"\b\d{1,2}x\d{2,3}\b.*$", "", value, flags=re.IGNORECASE)
    value = re.sub(r"\b(?:season\s?\d{1,2}|complete\s+series)\b.*$", "", value, flags=re.IGNORECASE)
    value = re.sub(r"\b(?:19\d{2}|20\d{2})\b", "", value)
    value = _RELEASE_NOISE_PATTERN.sub(" ", value)
    value = re.sub(r"\s+", " ", value).strip(" -")
    return clean_filename(value)


def strip_media_extension(name: str) -> str:
    lower = name.lower()
    for ext in MEDIA_EXTENSIONS:
        if lower.endswith(ext):
            return name[: -len(ext)]
    return name


def is_macos_junk(name: str) -> bool:
    """``.DS_Store``, AppleDouble ``._*`` resource forks and similar Finder litter."""
    return name in MACOS_JUNK_NAMES or name.startswith("._")


def is_sample(name: str) -> bool:
    return bool(_REGEX_SAMPLE.search(name))


def is_extras_dir(name: str) -> bool:
    return name.strip().casefold() in EXTRAS_DIR_NAMES


def is_extra_file(filename: str) -> bool:
    stem = filename.rsplit(".", 1)[0]
    return bool(_REGEX_EXTRA_SUFFIX.search(stem))
