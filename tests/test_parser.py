import pytest

from kodi_media_organizer import parser as p


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("The.Matrix.1999.1080p.BluRay.x264.mkv", ("The Matrix", "1999")),
        ("Dune Part Two (2024) [2160p].mkv", ("Dune Part Two", "2024")),
        ("Oppenheimer.2023.2160p.WEB-DL.HDR.Atmos.mkv", ("Oppenheimer", "2023")),
        ("Some_Movie_[2019]_x265.mp4", ("Some Movie", "2019")),
        ("Blade.Runner.2049.2017.2160p.WEB-DL.mkv", ("Blade Runner 2049", "2017")),
        ("1917.2019.1080p.BluRay.mkv", ("1917", "2019")),
        ("2001.A.Space.Odyssey.1968.1080p.mkv", ("2001 A Space Odyssey", "1968")),
        ("no-year-here.mkv", None),
    ],
)
def test_parse_movie_filename(name, expected):
    assert p.parse_movie(name) == expected


def test_parse_movie_trailing_year_only_for_folders():
    assert p.parse_movie("Heat (1995)") is not None  # ")" terminates
    assert p.parse_movie("Heat 1995") is None  # original regex needs a trailing separator
    assert p.parse_movie("Heat 1995", allow_trailing_year=True) == ("Heat", "1995")


def test_clean_title_matches_original_rules():
    assert p.clean_title("Movie.Name.2160p.HDR") == "Movie Name"
    assert p.clean_title("[Movie]_(Name)") == "Movie Name"


@pytest.mark.parametrize(
    ("name", "lang"),
    [
        ("Movie.2020.en.srt", "en"),
        ("Movie.2020.English.srt", "en"),
        ("3_Spanish.srt", "es"),
        ("English.srt", "en"),
        ("Movie.2020-ger.sub", "de"),
        ("It.Follows.2014.srt", None),  # "It." at start must not mean Italian
        ("Movie.2020.ro.srt", "ro"),
        ("Romanian.srt", "ro"),
        ("Movie.2020.srt", None),
    ],
)
def test_subtitle_language(name, lang):
    assert p.subtitle_language(name) == lang


@pytest.mark.parametrize(
    ("name", "suffix"),
    [
        ("English.srt", ".en"),
        ("English.Forced.srt", ".en.forced"),
        ("3_English_SDH.srt", ".en.sdh"),
        ("Movie.2024.ro.forced.srt", ".ro.forced"),
        ("Movie.2024.hi.srt", ".sdh"),
        ("Say.Hi.2020.srt", ""),  # "Hi" in title is not SDH
        ("Movie.2024.srt", ""),
    ],
)
def test_subtitle_suffix(name, suffix):
    assert p.subtitle_suffix(name) == suffix


@pytest.mark.parametrize(
    ("name", "season", "episodes"),
    [
        ("Show.S01E05.1080p.mkv", 1, (5,)),
        ("show.s1e2.mkv", 1, (2,)),
        ("Show.S02E01E02.mkv", 2, (1, 2)),
        ("Show.S02E01-E03.720p.mkv", 2, (1, 2, 3)),
        ("Show.S02E01-02.mkv", 2, (1, 2)),
        ("Show - S03E10 E11 - Finale.mkv", 3, (10, 11)),
        ("Show.1x05.mkv", 1, (5,)),
        ("Show.2x05-06.mkv", 2, (5, 6)),
        ("Show Season 1 Episode 4.mkv", 1, (4,)),  # original loose regex fallback
        ("Show.S01E05.1080p.x264.mkv", 1, (5,)),  # 1080/264 must not become episodes
    ],
)
def test_parse_episode(name, season, episodes):
    info = p.parse_episode(name)
    assert info is not None
    assert (info.season, info.episodes) == (season, episodes)


def test_episode_tag():
    assert p.EpisodeInfo(1, (1, 2, 3)).tag == "S01E01E02E03"
    assert p.EpisodeInfo(10, (5,)).tag == "S10E05"


def test_no_episode():
    assert p.parse_episode("The.Matrix.1999.1080p.mkv") is None
    assert p.parse_episode("1920x1080.mkv") is None


@pytest.mark.parametrize(
    ("name", "show"),
    [
        ("The.Office.US.S02.1080p.WEB-DL", "The Office US"),
        ("Severance.S02E01E02.2160p.ATVP.WEB-DL.DDP5.1.mkv", "Severance"),
        ("That Night (2026)", "That Night"),
        ("Andor.2022.S01.1080p.DSNP.WEBRip", "Andor"),
        ("Show.Name.1x05.HDTV", "Show Name"),
        ("Show Name Season 3 Complete", "Show Name"),
    ],
)
def test_normalize_show_name(name, show):
    assert p.normalize_show_name(name) == show


def test_looks_like_tv():
    assert p.looks_like_tv("Show.S01.1080p")
    assert p.looks_like_tv("Show.S01E01")
    assert not p.looks_like_tv("The.Matrix.1999.1080p")


def test_filters():
    assert p.is_macos_junk(".DS_Store")
    assert p.is_macos_junk("._Movie.2020.mkv")
    assert not p.is_macos_junk("Movie.2020.mkv")
    assert p.is_sample("movie-sample.mkv")
    assert p.is_sample("Sample")
    assert not p.is_sample("Movie.2020.mkv")
    assert p.is_extras_dir("Featurettes")
    assert p.is_extras_dir("Behind The Scenes")
    assert not p.is_extras_dir("Season 01")
    assert p.is_extra_file("Movie (2020)-trailer.mkv")
    assert not p.is_extra_file("Show - S01E01 - The Interview.mkv")
