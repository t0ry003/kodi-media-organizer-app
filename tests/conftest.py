from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_env(tmp_path_factory, monkeypatch):
    """Keep tests away from real home/AppData/Logs and KODI_ORGANIZER_* settings."""
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
    for key in list(os.environ):
        if key.startswith(("KODI_ORGANIZER_", "TR_TORRENT_")):
            monkeypatch.delenv(key)
    yield home


class Drive:
    """A fake external drive: <tmp>/Volumes/MediaDrive/{Downloads,Kodi}."""

    def __init__(self, root: Path):
        self.root = root
        self.downloads = root / "Downloads"
        self.kodi = root / "Kodi"
        self.movies = self.kodi / "Movies"
        self.tv = self.kodi / "TV Shows"
        self.log = root.parent.parent / "kodi-media-organizer.log"
        self.lock = root.parent.parent / "hook.lock"
        self.downloads.mkdir(parents=True)

    def make(self, rel: str, content: bytes | None = None) -> Path:
        path = self.downloads / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if content is not None else f"data:{rel}".encode())
        return path

    def args(self, content: Path | str, *extra: str, name: str | None = None, category: str = "") -> list[str]:
        content = Path(content)
        return [
            "--content-path", str(content),
            "--name", name if name is not None else content.name,
            "--category", category,
            "--save-path", str(content.parent),
            "--kodi-root", str(self.kodi),
            "--log-file", str(self.log),
            "--lock-file", str(self.lock),
            "--no-metadata",
            "--settle-timeout", "0",
            *extra,
        ]

    def library_files(self) -> list[str]:
        if not self.kodi.exists():
            return []
        return sorted(
            p.relative_to(self.kodi).as_posix()
            for p in self.kodi.rglob("*")
            if (p.is_file() or p.is_symlink()) and not p.name.startswith(".organizer_links_")
        )


@pytest.fixture
def drive(tmp_path) -> Drive:
    return Drive(tmp_path / "Volumes" / "MediaDrive")


def assert_hardlinked(src: Path, dst: Path) -> None:
    assert dst.exists(), dst
    assert not dst.is_symlink(), f"{dst} is a symlink, expected a hardlink"
    s, d = os.stat(src), os.stat(dst)
    assert s.st_ino == d.st_ino, f"inode mismatch {src} ({s.st_ino}) vs {dst} ({d.st_ino})"
    assert s.st_dev == d.st_dev
    assert d.st_nlink >= 2
