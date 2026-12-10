import errno
import os
from pathlib import Path

import pytest
from conftest import assert_hardlinked

from kodi_media_organizer import cli, linker
from kodi_media_organizer.organizer import OrganizerConfig, Torrent, organize


# ---------------------------------------------------------------------------
# Movies
# ---------------------------------------------------------------------------
def test_single_file_movie(drive):
    src = drive.make("The.Matrix.1999.1080p.BluRay.x264-GRP.mkv")

    assert cli.main(drive.args(src, category="Movies")) == 0

    dst = drive.movies / "The Matrix (1999)" / "The Matrix (1999).mkv"
    assert drive.library_files() == ["Movies/The Matrix (1999)/The Matrix (1999).mkv"]
    assert_hardlinked(src, dst)
    assert os.stat(src).st_ino == os.stat(dst).st_ino
    assert src.exists(), "source must stay in place for seeding"


def test_folder_wrapped_movie_with_subtitles_and_junk(drive):
    root = "Inception.2010.2160p.WEB-DL.DDP5.1"
    video = drive.make(f"{root}/inception-2160p.mkv")           # no year: folder name is used
    sub_en = drive.make(f"{root}/Inception.2010.2160p.WEB-DL.en.srt")
    sub_es = drive.make(f"{root}/Subs/3_Spanish.srt")            # year only on torrent folder
    sub_fr = drive.make(f"{root}/Subs/French.ass")
    drive.make(f"{root}/Sample/inception-sample.mkv")
    drive.make(f"{root}/inception.sample.mkv")
    drive.make(f"{root}/Featurettes/Making.Of.Inception.2010.mkv")
    drive.make(f"{root}/inception-trailer.mp4")
    drive.make(f"{root}/.DS_Store")
    drive.make(f"{root}/._inception-2160p.mkv")
    drive.make(f"{root}/Subs/._French.ass")
    drive.make(f"{root}/Inception.nfo")

    assert cli.main(drive.args(drive.downloads / root)) == 0  # no category -> auto-detect movie

    folder = drive.movies / "Inception (2010)"
    assert drive.library_files() == [
        "Movies/Inception (2010)/Inception (2010).en.srt",
        "Movies/Inception (2010)/Inception (2010).es.srt",
        "Movies/Inception (2010)/Inception (2010).fr.ass",
        "Movies/Inception (2010)/Inception (2010).mkv",
    ]
    for src, name in [(video, "Inception (2010).mkv"), (sub_en, "Inception (2010).en.srt"),
                      (sub_es, "Inception (2010).es.srt"), (sub_fr, "Inception (2010).fr.ass")]:
        assert_hardlinked(src, folder / name)


def test_multi_disc_movie_gets_kodi_stacking_names(drive):
    root = "Old.Epic.1962.DVDRip"
    cd1 = drive.make(f"{root}/Old.Epic.1962.CD1.avi")
    cd2 = drive.make(f"{root}/Old.Epic.1962.CD2.avi")
    assert cli.main(drive.args(drive.downloads / root, category="movies")) == 0
    folder = drive.movies / "Old Epic (1962)"
    assert_hardlinked(cd1, folder / "Old Epic (1962)-cd1.avi")
    assert_hardlinked(cd2, folder / "Old Epic (1962)-cd2.avi")


# ---------------------------------------------------------------------------
# TV
# ---------------------------------------------------------------------------
def test_multi_episode_tv_pack(drive):
    root = "The.Office.US.S02.1080p.WEB-DL.x264"
    e1 = drive.make(f"{root}/The.Office.US.S02E01.1080p.WEB-DL.mkv")
    e23 = drive.make(f"{root}/The.Office.US.S02E02E03.1080p.WEB-DL.mkv")
    e46 = drive.make(f"{root}/The.Office.US.S02E04-E06.1080p.WEB-DL.mkv")
    sub = drive.make(f"{root}/Subs/The.Office.US.S02E01/2_English.srt")
    drive.make(f"{root}/The.Office.US.S02E01.sample.mkv")
    drive.make(f"{root}/._The.Office.US.S02E01.1080p.WEB-DL.mkv")
    drive.make(f"{root}/.DS_Store")

    assert cli.main(drive.args(drive.downloads / root)) == 0  # auto-detected as TV

    season = drive.tv / "The Office US" / "Season 02"
    assert drive.library_files() == [
        "TV Shows/The Office US/Season 02/The Office US - S02E01.en.srt",
        "TV Shows/The Office US/Season 02/The Office US - S02E01.mkv",
        "TV Shows/The Office US/Season 02/The Office US - S02E02E03.mkv",
        "TV Shows/The Office US/Season 02/The Office US - S02E04E05E06.mkv",
    ]
    assert_hardlinked(e1, season / "The Office US - S02E01.mkv")
    assert_hardlinked(e23, season / "The Office US - S02E02E03.mkv")
    assert_hardlinked(e46, season / "The Office US - S02E04E05E06.mkv")
    assert_hardlinked(sub, season / "The Office US - S02E01.en.srt")


def test_single_episode_file_with_tv_category(drive):
    src = drive.make("Severance.S02E01.Hello.Ms.Cobel.2160p.ATVP.WEB-DL.mkv")
    assert cli.main(drive.args(src, category="TVShows")) == 0
    assert_hardlinked(src, drive.tv / "Severance" / "Season 02" / "Severance - S02E01.mkv")


def test_episode_titles_from_metadata_lookup(drive):
    root = drive.downloads / "Show.Name.S01.720p"
    src = drive.make("Show.Name.S01.720p/Show.Name.S01E01E02.720p.mkv")
    cfg = OrganizerConfig(
        movies_dest=drive.movies, tv_dest=drive.tv,
        episode_lookup=lambda show: {(1, 1): "Pilot", (1, 2): "Who: Are/You?"},
    )
    report = organize(Torrent(root, name=root.name), cfg)
    assert report.media_type == "tv"
    assert_hardlinked(src, drive.tv / "Show Name" / "Season 01" / "Show Name - S01E01E02 - Pilot & Who AreYou.mkv")


# ---------------------------------------------------------------------------
# Linking semantics
# ---------------------------------------------------------------------------
def test_rerun_is_idempotent(drive):
    src = drive.make("Heat.1995.1080p.mkv")
    assert cli.main(drive.args(src)) == 0
    report = organize(Torrent(src, name=src.name), OrganizerConfig(drive.movies, drive.tv))
    assert [o.status.value for o in report.outcomes] == ["already-linked"]


def test_never_overwrites_without_force(drive):
    src = drive.make("Heat.1995.1080p.mkv", b"new")
    dst = drive.movies / "Heat (1995)" / "Heat (1995).mkv"
    dst.parent.mkdir(parents=True)
    dst.write_bytes(b"precious existing file")

    assert cli.main(drive.args(src)) == 0
    assert dst.read_bytes() == b"precious existing file"
    assert os.stat(src).st_ino != os.stat(dst).st_ino

    assert cli.main(drive.args(src, "--force")) == 0
    assert_hardlinked(src, dst)
    assert dst.read_bytes() == b"new"
    assert not list(dst.parent.glob(".*.tmp")), "temporary link left behind"


def test_dry_run_touches_nothing(drive):
    src = drive.make("Some.Show.S01.1080p/Some.Show.S01E01.mkv")
    drive.make("Heat.1995.1080p.mkv")
    assert cli.main(drive.args(src.parent, "--dry-run")) == 0
    assert cli.main(drive.args(drive.downloads / "Heat.1995.1080p.mkv", "--dry-run")) == 0
    assert not drive.kodi.exists()
    log_text = drive.log.read_text(encoding="utf-8")
    assert "[dry-run] would link" in log_text
    assert "Some Show - S01E01.mkv" in log_text


def _symlinks_supported(tmp_dir: Path) -> bool:
    if os.name != "nt":
        return True
    src = tmp_dir / ".sym_probe_src"
    dst = tmp_dir / ".sym_probe_dst"
    src.write_bytes(b"ok")
    try:
        os.symlink(src, dst)
        return True
    except OSError:
        return False
    finally:
        dst.unlink(missing_ok=True)
        src.unlink(missing_ok=True)


def test_exdev_falls_back_to_symlink(drive, monkeypatch):
    if not _symlinks_supported(drive.downloads):
        pytest.skip("OS user lacks symlink privilege on Windows")
    src = drive.make("Heat.1995.1080p.mkv")

    def cross_device(*_a, **_k):
        raise OSError(errno.EXDEV, os.strerror(errno.EXDEV))

    monkeypatch.setattr(linker.os, "link", cross_device)
    assert cli.main(drive.args(src)) == 0

    dst = drive.movies / "Heat (1995)" / "Heat (1995).mkv"
    assert dst.is_symlink()
    assert dst.resolve() == src.resolve()
    assert dst.read_bytes() == src.read_bytes()
    assert "falling back to symlink" in drive.log.read_text(encoding="utf-8")


def test_other_link_errors_are_reported_not_symlinked(drive, monkeypatch):
    src = drive.make("Heat.1995.1080p.mkv")

    def denied(*_a, **_k):
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(linker.os, "link", denied)
    assert cli.main(drive.args(src)) == 1
    assert drive.library_files() == []


def test_clean_orphans_removes_links_for_deleted_torrents(drive):
    keep = drive.make("Heat.1995.1080p.mkv")
    gone = drive.make("Alien.1979.1080p.mkv")
    assert cli.main(drive.args(keep)) == 0
    assert cli.main(drive.args(gone)) == 0
    manual = drive.movies / "Manual (2000)" / "Manual (2000).mkv"
    manual.parent.mkdir(parents=True)
    manual.write_bytes(b"added by hand")

    gone.unlink()  # torrent removed with data in qBittorrent
    assert cli.main(drive.args(keep, "--clean-orphans")) == 0

    assert not (drive.movies / "Alien (1979)").exists()
    assert (drive.movies / "Heat (1995)" / "Heat (1995).mkv").exists()
    assert manual.exists(), "unmapped files must never be deleted"


# ---------------------------------------------------------------------------
# macOS / CLI edge cases
# ---------------------------------------------------------------------------
def test_unmounted_volume_exits_cleanly(drive):
    src = drive.make("Heat.1995.1080p.mkv")
    rc = cli.main(drive.args(src, "--volume", "/Volumes/__kmo_definitely_not_mounted__"))
    assert rc == 0
    assert not drive.kodi.exists()
    assert "is not mounted" in drive.log.read_text(encoding="utf-8")


@pytest.mark.skipif(os.name == "nt", reason="macOS /Volumes auto-detection")
def test_unmounted_volume_autodetected_from_kodi_root(drive):
    src = drive.make("Heat.1995.1080p.mkv")
    args = drive.args(src)
    args[args.index("--kodi-root") + 1] = "/Volumes/__kmo_missing_drive__/Kodi"
    assert cli.main(args) == 0
    assert "/Volumes/__kmo_missing_drive__ is not mounted" in drive.log.read_text()
    assert not Path("/Volumes/__kmo_missing_drive__").exists()


def test_content_path_from_save_path_and_name(drive):
    src = drive.make("Heat.1995.1080p.mkv")
    args = drive.args(src)
    args[args.index("--content-path") + 1] = ""  # only %D + %N available
    assert cli.main(args) == 0
    assert_hardlinked(src, drive.movies / "Heat (1995)" / "Heat (1995).mkv")


def test_missing_content_path_is_not_fatal(drive):
    assert cli.main(drive.args(drive.downloads / "does-not-exist")) == 0
    assert "does not exist" in drive.log.read_text(encoding="utf-8")


def test_missing_kodi_root_is_usage_error(drive):
    src = drive.make("Heat.1995.1080p.mkv")
    args = drive.args(src)
    i = args.index("--kodi-root")
    del args[i:i + 2]
    assert cli.main(args) == 2


def test_config_file_supplies_kodi_root(drive, tmp_path):
    src = drive.make("Heat.1995.1080p.mkv")
    config = tmp_path / "config.toml"
    config.write_text(f'kodi_root = "{drive.kodi.as_posix()}"\nfetch_metadata = false\n')
    args = drive.args(src)
    i = args.index("--kodi-root")
    del args[i:i + 2]
    assert cli.main([*args, "--config", str(config)]) == 0
    assert_hardlinked(src, drive.movies / "Heat (1995)" / "Heat (1995).mkv")


def test_rotating_log_file_is_written(drive):
    src = drive.make("Heat.1995.1080p.mkv")
    cli.main(drive.args(src))
    text = drive.log.read_text(encoding="utf-8")
    assert "kodi-organize" in text and "Hardlinked:" in text and "Finished:" in text


@pytest.mark.skipif(os.name == "nt", reason="macOS /Volumes detection")
def test_volume_root_detection(monkeypatch):
    from kodi_media_organizer import platform_mac as pm

    assert pm.volume_root("/Volumes/MediaDrive/Kodi/Movies") == Path("/Volumes/MediaDrive")
    assert pm.volume_root("/Users/me/Downloads") is None
    monkeypatch.setattr(pm.os.path, "ismount", lambda p: str(p) == "/Volumes/MediaDrive")
    assert pm.unmounted_volumes(["/Volumes/MediaDrive/Kodi", "/Volumes/MediaDrive/Downloads/x"]) == []
    assert pm.unmounted_volumes(["/Volumes/Other/Kodi"]) == [Path("/Volumes/Other")]


def test_orphan_cleanup_runs_automatically_on_every_download(drive):
    """Deleting an old movie or TV torrent automatically cleans its Kodi link on the next download."""
    old_movie = drive.make("Alien.1979.1080p.mkv")
    old_ep = drive.make("Severance.S01.1080p/Severance.S01E01.mkv")
    assert cli.main(drive.args(old_movie)) == 0
    assert cli.main(drive.args(old_ep.parent)) == 0

    # Leave Finder .DS_Store and AppleDouble ._* litter in the old folders
    (drive.movies / "Alien (1979)" / ".DS_Store").write_bytes(b"junk")
    (drive.tv / "Severance" / "Season 01" / "._Severance - S01E01.mkv").write_bytes(b"junk")

    # Simulate deleting both torrents + data in qBittorrent
    old_movie.unlink()
    old_ep.unlink()

    # Next unrelated download arrives — no --clean-orphans flag needed!
    new_movie = drive.make("Heat.1995.1080p.mkv")
    assert cli.main(drive.args(new_movie)) == 0

    assert not (drive.movies / "Alien (1979)").exists()
    assert not (drive.tv / "Severance").exists()
    assert_hardlinked(new_movie, drive.movies / "Heat (1995)" / "Heat (1995).mkv")


def test_no_clean_orphans_flag_skips_cleanup(drive):
    old_movie = drive.make("Alien.1979.1080p.mkv")
    assert cli.main(drive.args(old_movie)) == 0
    old_movie.unlink()

    new_movie = drive.make("Heat.1995.1080p.mkv")
    assert cli.main(drive.args(new_movie, "--no-clean-orphans")) == 0
    assert (drive.movies / "Alien (1979)" / "Alien (1979).mkv").exists()


def test_broken_symlinks_are_cleaned_automatically(drive, monkeypatch):
    if not _symlinks_supported(drive.downloads):
        pytest.skip("OS user lacks symlink privilege on Windows")
    src = drive.make("Alien.1979.1080p.mkv")
    monkeypatch.setattr(linker.os, "link", lambda *_: (_ for _ in ()).throw(OSError(errno.EXDEV, "EXDEV")))
    assert cli.main(drive.args(src)) == 0
    dst = drive.movies / "Alien (1979)" / "Alien (1979).mkv"
    assert dst.is_symlink()

    src.unlink()
    assert cli.main(["--cleanup-only", "--kodi-root", str(drive.kodi),
                     "--log-file", str(drive.log), "--lock-file", str(drive.lock)]) == 0
    assert not (drive.movies / "Alien (1979)").exists()


def test_rebuild_mappings_recovers_orphan_tracking(drive):
    src = drive.make("Heat.1995.1080p.mkv")
    assert cli.main(drive.args(src)) == 0
    mapping_file = drive.movies / ".organizer_links_movies.json"
    mapping_file.unlink()  # simulate lost mapping file

    assert cli.main(["--rebuild-mappings", "--downloads-dir", str(drive.downloads),
                     "--kodi-root", str(drive.kodi), "--log-file", str(drive.log),
                     "--lock-file", str(drive.lock)]) == 0
    assert mapping_file.exists()

    src.unlink()
    assert cli.main(["--cleanup-only", "--kodi-root", str(drive.kodi),
                     "--log-file", str(drive.log), "--lock-file", str(drive.lock)]) == 0
    assert not (drive.movies / "Heat (1995)").exists()


def test_superseded_link_is_migrated_cleanly(drive):
    root = drive.downloads / "Show.Name.S01.1080p"
    src = drive.make("Show.Name.S01.1080p/Show.Name.S01E01.mkv")

    # First run without metadata
    organize(Torrent(root, name=root.name), OrganizerConfig(drive.movies, drive.tv, fetch_metadata=False))
    old_dst = drive.tv / "Show Name" / "Season 01" / "Show Name - S01E01.mkv"
    assert old_dst.exists()

    # Second run with metadata -> old link is automatically replaced by the titled one
    organize(
        Torrent(root, name=root.name),
        OrganizerConfig(drive.movies, drive.tv, episode_lookup=lambda _: {(1, 1): "Pilot"}),
    )
    new_dst = drive.tv / "Show Name" / "Season 01" / "Show Name - S01E01 - Pilot.mkv"
    assert not old_dst.exists()
    assert_hardlinked(src, new_dst)


def test_forced_and_sdh_subtitles_coexist_without_collision(drive):
    root = "Dune.Part.Two.2024.2160p.WEB-DL"
    drive.make(f"{root}/Dune.Part.Two.2024.2160p.mkv")
    s_en = drive.make(f"{root}/Subs/English.srt")
    s_forced = drive.make(f"{root}/Subs/English.Forced.srt")
    s_sdh = drive.make(f"{root}/Subs/English.SDH.srt")
    s_ro = drive.make(f"{root}/Subs/Romanian.srt")

    assert cli.main(drive.args(drive.downloads / root)) == 0
    folder = drive.movies / "Dune Part Two (2024)"
    assert_hardlinked(s_en, folder / "Dune Part Two (2024).en.srt")
    assert_hardlinked(s_forced, folder / "Dune Part Two (2024).en.forced.srt")
    assert_hardlinked(s_sdh, folder / "Dune Part Two (2024).en.sdh.srt")
    assert_hardlinked(s_ro, folder / "Dune Part Two (2024).ro.srt")


def test_wait_for_settle_waits_for_qb_rename(drive):
    import threading
    import time
    from kodi_media_organizer.platform_mac import wait_for_settle

    folder = drive.downloads / "Movie.2024.1080p"
    part = drive.make("Movie.2024.1080p/Movie.2024.1080p.mkv.!qB")

    def finish():
        time.sleep(0.15)
        part.rename(folder / "Movie.2024.1080p.mkv")

    t = threading.Thread(target=finish)
    t.start()
    try:
        assert wait_for_settle(folder, timeout=2.0, poll=0.05) is True
        assert (folder / "Movie.2024.1080p.mkv").exists()
    finally:
        t.join()


def test_doctor_succeeds_and_prints_command(drive, capsys):
    rc = cli.main(["--doctor", "--kodi-root", str(drive.kodi), "--downloads-dir", str(drive.downloads),
                   "--no-log-file"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Hardlink probe succeeded (shared inode: True)" in out
    assert "same volume" in out
    assert '--content-path "%F"' in out


def test_kodi_rpc_triggers_scan_and_clean(drive, monkeypatch):
    import json as _json

    calls = []

    class FakeResp:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): pass

    def fake_urlopen(req, timeout=3.0):
        calls.append(_json.loads(req.data.decode())["method"])
        return FakeResp()

    from kodi_media_organizer import platform_mac as pm
    monkeypatch.setattr(pm.urllib.request, "urlopen", fake_urlopen)

    old = drive.make("Alien.1979.1080p.mkv")
    assert cli.main(drive.args(old)) == 0
    old.unlink()

    new = drive.make("Heat.1995.1080p.mkv")
    assert cli.main(drive.args(new, "--kodi-rpc-url", "http://127.0.0.1:8080/jsonrpc")) == 0
    assert calls == ["VideoLibrary.Scan", "VideoLibrary.Clean"]


def test_bdmv_bluray_selects_largest_main_feature(drive):
    root = "Oppenheimer.2023.2160p.UHD.BluRay.HEVC.TrueHD.7.1-PlayBD"
    menu = drive.make(f"{root}/BDMV/STREAM/00000.m2ts", content=b"menu" * 10)
    main = drive.make(f"{root}/BDMV/STREAM/00001.m2ts", content=b"mainfeature" * 500)
    drive.make(f"{root}/BDMV/CLIPINF/00001.clpi", content=b"clipinf")
    drive.make(f"{root}/CERTIFICATE/id.bdmv", content=b"cert")

    assert cli.main(drive.args(drive.downloads / root)) == 0
    dst = drive.movies / "Oppenheimer (2023)" / "Oppenheimer (2023).m2ts"
    assert_hardlinked(main, dst)
    assert os.stat(dst).st_ino != os.stat(menu).st_ino


def test_collision_prefers_largest_video_and_subtitle(drive):
    root = "Dune.Part.Two.2024.2160p.WEB-DL-PlayWEB"
    bonus = drive.make(f"{root}/01_Bonus_Intro.2024.mkv", content=b"small")
    movie = drive.make(f"{root}/Dune.Part.Two.2024.2160p.mkv", content=b"fullmovie" * 500)
    sub_stub = drive.make(f"{root}/Subs/2_English.srt", content=b"1\n00:00:01 --> 00:00:02\nHi\n")
    sub_full = drive.make(f"{root}/Subs/3_English.srt", content=b"full subtitle track\n" * 200)

    assert cli.main(drive.args(drive.downloads / root)) == 0
    folder = drive.movies / "Dune Part Two (2024)"
    assert_hardlinked(movie, folder / "Dune Part Two (2024).mkv")
    assert_hardlinked(sub_full, folder / "Dune Part Two (2024).en.srt")
    assert os.stat(folder / "Dune Part Two (2024).mkv").st_ino != os.stat(bonus).st_ino
    assert os.stat(folder / "Dune Part Two (2024).en.srt").st_ino != os.stat(sub_stub).st_ino


def test_filelist_miniseries_and_romanian_categories(drive):
    root = "Chernobyl.2019.Mini-Series.1080p.BluRay-PlayHD"
    p1 = drive.make(f"{root}/Chernobyl.Part.1.1080p.mkv")
    p2 = drive.make(f"{root}/Chernobyl.Part.2.1080p.mkv")
    ro = drive.make(f"{root}/Subs/Part.1/Romana.srt")

    assert cli.main(drive.args(drive.downloads / root, "--category", "Seriale")) == 0
    season = drive.tv / "Chernobyl" / "Season 01"
    assert_hardlinked(p1, season / "Chernobyl - S01E01.mkv")
    assert_hardlinked(p2, season / "Chernobyl - S01E02.mkv")
    assert_hardlinked(ro, season / "Chernobyl - S01E01.ro.srt")


def test_packed_rar_release_warns_cleanly(drive):
    root = "Some.Scene.Movie.2024.1080p-GROUP"
    drive.make(f"{root}/movie.rar", content=b"Rar!")
    drive.make(f"{root}/movie.r00", content=b"part0")

    report = organize(
        Torrent(drive.downloads / root, name=root),
        OrganizerConfig(drive.movies, drive.tv, fetch_metadata=False),
    )
    assert report.has_archives is True
    assert report.outcomes == []
    assert "packed-archives=yes" in report.summary()


def test_mapping_backup_recovers_from_corrupted_json(drive):
    m1 = drive.make("Heat.1995.1080p.mkv")
    m2 = drive.make("Alien.1979.1080p.mkv")
    assert cli.main(drive.args(m1)) == 0
    assert cli.main(drive.args(m2)) == 0

    map_path = linker.mapping_path(drive.movies, "movies")
    bak_path = linker.mapping_backup_path(map_path)
    assert bak_path.exists()

    # Simulate USB-C disconnect truncating the primary mapping JSON mid-write
    map_path.write_text("{corrupt truncated", encoding="utf-8")
    recovered = linker.load_mapping(map_path)
    assert len(recovered) >= 1


def test_clean_orphans_mass_wipe_circuit_breaker_and_force_clean(drive):
    sources = [drive.make(f"Movie.{i}.202{i % 5}.1080p.mkv") for i in range(1, 6)]
    for s in sources:
        assert cli.main(drive.args(s, "--no-clean-orphans")) == 0
    for s in sources:
        s.unlink()

    # All 5 sources vanished simultaneously -> circuit-breaker protects the Kodi library
    removed = linker.clean_orphans(drive.movies, "movies")
    assert removed == 0
    assert (drive.movies / "Movie 1 (2021)" / "Movie 1 (2021).mkv").exists()

    # --force-clean explicitly overrides when the user genuinely cleared Downloads
    assert cli.main([
        "--cleanup-only", "--force-clean",
        "--kodi-root", str(drive.kodi),
        "--log-file", str(drive.log), "--lock-file", str(drive.lock),
    ]) == 0
    assert not (drive.movies / "Movie 1 (2021)").exists()


def test_tvmaze_disk_cache_and_429_retry(tmp_path, monkeypatch):
    import io
    import json as _json
    import urllib.error
    from kodi_media_organizer import metadata

    metadata.clear_cache()
    cache_file = tmp_path / "tvmaze_cache.json"
    calls = {"n": 0}

    class FakeResp:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self):
            return _json.dumps({
                "name": "Severance",
                "_embedded": {"episodes": [{"season": 1, "number": 1, "name": "Good News About Hell"}]},
            }).encode("utf-8")

    def fake_urlopen(req, timeout=10.0):
        calls["n"] += 1
        if calls["n"] == 1:
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {"Retry-After": "0.01"}, io.BytesIO(b""))
        return FakeResp()

    monkeypatch.setattr(metadata.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(metadata.time, "sleep", lambda _: None)

    ep_map = metadata.get_show_episodes("Severance", cache_path=cache_file)
    assert ep_map == {(1, 1): "Good News About Hell"}
    assert calls["n"] == 2  # 429 then 200
    assert cache_file.exists()

    # Clear in-memory cache; next run must hit disk cache with ZERO network calls
    metadata.clear_cache()
    ep_map2 = metadata.get_show_episodes("Severance", cache_path=cache_file)
    assert ep_map2 == {(1, 1): "Good News About Hell"}
    assert calls["n"] == 2


def test_transmission_env_and_deluge_args_and_hooks(drive, monkeypatch, tmp_path):
    # 1. Transmission hook via TR_TORRENT_* environment variables
    m = drive.make("Inception.2010.2160p.WEB-DL-PlayWEB.mkv")
    monkeypatch.setenv("TR_TORRENT_DIR", str(drive.downloads))
    monkeypatch.setenv("TR_TORRENT_NAME", m.name)
    monkeypatch.setenv("TR_TORRENT_LABELS", "Filme,FileList")
    assert cli.main([
        "--kodi-root", str(drive.kodi), "--no-metadata",
        "--log-file", str(drive.log), "--lock-file", str(drive.lock),
    ]) == 0
    assert_hardlinked(m, drive.movies / "Inception (2010)" / "Inception (2010).mkv")

    # 2. Deluge Execute plugin via --deluge-args ID NAME SAVE_PATH
    monkeypatch.delenv("TR_TORRENT_DIR")
    monkeypatch.delenv("TR_TORRENT_NAME")
    monkeypatch.delenv("TR_TORRENT_LABELS")
    ep_dir = drive.downloads / "Andor.S01.1080p-PlayWEB"
    ep = drive.make("Andor.S01.1080p-PlayWEB/Andor.S01E01.1080p.mkv")
    assert cli.main([
        "--deluge-args", "abc123", ep_dir.name, str(drive.downloads),
        "--kodi-root", str(drive.kodi), "--no-metadata",
        "--log-file", str(drive.log), "--lock-file", str(drive.lock),
    ]) == 0
    assert_hardlinked(ep, drive.tv / "Andor" / "Season 01" / "Andor - S01E01.mkv")

    # 3. LaunchAgent plist contains StartOnMount + WatchPaths
    from kodi_media_organizer import platform_mac as pm
    plist_file = tmp_path / "com.kodi-media-organizer.sync.plist"
    written, _ = pm.install_launchagent(
        Path("/usr/local/bin/kodi-organize"),
        drive.kodi,
        drive.downloads,
        plist_path=plist_file,
        load=False,
    )
    assert written == plist_file and plist_file.exists()
    import plistlib
    parsed = plistlib.loads(plist_file.read_bytes())
    assert parsed["StartOnMount"] is True
    assert parsed["WatchPaths"] == [str(drive.downloads)]
    assert "--sync-all" in parsed["ProgramArguments"]


def test_unmounted_queues_pending_and_sync_all_drains_it(drive, monkeypatch):
    from kodi_media_organizer import platform_mac as pm

    m1 = drive.make("Heat.1995.1080p.mkv")
    m2 = drive.make("Alien.1979.1080p.mkv")

    # Simulate SSD unmounted during first torrent completion -> queued in pending_queue.json
    unmounted_vol = Path("Z:\\") if os.name == "nt" else Path("/Volumes/DisconnectedSSD")
    assert cli.main(drive.args(m1, "--volume", str(unmounted_vol))) == 0
    assert not (drive.movies / "Heat (1995)").exists()
    assert len(pm.load_pending()) == 1

    # Now SSD is reconnected -> --sync-all drains pending queue AND organizes m2
    assert cli.main([
        "--sync-all",
        "--downloads-dir", str(drive.downloads),
        "--kodi-root", str(drive.kodi),
        "--no-metadata",
        "--log-file", str(drive.log),
        "--lock-file", str(drive.lock),
    ]) == 0
    assert pm.load_pending() == []
    assert_hardlinked(m1, drive.movies / "Heat (1995)" / "Heat (1995).mkv")
    assert_hardlinked(m2, drive.movies / "Alien (1979)" / "Alien (1979).mkv")


def test_storage_report_duplicates_and_self_test_cli(drive, capsys):
    # Create two releases of the same movie (1080p + 2160p) to verify duplicate audit
    drive.make("Dune.Part.Two.2024.1080p.WEB-DL-PlayWEB/Dune.Part.Two.2024.1080p.mkv", content=b"a" * 2048)
    drive.make("Dune.Part.Two.2024.2160p.REMUX-PlayBD/Dune.Part.Two.2024.2160p.mkv", content=b"b" * 8192)
    assert cli.main([
        "--sync-all",
        "--downloads-dir", str(drive.downloads),
        "--kodi-root", str(drive.kodi),
        "--no-metadata", "--no-log-file", "--lock-file", str(drive.lock),
    ]) == 0

    rc = cli.main([
        "--storage-report",
        "--downloads-dir", str(drive.downloads),
        "--kodi-root", str(drive.kodi),
        "--no-log-file",
    ])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Duplicate releases detected" in out
    assert "Dune Part Two (2024)" in out
    assert "Hardlink savings:" in out

    # Live --self-test runs cleanly and leaves zero sandbox files behind
    rc2 = cli.main(["--self-test", "--kodi-root", str(drive.kodi), "--no-log-file"])
    assert rc2 == 0
    out2 = capsys.readouterr().out
    assert "[OK] Movie + RO subtitle linked" in out2
    assert "[OK] Auto-cleanup removed deleted movie links" in out2
    assert not list(drive.kodi.glob(".kmo-selftest-*"))


def test_storage_advisor_recommends_external_for_small_internal_drive(monkeypatch):
    from kodi_media_organizer import platform_mac as pm

    ext_vol = Path("E:\\") if os.name == "nt" else Path("/Volumes/FastNVMe")
    monkeypatch.setattr(pm, "mounted_external_volumes", lambda: [ext_vol])

    def fake_usage(p):
        if str(p).startswith(str(ext_vol)):
            return pm.DiskUsage(total=2 * 1024**4, used=400 * 1024**3, free=1600 * 1024**3)
        # Simulate a 256 GB MacBook / laptop (<= 500 GB)
        return pm.DiskUsage(total=256 * 1024**3, used=180 * 1024**3, free=76 * 1024**3)

    monkeypatch.setattr(pm, "disk_usage_info", fake_usage)
    monkeypatch.setattr(pm, "volume_fstype", lambda v, use_cache=True: "ntfs" if os.name == "nt" else "apfs")

    targets, advice = pm.discover_storage_targets()
    assert len(targets) == 2
    assert targets[0].kind == "external"
    assert targets[0].recommended is True
    assert targets[1].kind == "local"
    assert targets[1].recommended is False
    assert "≤ 500 GB" in advice


def test_all_client_guides_render_valid_rich_markup(tmp_path):
    from rich.text import Text
    from kodi_media_organizer import guides

    exe = tmp_path / "kodi-organize"
    kodi = tmp_path / "Media" / "Kodi"
    for cid in guides.CLIENT_ORDER:
        lines = guides.render_setup_guide_lines(
            client_id=cid,
            exe=exe,
            kodi_root=kodi,
            downloads_dir=tmp_path / "Media" / "Downloads",
            movies_dest=kodi / "Movies",
            tv_dest=kodi / "TV Shows",
            storage_targets=[],
            storage_advice="Test storage advice",
            ssd_ok=True,
            path_ok=True,
        )
        assert lines
        for line in lines:
            # Raises MarkupError if any Rich tag is unbalanced
            Text.from_markup(line)

