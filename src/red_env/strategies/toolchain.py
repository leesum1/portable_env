from __future__ import annotations

import contextlib
import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path


@contextlib.contextmanager
def build_scratch(work_dir: Path | None, package_id: str) -> Iterator[Path]:
    """Yield the directory a source archive is unpacked and built in.

    The path is derived from the work tree rather than a random temporary
    directory: build scripts and vendored C projects embed their own build
    directory, so a random name would change the produced bytes on every run.
    """
    if work_dir is None:
        path = Path(tempfile.mkdtemp(prefix=f"red_env_build_{package_id}_"))
    else:
        path = work_dir / "src" / package_id
        if path.exists():
            shutil.rmtree(path)
        path.mkdir(parents=True, exist_ok=True)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def locked_flag(extract: dict[str, object], package_id: str) -> bool:
    """Return whether the build must run against a committed lock file.

    Source builds default to locked mode so that the dependency graph cannot
    drift between builds; packages whose upstream tarball ships no lock file
    can opt out with ``locked = false`` in their manifest.
    """
    value = extract.get("locked", True)
    if not isinstance(value, bool):
        raise ValueError(f"package {package_id}: strategy.extract.locked must be a boolean")
    return value


def cargo_environment(cache_dir: Path | None) -> dict[str, str]:
    """Environment for cargo/zigbuild with a persistent, reusable cache."""
    env = os.environ.copy()
    env.setdefault("CARGO_TERM_COLOR", "always")
    # Incremental artifacts belong to a source tree we delete after every
    # build, so keeping them in the shared cache would only grow it.
    env["CARGO_INCREMENTAL"] = "0"
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        env["CARGO_HOME"] = str(cache_dir / "cargo")
        env["CARGO_ZIGBUILD_CACHE_DIR"] = str(cache_dir / "zig")
    return env


def rust_remap_environment(env: dict[str, str], remaps: list[tuple[Path, str]]) -> None:
    """Rewrite build-directory prefixes so binaries never embed local paths.

    Rust records absolute paths for ``file!()``, panic messages and build
    script output. Those paths differ between two builds of the same source
    whenever the work or cache directory differs, which alone is enough to
    change the compiled bytes. Mapping them onto stable prefixes keeps the
    binaries identical across machines and checkouts.
    """
    flags = [f"--remap-path-prefix={source}={target}" for source, target in remaps]
    existing = env.get("RUSTFLAGS", "").strip()
    env["RUSTFLAGS"] = " ".join([existing, *flags]).strip()


def c_toolchain_environment(
    env: dict[str, str], remaps: list[tuple[Path, str]], target_triple: str
) -> None:
    """Apply the same path mapping to C/C++ code built by ``cc``.

    Crates such as openssl-src or tikv-jemalloc-sys compile C with the system
    compiler, whose ``__FILE__`` expansion is not affected by rustc's
    ``--remap-path-prefix``. Without this the binaries still carry the
    per-build temporary directory and change between otherwise identical
    builds.
    """
    flags = [f"-ffile-prefix-map={source}={target}" for source, target in remaps]
    suffix = target_triple.replace("-", "_").replace(".", "_")
    for variable in ("CFLAGS", "CXXFLAGS", f"CFLAGS_{suffix}", f"CXXFLAGS_{suffix}"):
        existing = env.get(variable, "").strip()
        env[variable] = " ".join([existing, *flags]).strip()


def go_environment(cache_dir: Path | None, go_version: str | None, goarch: str) -> dict[str, str]:
    """Environment for a static, cross-compiled Go build with a shared cache."""
    env = os.environ.copy()
    env["CGO_ENABLED"] = "0"
    env["GOOS"] = "linux"
    env["GOARCH"] = goarch
    if go_version:
        # Let the go command switch to the pinned toolchain instead of
        # silently compiling with whatever is on PATH.
        env["GOTOOLCHAIN"] = go_version if go_version.startswith("go") else f"go{go_version}"
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        env["GOCACHE"] = str(cache_dir / "go-build")
        env["GOMODCACHE"] = str(cache_dir / "go-mod")
    return env
