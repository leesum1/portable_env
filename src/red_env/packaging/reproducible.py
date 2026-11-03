from __future__ import annotations

import gzip
import os
import tarfile
from pathlib import Path

SOURCE_DATE_EPOCH = "SOURCE_DATE_EPOCH"

_DIRECTORY_MODE = 0o755
_EXECUTABLE_MODE = 0o755
_REGULAR_MODE = 0o644
_SYMLINK_MODE = 0o777
_OWNER = "root"
_GZIP_LEVEL = 9


def source_date_epoch() -> int:
    """Return the timestamp to stamp on every archive member.

    Honours SOURCE_DATE_EPOCH (https://reproducible-builds.org/specs/source-date-epoch/)
    and falls back to the Unix epoch so that two builds of the same tree are
    byte-identical by default.
    """
    raw = os.environ.get(SOURCE_DATE_EPOCH)
    if not raw:
        return 0
    try:
        value = int(raw)
    except ValueError as error:
        raise ValueError(f"SOURCE_DATE_EPOCH must be an integer, got {raw!r}") from error
    if value < 0:
        raise ValueError(f"SOURCE_DATE_EPOCH must not be negative, got {value}")
    return value


def _member_mode(path: Path, stat_result: os.stat_result) -> int:
    if path.is_symlink():
        return _SYMLINK_MODE
    if path.is_dir():
        return _DIRECTORY_MODE
    if stat_result.st_mode & 0o111:
        return _EXECUTABLE_MODE
    return _REGULAR_MODE


def _tar_info(path: Path, arcname: str, epoch: int) -> tarfile.TarInfo:
    stat_result = path.lstat()
    info = tarfile.TarInfo(arcname)
    info.mtime = epoch
    info.uid = 0
    info.gid = 0
    info.uname = _OWNER
    info.gname = _OWNER
    info.mode = _member_mode(path, stat_result)

    if path.is_symlink():
        info.type = tarfile.SYMTYPE
        info.linkname = os.readlink(path)
        info.size = 0
    elif path.is_dir():
        info.type = tarfile.DIRTYPE
        info.size = 0
    else:
        info.type = tarfile.REGTYPE
        info.size = stat_result.st_size
    return info


def _walk(root: Path) -> list[Path]:
    """Return every entry under root, parents before children and sorted."""
    entries = [root]
    for current, directories, files in os.walk(root):
        directories.sort()
        files.sort()
        base = Path(current)
        entries.extend(base / name for name in directories)
        entries.extend(base / name for name in files)
    # Sorting by path parts keeps a directory ahead of everything it contains,
    # regardless of how its name compares with its siblings' names.
    return sorted(entries, key=lambda entry: entry.relative_to(root).parts)


def write_reproducible_tarball(
    source_root: Path,
    destination: Path,
    arcname: str = "red_env_offline",
    epoch: int | None = None,
) -> Path:
    """Write source_root as a deterministic .tar.gz.

    Member order, timestamps, ownership and permission bits are normalised, and
    the gzip header carries neither a name nor a timestamp, so the same tree
    always produces the same bytes on the same host.
    """
    timestamp = source_date_epoch() if epoch is None else epoch
    destination.parent.mkdir(parents=True, exist_ok=True)

    with destination.open("wb") as raw_handle:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_handle, mtime=0, compresslevel=_GZIP_LEVEL) as compressed:
            with tarfile.open(fileobj=compressed, mode="w", format=tarfile.GNU_FORMAT) as archive:
                for path in _walk(source_root):
                    relative = path.relative_to(source_root)
                    member_name = arcname if relative == Path(".") else f"{arcname}/{relative.as_posix()}"
                    info = _tar_info(path, member_name, timestamp)
                    if info.type == tarfile.REGTYPE:
                        with path.open("rb") as handle:
                            archive.addfile(info, handle)
                    else:
                        archive.addfile(info)
    return destination
