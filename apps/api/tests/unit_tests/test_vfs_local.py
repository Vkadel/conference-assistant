"""Unit tests for `LocalVfsBackend`."""

from pathlib import Path

import pytest
from confitt_api.vfs import LocalVfsBackend
from confitt_api.vfs.local import VfsPathError


def test_write_read_roundtrip(tmp_path: Path) -> None:
    vfs = LocalVfsBackend(tmp_path)
    vfs.write("foo/bar.txt", b"hello")
    assert vfs.read("foo/bar.txt") == b"hello"
    assert (tmp_path / "foo" / "bar.txt").exists()


def test_exists_returns_false_for_missing(tmp_path: Path) -> None:
    vfs = LocalVfsBackend(tmp_path)
    assert vfs.exists("nope.txt") is False


def test_path_traversal_blocked(tmp_path: Path) -> None:
    vfs = LocalVfsBackend(tmp_path)
    with pytest.raises(VfsPathError):
        vfs.read("../escape.txt")


def test_path_traversal_blocked_on_write(tmp_path: Path) -> None:
    vfs = LocalVfsBackend(tmp_path)
    with pytest.raises(VfsPathError):
        vfs.write("../escape.txt", b"x")


def test_exists_does_not_raise_on_traversal(tmp_path: Path) -> None:
    """`exists()` must swallow `VfsPathError` and just return False."""
    vfs = LocalVfsBackend(tmp_path)
    assert vfs.exists("../escape.txt") is False


def test_root_created_on_init(tmp_path: Path) -> None:
    target = tmp_path / "new-root"
    assert not target.exists()
    LocalVfsBackend(target)
    assert target.exists()
