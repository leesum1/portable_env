import hashlib
import os
import tarfile
from pathlib import Path

import pytest

from red_env.packaging.reproducible import write_reproducible_tarball


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree(root: Path) -> Path:
    (root / "bin").mkdir(parents=True)
    (root / "bin" / "fzf").write_text("#!/bin/sh\n", encoding="utf-8")
    (root / "bin" / "fzf").chmod(0o755)
    (root / "configs").mkdir()
    (root / "configs" / "zshrc").write_text("export A=1\n", encoding="utf-8")
    (root / "configs" / "zshrc").chmod(0o644)
    (root / "empty").mkdir()
    return root


def test_identical_trees_produce_identical_bytes(tmp_path: Path):
    first = _tree(tmp_path / "one")
    second = _tree(tmp_path / "two")

    # Different timestamps and ownership must not leak into the archive.
    for root in (first, second):
        for path in root.rglob("*"):
            os.utime(path, (1_000_000, 1_000_000))
    os.utime(second / "bin" / "fzf", (2_000_000, 2_000_000))

    write_reproducible_tarball(first, tmp_path / "one.tar.gz")
    write_reproducible_tarball(second, tmp_path / "two.tar.gz")

    assert _sha256(tmp_path / "one.tar.gz") == _sha256(tmp_path / "two.tar.gz")


def test_rewriting_the_same_tree_is_byte_identical(tmp_path: Path):
    root = _tree(tmp_path / "bundle")
    write_reproducible_tarball(root, tmp_path / "a.tar.gz")

    os.utime(root / "bin" / "fzf", (3_000_000, 3_000_000))
    write_reproducible_tarball(root, tmp_path / "b.tar.gz")

    assert _sha256(tmp_path / "a.tar.gz") == _sha256(tmp_path / "b.tar.gz")


def test_member_metadata_is_normalised(tmp_path: Path):
    root = _tree(tmp_path / "bundle")
    write_reproducible_tarball(root, tmp_path / "out.tar.gz")

    with tarfile.open(tmp_path / "out.tar.gz") as archive:
        members = {member.name: member for member in archive.getmembers()}

    assert members["red_env_offline"].isdir()
    assert members["red_env_offline"].mode == 0o755
    assert members["red_env_offline/empty"].isdir()
    assert members["red_env_offline/bin/fzf"].mode == 0o755
    assert members["red_env_offline/configs/zshrc"].mode == 0o644

    for member in members.values():
        assert member.mtime == 0
        assert member.uid == 0
        assert member.gid == 0
        assert member.uname == "root"
        assert member.gname == "root"


def test_members_are_sorted_and_parents_precede_children(tmp_path: Path):
    root = _tree(tmp_path / "bundle")
    write_reproducible_tarball(root, tmp_path / "out.tar.gz")

    with tarfile.open(tmp_path / "out.tar.gz") as archive:
        names = [member.name for member in archive.getmembers()]

    assert names == [
        "red_env_offline",
        "red_env_offline/bin",
        "red_env_offline/bin/fzf",
        "red_env_offline/configs",
        "red_env_offline/configs/zshrc",
        "red_env_offline/empty",
    ]


def test_symlinks_are_preserved(tmp_path: Path):
    root = _tree(tmp_path / "bundle")
    (root / "bin" / "fd-link").symlink_to("fzf")

    write_reproducible_tarball(root, tmp_path / "out.tar.gz")

    with tarfile.open(tmp_path / "out.tar.gz") as archive:
        member = archive.getmember("red_env_offline/bin/fd-link")

    assert member.issym()
    assert member.linkname == "fzf"
    assert member.mtime == 0


def test_gzip_header_carries_no_timestamp_or_name(tmp_path: Path):
    root = _tree(tmp_path / "bundle")
    write_reproducible_tarball(root, tmp_path / "out.tar.gz")

    header = (tmp_path / "out.tar.gz").read_bytes()[:10]

    assert header[:2] == b"\x1f\x8b"
    assert header[4:8] == b"\x00\x00\x00\x00"
    assert header[3] & 0x08 == 0  # FNAME flag unset


def test_source_date_epoch_is_honoured(tmp_path: Path, monkeypatch):
    root = _tree(tmp_path / "bundle")
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1700000000")

    write_reproducible_tarball(root, tmp_path / "out.tar.gz")

    with tarfile.open(tmp_path / "out.tar.gz") as archive:
        assert {member.mtime for member in archive.getmembers()} == {1700000000}


def test_invalid_source_date_epoch_is_rejected(tmp_path: Path, monkeypatch):
    root = _tree(tmp_path / "bundle")
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "yesterday")

    with pytest.raises(ValueError, match="SOURCE_DATE_EPOCH must be an integer"):
        write_reproducible_tarball(root, tmp_path / "out.tar.gz")
