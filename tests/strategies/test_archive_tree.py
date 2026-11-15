import io
import tarfile
from pathlib import Path

import pytest

from red_env.manifest.models import PackageSpec, SourceSpec, StrategySpec
from red_env.strategies.archive_tree import apply_archive_tree


def test_apply_archive_tree_extracts_full_tree_with_stripped_prefix(tmp_path: Path):
    archive_path = tmp_path / "fish.tar.xz"
    bundle_root = tmp_path / "bundle"
    bundle_root.mkdir()

    with tarfile.open(archive_path, "w:xz") as archive:
        files = {
            "fish-4.6.0/bin/fish": b"#!/bin/sh\necho fish\n",
            "fish-4.6.0/share/fish/config.fish": b"set -g fish_greeting\n",
        }
        for name, payload in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            info.mode = 0o755 if name.endswith("/fish") else 0o644
            archive.addfile(info, io.BytesIO(payload))

    package = PackageSpec(
        id="fish",
        description="fish",
        profiles=["extended"],
        architectures=["x86_64"],
        source=SourceSpec(type="github_release", repo="fish-shell/fish-shell"),
        strategy=StrategySpec(
            type="archive_tree",
            extract={"target_dir": "fish", "strip_components": 1},
        ),
    )

    outputs = apply_archive_tree(package, archive_path, bundle_root, "x86_64")

    assert outputs == [
        bundle_root / "fish" / "bin" / "fish",
        bundle_root / "fish" / "share" / "fish" / "config.fish",
    ]
    assert (bundle_root / "fish" / "bin" / "fish").exists()
    assert (bundle_root / "fish" / "share" / "fish" / "config.fish").exists()


def _write_plugin_archive(archive_path: Path, entry: str) -> None:
    with tarfile.open(archive_path, "w:gz") as archive:
        payload = b"# plugin\n"
        info = tarfile.TarInfo(f"zsh-z-master/{entry}")
        info.size = len(payload)
        info.mode = 0o644
        archive.addfile(info, io.BytesIO(payload))


def _z_package(links: object = None) -> PackageSpec:
    extract: dict[str, object] = {
        "target_dir": "cache/oh-my-zsh/custom/plugins/z",
        "strip_components": 1,
    }
    if links is not None:
        extract["links"] = links
    return PackageSpec(
        id="oh-my-zsh-z",
        description="z plugin",
        profiles=["core"],
        architectures=["x86_64"],
        source=SourceSpec(type="github_archive", repo="agkozak/zsh-z"),
        strategy=StrategySpec(type="archive_tree", extract=extract),
    )


def test_apply_archive_tree_exposes_a_plugin_entry_point_under_its_expected_name(tmp_path: Path):
    archive_path = tmp_path / "z.tar.gz"
    bundle_root = tmp_path / "bundle"
    bundle_root.mkdir()
    _write_plugin_archive(archive_path, "zsh-z.plugin.zsh")

    apply_archive_tree(
        _z_package(links={"z.plugin.zsh": "zsh-z.plugin.zsh"}),
        archive_path,
        bundle_root,
        "x86_64",
    )

    plugin_dir = bundle_root / "cache" / "oh-my-zsh" / "custom" / "plugins" / "z"
    link = plugin_dir / "z.plugin.zsh"
    assert link.is_symlink()
    assert link.readlink() == Path("zsh-z.plugin.zsh")
    assert link.exists()


def test_apply_archive_tree_rejects_a_link_to_a_missing_file(tmp_path: Path):
    archive_path = tmp_path / "z.tar.gz"
    bundle_root = tmp_path / "bundle"
    bundle_root.mkdir()
    _write_plugin_archive(archive_path, "zsh-z.plugin.zsh")

    with pytest.raises(ValueError, match="does not exist in the extracted tree"):
        apply_archive_tree(
            _z_package(links={"z.plugin.zsh": "missing.plugin.zsh"}),
            archive_path,
            bundle_root,
            "x86_64",
        )


def test_apply_archive_tree_rejects_a_malformed_links_table(tmp_path: Path):
    archive_path = tmp_path / "z.tar.gz"
    bundle_root = tmp_path / "bundle"
    bundle_root.mkdir()
    _write_plugin_archive(archive_path, "zsh-z.plugin.zsh")

    with pytest.raises(ValueError, match="expects extract.links to be a table"):
        apply_archive_tree(
            _z_package(links=["z.plugin.zsh"]),
            archive_path,
            bundle_root,
            "x86_64",
        )


def _standalone_python_archive(archive_path: Path) -> None:
    with tarfile.open(archive_path, "w:gz") as archive:
        payload = b"#!/bin/sh\necho python\n"
        info = tarfile.TarInfo("python/bin/python3.12")
        info.size = len(payload)
        info.mode = 0o755
        archive.addfile(info, io.BytesIO(payload))
        link = tarfile.TarInfo("python/bin/python3")
        link.type = tarfile.SYMTYPE
        link.linkname = "python3.12"
        archive.addfile(link)


def _python_package() -> PackageSpec:
    return PackageSpec(
        id="python",
        description="python",
        profiles=["core"],
        architectures=["x86_64"],
        source=SourceSpec(type="github_release", repo="astral-sh/python-build-standalone"),
        strategy=StrategySpec(type="archive_tree", extract={"target_dir": "python", "strip_components": 1}),
    )


def test_apply_archive_tree_keeps_symlinked_entry_points(tmp_path: Path):
    archive_path = tmp_path / "python.tar.gz"
    bundle_root = tmp_path / "bundle"
    bundle_root.mkdir()
    _standalone_python_archive(archive_path)

    outputs = apply_archive_tree(_python_package(), archive_path, bundle_root, "x86_64")

    interpreter = bundle_root / "python" / "bin" / "python3.12"
    link = bundle_root / "python" / "bin" / "python3"
    assert interpreter.exists()
    assert link.is_symlink()
    assert link.readlink() == Path("python3.12")
    assert link.exists()
    assert outputs == sorted([interpreter, link])


def test_apply_archive_tree_rejects_an_absolute_symlink(tmp_path: Path):
    archive_path = tmp_path / "python.tar.gz"
    bundle_root = tmp_path / "bundle"
    bundle_root.mkdir()
    with tarfile.open(archive_path, "w:gz") as archive:
        link = tarfile.TarInfo("python/bin/python3")
        link.type = tarfile.SYMTYPE
        link.linkname = "/usr/bin/python3"
        archive.addfile(link)

    with pytest.raises(ValueError, match="absolute symlink"):
        apply_archive_tree(_python_package(), archive_path, bundle_root, "x86_64")


def test_apply_archive_tree_rejects_a_symlink_escaping_the_tree(tmp_path: Path):
    archive_path = tmp_path / "python.tar.gz"
    bundle_root = tmp_path / "bundle"
    bundle_root.mkdir()
    with tarfile.open(archive_path, "w:gz") as archive:
        link = tarfile.TarInfo("python/bin/python3")
        link.type = tarfile.SYMTYPE
        link.linkname = "../../../etc/passwd"
        archive.addfile(link)

    with pytest.raises(ValueError, match="escapes the extracted tree"):
        apply_archive_tree(_python_package(), archive_path, bundle_root, "x86_64")


def test_apply_archive_tree_rejects_a_member_escaping_the_target(tmp_path: Path):
    archive_path = tmp_path / "python.tar.gz"
    bundle_root = tmp_path / "bundle"
    bundle_root.mkdir()
    with tarfile.open(archive_path, "w:gz") as archive:
        payload = b"pwned"
        info = tarfile.TarInfo("python/../../escape.txt")
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))

    with pytest.raises(ValueError, match="member path escapes the target directory"):
        apply_archive_tree(_python_package(), archive_path, bundle_root, "x86_64")
