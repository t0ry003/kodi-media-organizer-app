"""Name parsing rules tuned for Kodi, FileList.io, and scene/P2P releases.

Preserves all original Windows rules (``REGEX_MOVIE``, ``IGNORE_TERMS``, ``LANG_MAP``,
``clean_title``, ``normalize_show_name``) while handling real-world FileList.io tags
(PlayWEB, PlayBD, PlayHD, PlayTV, RoSubbed, RoDubbed, UHD, REMUX, DV, HDR10+, MAX, ATVP),
multi-episode packs, mini-series (Part/Ep), year-named shows (1923, 1883), and
forced/SDH subtitle tags.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# File extensions
# ---------------------------------------------------------------------------
VIDEO_EXTENSIONS: tuple[str, ...] = (
    ".mkv", ".mp4", ".avi", ".mov", ".wmv", ".iso", ".m4v", ".ts", ".m2ts",
)
SUBTITLE_EXTENSIONS: tuple[str, ...] = (".srt", ".sub", ".idx", ".ass", ".ssa", ".vtt", ".sup")
MEDIA_EXTENSIONS: tuple[str, ...] = VIDEO_EXTENSIONS + SUBTITLE_EXTENSIONS
ARCHIVE_EXTENSIONS: tuple[str, ...] = (".rar", ".r00", ".r01", ".7z", ".zip")

# ---------------------------------------------------------------------------
# Movie rules
# ---------------------------------------------------------------------------
# Matches: "Movie.Name.2025...", "Movie Name (2025)...", "Blade.Runner.2049.2017.2160p..."
REGEX_MOVIE = re.compile(r"^(.+?)[.\s\(\[]+(19\d{2}|20\d{2})[.\s\)\]]+", re.IGNORECASE)
_REGEX_MOVIE_GREEDY = re.compile(r"^(.+)[.\s\(\[]+(19\d{2}|20\d{2})[.\s\)\]]+", re.IGNORECASE)

IGNORE_TERMS = [
    "2160p", "1080p", "720p", "480p", "4K", "UHD",
    "WEB-DL", "WEBRip", "BluRay", "BDRip", "REMUX", "HYBRID",
    "HDR10+", "HDR10", "HDR", "DoVi", "DV", "Atmos",
    "HEVC", "AVC", "x265", "x264", "H.265", "H.264", "10bit",
    "RoSubbed", "RoDubbed", "PlayWEB", "PlayBD", "PlayHD", "PlayTV", "PlaySD",
    "REMASTERED", "UNRATED", "EXTENDED", "THEATRICAL", "IMAX",
    "PROPER", "REPACK", "INTERNAL", "MULTi", "DUAL", "DUBBED", "SUBBED",
]
_IGNORE_TERMS_PATTERN = re.compile(
    r"\b(?:"
    + "|".join(re.escape(t) for t in sorted(IGNORE_TERMS, key=len, reverse=True))
    + r"|directors?[.\s]+cut"
    + r")(?:\b|(?=\s|$))",
    re.IGNORECASE,
)

# Subtitle language map (ordered so longer / hyphenated tags match before 2-letter codes).
LANG_MAP = {
    "rosubbed": "ro", "rosub": "ro", "romanian": "ro", "romana": "ro", "română": "ro",
    "ro-ro": "ro", "ro_ro": "ro", "rum": "ro", "ron": "ro", "ro": "ro",
    "english": "en", "en-us": "en", "en-gb": "en", "en_us": "en", "en_gb": "en", "eng": "en", "en": "en",
    "spanish": "es", "español": "es", "castellano": "es", "latino": "es",
    "es-es": "es", "es-419": "es", "es-la": "es", "spa": "es", "es": "es",
    "french": "fr", "français": "fr", "fr-fr": "fr", "fr-ca": "fr", "fre": "fr", "fra": "fr", "fr": "fr",
    "german": "de", "deutsch": "de", "ger": "de", "deu": "de", "de": "de",
    "italian": "it", "italiano": "it", "ita": "it", "it": "it",
    "portuguese": "pt", "brazilian": "pt", "pt-br": "pt", "pt-pt": "pt", "ptbr": "pt", "por": "pt", "pt": "pt",
    "dutch": "nl", "dut": "nl", "nld": "nl", "nl": "nl",
    "polish": "pl", "pol": "pl", "pl": "pl",
    "russian": "ru", "rus": "ru", "ru": "ru",
    "japanese": "ja", "jpn": "ja", "ja": "ja",
    "korean": "ko", "kor": "ko", "ko": "ko",
    "chinese": "zh", "chi": "zh", "zho": "zh", "zh": "zh",
    "arabic": "ar", "ara": "ar", "ar": "ar",
    "swedish": "sv", "swe": "sv", "sv": "sv",
    "norwegian": "no", "nob": "no", "nor": "no", "no": "no",
    "danish": "da", "dan": "da", "da": "da",
    "finnish": "fi", "fin": "fi", "fi": "fi",
    "czech": "cs", "cze": "cs", "ces": "cs", "cs": "cs",
    "hungarian": "hu", "hun": "hu", "hu": "hu",
    "turkish": "tr", "tur": "tr", "tr": "tr",
    "greek": "el", "gre": "el", "ell": "el", "el": "el",
    "hebrew": "he", "heb": "he", "he": "he",
    "ukrainian": "uk", "ukr": "uk", "uk": "uk",
    "bulgarian": "bg", "bul": "bg", "bg": "bg",
    "croatian": "hr", "hrv": "hr", "hr": "hr",
    "serbian": "sr", "srp": "sr", "sr": "sr",
    "slovak": "sk", "slk": "sk", "sk": "sk",
    "slovenian": "sl", "slv": "sl", "sl": "sl",
    "vietnamese": "vi", "vie": "vi", "vi": "vi",
    "thai": "th", "tha": "th", "th": "th",
    "indonesian": "id", "ind": "id", "id": "id",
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
REGEX_SEASON_EPISODE = re.compile(
    r"(?:s|season)\s?(\d{1,2}).*?(?:e|x|episode)\s?(\d{1,2})", re.IGNORECASE
)

_REGEX_SE_STRICT = re.compile(
    r"(?<![a-z0-9])s(?P<season>\d{1,2})[\s._-]*e(?P<first>\d{1,3})"
    r"(?P<rest>(?:[\s._]*-?[\s._]*e\d{1,3}|-\d{1,3}(?![\dp]))*)(?!\d)",
    re.IGNORECASE,
)
_REGEX_NXNN = re.compile(
    r"(?<![a-z0-9])(?P<season>\d{1,2})x(?P<first>\d{2,3})"
    r"(?P<rest>(?:[x-]\d{2,3})*)(?![\dp])",
    re.IGNORECASE,
)
_REGEX_REST_TOKEN = re.compile(r"[\s._]*(?P<dash>-)?[\s._]*[ex]?(?P<num>\d{1,3})", re.IGNORECASE)

# Mini-series / episode-only fallback (used only when already classified as TV):
#   "Chernobyl.E01.1080p.mkv", "Show.Ep03.mkv", "Band.of.Brothers.Part.1.mkv"
_REGEX_EP_ONLY = re.compile(
    r"(?<![a-z0-9])(?:e|ep\.?|episode|part|pt\.?)[\s._-]*(?P<ep>\d{1,3})(?!\d|p\b|k\b)",
    re.IGNORECASE,
)

# Season-only folder helper (e.g. "Season 02", "S02")
_REGEX_SEASON_DIR = re.compile(r"(?<![a-z0-9])(?:season[\s._-]*|s)(?P<season>\d{1,2})(?!\d|e\d)", re.IGNORECASE)

# Season / mini-series packs: "Show.S01.1080p", "Show.S01-S05", "Show Season 2", "Complete Series", "Mini-Series"
_REGEX_SEASON_PACK = re.compile(
    r"(?<![a-z0-9])s\d{1,2}(?:[\s._-]*s\d{1,2})?(?![\de])"
    r"|\bseason[\s._-]?\d{1,2}\b"
    r"|\bcomplete[\s._-]series\b"
    r"|\bmini[\s._-]?series\b",
    re.IGNORECASE,
)

_RELEASE_NOISE_PATTERN = re.compile(
    r"\b(?:"
    r"2160p|1080p|720p|480p|4k|uhd|hdr10\+?|hdr10|hdr|dovi|dv|atmos|dsnp|disney\+|"
    r"web[- ]dl|webrip|bluray|bdrip|brrip|dvdrip|hdtv|remux|hybrid|proper|repack|internal|"
    r"h\.265|h265|x265|hevc|h\.264|h264|x264|avc|10bit|8bit|"
    r"ddp\+?\d+(?:\.\d+)?|dd\+?\d+(?:\.\d+)?|dts[- ]?hd|truehd|flac|aac\d*(?:\.\d+)?|ac3|"
    r"playweb|playbd|playhd|playtv|playsd|rosubbed|rodubbed|ro|multi|dual|dubbed|subbed|"
    r"amzn|nf|hmax|max|atvp|pcok|pmtp|stan|roku|voyo|cr|sky|ma|"
    r"complete|mini[- ]?series|extended|unrated|remastered|imax|uncut"
    r")\b",
    re.IGNORECASE,
)

# Release group tail like "-PlayWEB", "-FLUX", "-NTb", "-ROVERS" at end of a torrent name
_RELEASE_GROUP_TAIL = re.compile(r"-[a-z0-9]{2,14}$", re.IGNORECASE)

# ---------------------------------------------------------------------------
# Filtering
# ---------------------------------------------------------------------------
_REGEX_SAMPLE = re.compile(r"(?<![a-z])samples?(?![a-z])", re.IGNORECASE)

EXTRAS_DIR_NAMES = frozenset({
    "extras", "extra", "featurettes", "featurette", "behind the scenes",
    "deleted scenes", "interviews", "scenes", "shorts", "trailers", "trailer",
    "bonus", "bonus features", "sample", "samples", "proof", "screens",
    "screenshots", "covers", "artwork", "certificate", "auxdata", "backup",
    "clipinf", "jar", "meta", "playlist",
})
_REGEX_EXTRA_SUFFIX = re.compile(
    r"-(?:trailer|featurette|behindthescenes|deleted|deletedscene|interview|scene|short|extra)$",
    re.IGNORECASE,
)

MACOS_JUNK_NAMES = frozenset({".DS_Store", ".localized", "Icon\r", ".apdisk", "Thumbs.db", "desktop.ini"})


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
    """Clean up the title extracted from REGEX_MOVIE."""
    title = re.sub(r"[._]", " ", raw_title)
    title = re.sub(r"[\[\]\(\)]", "", title)
    title = _IGNORE_TERMS_PATTERN.sub("", title)
    return re.sub(r"\s+", " ", title).strip(" -")


def clean_filename(name: str) -> str:
    """Remove characters illegal on Windows/SMB shares so Kodi libraries stay portable."""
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
    """Detect a language code in a subtitle filename (e.g. ``.en.``, ``.ro.``, ``.Romana.``, ``.RoSubbed.``)."""
    for key, code in LANG_MAP.items():
        if re.search(r"(?:^|[.\-_ \[\(])" + re.escape(key) + r"(?:[.\-_ \]\)]|$)", filename, re.IGNORECASE):
            # Guard short 2-3 letter codes at start of filename so "It.Follows.srt" != Italian.
            if len(key) < 4 and not re.search(r"[.\-_ \[\(]" + re.escape(key) + r"[.\-_ \]\)]", filename, re.IGNORECASE):
                continue
            return code
    return None


def subtitle_suffix(filename: str) -> str:
    """Build Kodi subtitle suffix including language and forced/sdh flags, e.g. ``.ro.forced``."""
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


def parse_episode(filename: str, *, allow_ep_only: bool = False, default_season: int = 1) -> EpisodeInfo | None:
    """Extract season/episode(s) from a filename."""
    for regex in (_REGEX_SE_STRICT, _REGEX_NXNN):
        m = regex.search(filename)
        if m:
            return EpisodeInfo(int(m.group("season")), _expand_episodes(int(m.group("first")), m.group("rest") or ""))
    m = REGEX_SEASON_EPISODE.search(filename)  # original fallback
    if m:
        return EpisodeInfo(int(m.group(1)), (int(m.group(2)),))
    if allow_ep_only:
        m = _REGEX_EP_ONLY.search(filename)
        if m:
            ep = int(m.group("ep"))
            if 1 <= ep <= 999:
                return EpisodeInfo(default_season, (ep,))
    return None


def parse_season_from_folder(folder_name: str) -> int | None:
    """Extract season number from a folder like ``Season 02`` or ``S02``."""
    m = _REGEX_SEASON_DIR.search(folder_name)
    return int(m.group("season")) if m else None


def looks_like_tv(name: str) -> bool:
    """True if a name contains an episode marker or a season/mini-series pack marker."""
    return bool(
        _REGEX_SE_STRICT.search(name) or _REGEX_NXNN.search(name) or _REGEX_SEASON_PACK.search(name)
    )


def normalize_show_name(name: str) -> str:
    """Turn a noisy FileList/scene folder or file name into a clean TV show name."""
    if not name:
        return ""
    # Strip trailing release group ("-PlayWEB", "-FLUX") before replacing separators.
    value = _RELEASE_GROUP_TAIL.sub("", name.strip())
    value = re.sub(r"[._]+", " ", value)
    value = re.sub(r"[\[\]\(\)]", " ", value)
    value = re.sub(r"\bS\d{1,2}(?:[\s-]*S\d{1,2}|(?:[\s-]*E\d{1,3})+)?\b.*$", "", value, flags=re.IGNORECASE)
    value = re.sub(r"\b\d{1,2}x\d{2,3}\b.*$", "", value, flags=re.IGNORECASE)
    value = re.sub(r"\b(?:season\s?\d{1,2}|complete\s+series|mini[\s-]?series)\b.*$", "", value, flags=re.IGNORECASE)
    value = _RELEASE_NOISE_PATTERN.sub(" ", value)
    # Only strip a year if a show title still remains (preserves shows named "1923", "1883", etc.).
    without_year = re.sub(r"\b(?:19\d{2}|20\d{2})\b", "", value)
    if re.sub(r"[\s-]+", "", without_year):
        value = without_year
    value = re.sub(r"\s+", " ", value).strip(" -")
    return clean_filename(value)


def strip_media_extension(name: str) -> str:
    lower = name.lower()
    for ext in MEDIA_EXTENSIONS:
        if lower.endswith(ext):
            return name[: -len(ext)]
    return name


def is_macos_junk(name: str) -> bool:
    """``.DS_Store``, AppleDouble ``._*`` resource forks, ``Thumbs.db`` and Finder/Explorer litter."""
    return name in MACOS_JUNK_NAMES or name.startswith("._")


def is_archive(name: str) -> bool:
    return name.lower().endswith(ARCHIVE_EXTENSIONS)


def is_sample(name: str) -> bool:
    return bool(_REGEX_SAMPLE.search(name))


def is_extras_dir(name: str) -> bool:
    return name.strip().casefold() in EXTRAS_DIR_NAMES


def is_extra_file(filename: str) -> bool:
    stem = filename.rsplit(".", 1)[0]
    return bool(_REGEX_EXTRA_SUFFIX.search(stem))
