from __future__ import annotations

import gzip
import shutil
from pathlib import Path

from red_env.manifest.models import PackageSpec


def apply_direct_binary(
    package: PackageSpec,
    downloaded_asset: Path,
    bundle_root: Path,
    arch: str,
    cache_dir: Path | None = None,
    work_dir: Path | None = None,
) -> list[Path]:
    target_dir = bundle_root / package.strategy.extract.get("target_dir", "bin")
    target_dir.mkdir(parents=True, exist_ok=True)
    target_name = package.strategy.extract.get("target_name", package.id)
    target_path = target_dir / target_name
    decompress = package.strategy.extract.get("decompress")
    if decompress is None:
        shutil.copy2(downloaded_asset, target_path)
    elif decompress == "gzip":
        # Some upstreams publish a single binary as a plain .gz (not a tar
        # archive), so the asset has to be inflated before it lands in bin/.
        with gzip.open(downloaded_asset, "rb") as source, target_path.open("wb") as target:
            shutil.copyfileobj(source, target)
    else:
        raise ValueError(
            f"unsupported decompress mode for {package.id}: {decompress!r} (supported: 'gzip')"
        )
    target_path.chmod(0o755)
    return [target_path]
