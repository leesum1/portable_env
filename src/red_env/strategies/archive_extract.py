from __future__ import annotations

import shutil
import tarfile
import zipfile
from pathlib import Path

from red_env.manifest.models import PackageSpec


def apply_archive_extract(
    package: PackageSpec,
    downloaded_asset: Path,
    bundle_root: Path,
    arch: str,
    cache_dir: Path | None = None,
    work_dir: Path | None = None,
) -> list[Path]:
    target_dir = bundle_root / package.strategy.extract["target_dir"]
    target_dir.mkdir(parents=True, exist_ok=True)
    include = set(package.strategy.extract["include"])
    remaining = set(include)
    target_name = package.strategy.extract.get("target_name")
    written: list[Path] = []

    if downloaded_asset.suffix == ".zip":
        with zipfile.ZipFile(downloaded_asset) as archive:
            for member in archive.infolist():
                member_name = Path(member.filename).name
                if member.is_dir() or member_name not in include:
                    continue
                output_name = target_name if target_name else member_name
                with archive.open(member) as extracted, (target_dir / output_name).open("wb") as handle:
                    shutil.copyfileobj(extracted, handle)
                target_path = target_dir / output_name
                target_path.chmod(0o755)
                written.append(target_path)
                remaining.discard(member_name)
    else:
        with tarfile.open(downloaded_asset, "r:*") as archive:
            for member in archive.getmembers():
                member_name = Path(member.name).name
                if member_name not in include or not member.isfile():
                    continue
                output_name = target_name if target_name else member_name
                extracted = archive.extractfile(member)
                assert extracted is not None
                target_path = target_dir / output_name
                with target_path.open("wb") as handle:
                    shutil.copyfileobj(extracted, handle)
                target_path.chmod(member.mode or 0o755)
                written.append(target_path)
                remaining.discard(member_name)

    if remaining:
        missing = ", ".join(sorted(remaining))
        raise ValueError(f"missing includes: {missing}")

    return written
