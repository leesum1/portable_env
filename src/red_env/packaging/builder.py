from __future__ import annotations

import hashlib
from pathlib import Path

from red_env.packaging.reproducible import write_reproducible_tarball


def build_artifact(
    bundle_root: Path,
    output_dir: Path,
    profile: str,
    arch: str,
    epoch: int | None = None,
) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    tarball_path = output_dir / f"red_env_{profile}_{arch}.tar.gz"
    checksum_path = output_dir / f"{tarball_path.name}.sha256"

    write_reproducible_tarball(bundle_root, tarball_path, epoch=epoch)

    digest = hashlib.sha256(tarball_path.read_bytes()).hexdigest()
    checksum_path.write_text(f"{digest}  {tarball_path.name}\n", encoding="utf-8")
    return tarball_path, checksum_path
