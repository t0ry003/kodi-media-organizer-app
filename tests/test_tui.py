import asyncio
import os
import tomllib

import pytest
from conftest import assert_hardlinked

from kodi_media_organizer.organizer import OrganizerConfig
from kodi_media_organizer.tui import (
    KodiMediaTUI,
    initialize_workspace,
    install_to_path,
    scan_downloads_folder,
)


def test_initialize_workspace_creates_folders_and_config(tmp_path):
    drive_root = tmp_path / "MediaDrive"
    cfg_path = tmp_path / "config.toml"
    paths = initialize_workspace(drive_root, config_path=cfg_path)

    assert paths["downloads_dir"].is_dir()
    assert paths["movies_dest"].is_dir()
    assert paths["tv_dest"].is_dir()
    assert cfg_path.is_file()
    text = cfg_path.read_text(encoding="utf-8")
    parsed = tomllib.loads(text)
    assert parsed["clean_orphans"] is True
    assert parsed["kodi_root"] == str((drive_root / "Kodi").resolve())


def test_scan_downloads_folder_handles_flat_and_category_subfolders(drive):
    m1 = drive.make("Heat.1995.1080p.mkv")
    m2 = drive.make("Movies/Alien.1979.1080p.mkv")
    ep = drive.make("TV Shows/Severance.S01.1080p/Severance.S01E01.mkv")
    drive.make("Incomplete/Partial.2024.mkv")

    cfg = OrganizerConfig(movies_dest=drive.movies, tv_dest=drive.tv, fetch_metadata=False)
    linked, errors = scan_downloads_folder(drive.downloads, cfg)
    assert errors == 0
    assert linked == 3
    assert_hardlinked(m1, drive.movies / "Heat (1995)" / "Heat (1995).mkv")
    assert_hardlinked(m2, drive.movies / "Alien (1979)" / "Alien (1979).mkv")
    assert_hardlinked(ep, drive.tv / "Severance" / "Season 01" / "Severance - S01E01.mkv")
    assert not (drive.movies / "Partial (2024)").exists()


def test_tui_mounts_and_runs_organize_and_cleanup(drive, tmp_path):
    cfg_path = tmp_path / "config.toml"
    initialize_workspace(drive.root, config_path=cfg_path)
    src = drive.make("Heat.1995.1080p.mkv")

    async def run():
        app = KodiMediaTUI(config_path=cfg_path)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.click("#run_all")
            # Wait briefly for worker thread to finish
            for _ in range(40):
                if not app.busy:
                    break
                await asyncio.sleep(0.05)
            await pilot.pause()
            assert not app.busy
            assert_hardlinked(src, drive.movies / "Heat (1995)" / "Heat (1995).mkv")

            # Delete source and click Cleanup Only
            src.unlink()
            await pilot.click("#cleanup")
            for _ in range(40):
                if not app.busy:
                    break
                await asyncio.sleep(0.05)
            await pilot.pause()
            assert not (drive.movies / "Heat (1995)").exists()

    asyncio.run(run())


def test_tui_layout_has_no_sidebar_overflow_at_120x42(drive, tmp_path):
    cfg_path = tmp_path / "config.toml"
    initialize_workspace(drive.root, config_path=cfg_path)

    async def run():
        app = KodiMediaTUI(config_path=cfg_path)
        async with app.run_test(size=(120, 42)) as pilot:
            await pilot.pause()
            sb = app.query_one("#sidebar")
            assert sb.virtual_size.height <= sb.region.height
            for sel in ("#topbar", "#metrics", "#actions_box", "#info_box", "#brand_card", "#brand_logo", "#brand_meta", "#main_pane", "#log"):
                r = app.query_one(sel).region
                assert r.width > 0 and r.height > 0, f"{sel} collapsed"
            assert app.query_one("#brand_logo").region.height == 8
            assert app.query_one("#brand_meta").region.height == 3

    asyncio.run(run())


def test_unconfigured_tui_opens_setup_guide_tab(tmp_path):
    missing_cfg = tmp_path / "does_not_exist.toml"

    async def run():
        app = KodiMediaTUI(config_path=missing_cfg)
        async with app.run_test(size=(120, 34)) as pilot:
            await pilot.pause()
            assert app.query_one("#tabs").active == "tab_guide"

    asyncio.run(run())


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink + .zshrc PATH installer")
def test_install_to_path_creates_symlinks_and_updates_zshrc(tmp_path, monkeypatch):
    bin_dir = tmp_path / "local_bin"
    zshrc = tmp_path / ".zshrc"
    monkeypatch.setenv("PATH", "/usr/bin:/bin")

    linked, updated_rc = install_to_path(bin_dir=bin_dir, shell_rc=zshrc)
    assert "kodi-tui" in linked
    assert "kodi-organize" in linked
    assert (bin_dir / "kodi-tui").is_symlink()
    assert (bin_dir / "kodi-organize").is_symlink()
    assert updated_rc is True
    assert str(bin_dir) in zshrc.read_text()

    # Second run is idempotent and does not duplicate the export line
    _, updated_again = install_to_path(bin_dir=bin_dir, shell_rc=zshrc)
    assert updated_again is False


def test_tui_library_live_search_filter_and_ssd_space(drive, tmp_path):
    cfg_path = tmp_path / "config.toml"
    paths = initialize_workspace(drive.root, config_path=cfg_path)
    if os.name != "nt":
        assert paths["transmission_hook"].is_file()
        assert paths["deluge_hook"].is_file()

    drive.make("Heat.1995.1080p.mkv")
    drive.make("Severance.S01.1080p/Severance.S01E01.mkv")
    cfg = OrganizerConfig(movies_dest=drive.movies, tv_dest=drive.tv, fetch_metadata=False)
    scan_downloads_folder(drive.downloads, cfg)

    async def run():
        from textual.widgets import DataTable, Input, Static

        app = KodiMediaTUI(config_path=cfg_path)
        async with app.run_test(size=(120, 42)) as pilot:
            await pilot.pause()
            # SSD free space telemetry should appear in #card_drive subtitle
            drive_sub = str(app.query_one("#card_drive_sub", Static).render())
            assert "free" in drive_sub

            # Switch to Library tab and verify live filtering
            app.query_one("#tabs").active = "tab_library"
            await pilot.pause()
            table = app.query_one("#library_table", DataTable)
            assert table.row_count == 2

            filter_input = app.query_one("#lib_filter", Input)
            filter_input.value = "Severance"
            await pilot.pause()
            assert table.row_count == 1
            assert "1 / 2" in str(app.query_one("#lib_count", Static).render())

            filter_input.value = ""
            await pilot.pause()
            assert table.row_count == 2

    asyncio.run(run())


def test_tui_interactive_guide_client_switcher_storage_tab_and_wizard(drive, tmp_path):
    cfg_path = tmp_path / "config.toml"
    initialize_workspace(drive.root, config_path=cfg_path, preferred_client="transmission")
    drive.make("Heat.1995.1080p.mkv", content=b"x" * 4096)
    scan_downloads_folder(drive.downloads, OrganizerConfig(drive.movies, drive.tv, fetch_metadata=False))

    async def run():
        from textual.widgets import DataTable, Static

        app = KodiMediaTUI(config_path=cfg_path)
        async with app.run_test(size=(120, 42)) as pilot:
            await pilot.pause()

            # 1. Storage tab renders telemetry bar + top space consumers table
            app.query_one("#tabs").active = "tab_storage"
            await pilot.pause()
            st_table = app.query_one("#storage_table", DataTable)
            assert st_table.row_count == 1
            st_summary = str(app.query_one("#storage_summary", Static).render())
            assert "1080p" in st_summary and "Saved" in st_summary

            # 2. Setup Guide interactive client menu switches & persists client choice
            app.query_one("#tabs").active = "tab_guide"
            await pilot.pause()
            assert app.selected_client == "transmission"
            await pilot.click("#client_qbittorrent")
            await pilot.pause()
            assert app.selected_client == "qbittorrent"
            parsed = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
            assert parsed["preferred_client"] == "qbittorrent"

            await pilot.click("#client_autosync")
            await pilot.pause()
            assert app.selected_client == "autosync"

            # 3. Guided Setup Wizard modal opens and dismisses cleanly
            await pilot.click("#guide_setup")
            await pilot.pause()
            assert len(app.screen_stack) == 2
            await pilot.press("escape")
            await pilot.pause()
            assert len(app.screen_stack) == 1

    asyncio.run(run())
