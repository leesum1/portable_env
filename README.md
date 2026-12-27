# Red Environment

Manifest-driven offline package builder for Linux terminal tooling.

## Quick Start

```bash
python -m pip install -e .[dev]
python -m red_env manifest lint
python -m red_env profile show core
python -m red_env build --profile core --arch x86_64
python -m red_env verify --artifact dist/red_env_core_x86_64.tar.gz --arch x86_64
```

## Profiles

`core` is the bundle most users want: the shells (zsh and fish), the everyday CLI tools (including the `yazi` file manager, `tmux`, `eza`, `jq` and `yq`), and a complete zsh experience — `oh-my-zsh` plus the `z`, `zsh-autosuggestions` and `zsh-syntax-highlighting` plugins that `assets/configs/zsh/zshrc` enables. When a hand-built bundle lacks oh-my-zsh, the startup file prints a warning instead of silently dropping the theme and plugins.

`core` also ships a CPython interpreter (`astral-sh/python-build-standalone`, 3.12) and `uv`, so Python work needs no system Python and no network: `assets/configs/zsh/zshrc` puts `~/.red_env/python/bin` on `PATH` ahead of the system interpreter, and `uv venv` / `uv pip` pick it up automatically.

`extended` adds the optional extras (duf, fastfetch, forceterm, glow, lazygit, upx) on top of `core`.

### Exposing a plugin under a different name

Some upstream repositories do not name their entry point after the plugin. `zsh-z` ships `zsh-z.plugin.zsh`, but oh-my-zsh only sources `<plugin>/<plugin>.plugin.zsh`, so the manifest declares a symlink:

```toml
[strategy.extract]
target_dir = "cache/oh-my-zsh/custom/plugins/z"
strip_components = 1
links = { "z.plugin.zsh" = "zsh-z.plugin.zsh" }
```

`links` is supported by the `archive_tree` strategy and the build fails when a link target does not exist in the extracted tree.

### Opening yazi with `y`

`assets/configs/zsh/zshrc` defines a `y` function so that quitting the file manager leaves the shell in the last directory you visited:

```zsh
y ~/work          # open yazi in ~/work, then land there after quitting
```

`y` passes its arguments straight to `yazi`, asks it to record the final directory with `--cwd-file`, and runs `cd` on that path once yazi exits. An empty file means you never changed directories, so the shell stays where it was.

### Python without a system interpreter

The bundle carries its own CPython:

```bash
python3 -V                       # the bundled 3.12, ahead of any system python
uv venv .venv                    # uv reuses the bundled interpreter
uv pip install --python .venv/bin/python ./dist/*.whl
uv tool run ruff check .         # `uv tool run` is the equivalent of `uvx`
```

`uv` still needs a package index for downloads — the interpreter alone does not make `uv pip install` work offline. Set `UV_PYTHON_DOWNLOADS=never` to stop uv from trying to fetch a different interpreter when the bundled one does not satisfy a version requirement.

### Static tmux

`core` ships a statically linked `tmux` from `mjakob-gh/build-static-tmux` (musl, with libevent and ncurses linked in), so it runs without the host's shared libraries. The release is pinned to a tag because `v3.7b` only published amd64 assets — `v3.6b` is the last release that carries both architectures:

```toml
[source]
type = "github_release"
repo = "mjakob-gh/build-static-tmux"
ref = "v3.6b"

[strategy.extract]
decompress = "gzip"
target_dir = "bin"
target_name = "tmux"
```

`source.ref` pins a release tag (without it the latest release is used), and `direct_binary` inflates a gzipped single-file asset when `decompress = "gzip"` is set.

## GitHub Access

`red_env build` fetches release assets from GitHub. Anonymous requests are limited to 60 per hour, which is not enough for a full build, so the token is resolved in this order:

1. `GH_TOKEN`
2. `GITHUB_TOKEN`
3. `gh auth token` — the credential the GitHub CLI already stored

The third step means an authenticated `gh` is enough; no environment variable is required:

```bash
gh auth login          # once
python -m red_env build --profile core --arch x86_64
```

To inject a token explicitly (CI, or a machine without `gh`), keep using the environment:

```bash
export GH_TOKEN=ghp_your_token
python -m red_env build --profile core --arch x86_64
```

`--in-docker` forwards the resolved token into the builder container by name, so the secret never appears on the `docker run` command line.

## Reproducible source builds

Eighteen packages compile from a source archive (`zig_build` for Rust, `go_build` for Go). To keep those builds reproducible the toolchain versions are pinned in the manifest rather than resolved from the host:

```toml
# manifests/manifest.toml
[toolchains]
rust = "1.99.1"
go = "1.27.3"
```

Every `zig_build` package gets `rust_version` and every `go_build` package gets `go_version` injected from that table; a package can override the default by setting `rust_version` or `go_version` in its own `[strategy.extract]`. `manifest lint` fails when a source-build package has no pin, when it is backed by a binary-only source type, or when `locked` is not a boolean.

Builds are locked and cached:

* `zig_build` runs `cargo zigbuild --target <triple> --release --locked` and `go_build` runs `go build -mod=readonly`. Both require the upstream lock file (`Cargo.lock` / `go.sum`); set `locked = false` in `[strategy.extract]` to opt a package out.
* `GOTOOLCHAIN` is pinned to the manifest version so the Go toolchain downloads the exact release even when the host has another one.
* Downloaded registries live under `build/cache` (outside the work tree that is wiped on every build), so repeated builds reuse `CARGO_HOME`, `CARGO_ZIGBUILD_CACHE_DIR`, `GOCACHE` and `GOMODCACHE`. Override the location with `--cache-root` to share one cache across checkouts.

### Hermetic builds in Docker

`docker/builder-full.Dockerfile` pins every toolchain and its base image by digest. Build the image once, then let the CLI drive it:

```bash
python -m red_env build --profile core --arch x86_64 --in-docker
```

`--in-docker` bind-mounts the repository at `/workspace`, runs the same `red_env build` inside the image (with `RED_ENV_IN_DOCKER=1` preventing recursion), and hands the produced files back to your user id. Related flags: `--builder-image` to use a prebuilt image, `--builder-dockerfile` to point at a different recipe, and `--rebuild-builder` to force a rebuild.

The image installs Rust 1.99.1, cargo-zigbuild 0.24.0, Zig 0.16.0 and Go 1.27.3, verifying each download against a published SHA-256. Rebuild it with:

```bash
docker build --file docker/builder-full.Dockerfile --tag red-env-builder:full docker/
```

### Reproducible archives

The tarball is byte-identical for identical inputs. `red_env.packaging.reproducible` writes every member with a fixed timestamp, `uid`/`gid` 0, `root:root` ownership, normalised modes (`0755` for directories and executables, `0644` otherwise), parents before children in sorted order, and a gzip header that carries neither a name nor a timestamp:

```bash
python -m red_env build --profile core --arch x86_64 --in-docker
sha256sum dist/red_env_core_x86_64.tar.gz
python -m red_env build --profile core --arch x86_64 --in-docker
sha256sum dist/red_env_core_x86_64.tar.gz   # same digest
```

Set `SOURCE_DATE_EPOCH` to stamp the members with a real build time instead of the Unix epoch; the variable is honoured locally and forwarded into the builder container:

```bash
SOURCE_DATE_EPOCH=$(git log -1 --format=%ct) python -m red_env build --profile core --arch x86_64
```

Note that this guarantees identical output for repeated builds of the same tree on the same toolchain. Rust binaries still embed the build directory, so a build under a different absolute path can differ in the compiled files themselves.

### Docker networking

`--in-docker` and `verify` run containers with `--network host` by default. Bridge networking requires the daemon to create `veth` pairs, which fails on restricted sandboxes and on hosts whose running kernel has no module tree:

```
failed to create endpoint ... on network bridge:
failed to add the host (veth…) <=> sandbox (veth…) pair interfaces: operation not supported
```

Host networking needs no `veth`, so builds and verification keep working. Pass `--docker-network bridge` when you want container isolation and your daemon supports it.

If you want bridge networking back, check whether the module for the *running* kernel actually exists:

```bash
uname -r
ls /lib/modules/$(uname -r)/kernel/drivers/net/veth.ko*   # missing?
modinfo veth                                              # "Module veth not found"?
```

On Arch, a missing directory usually means the kernel was upgraded and the old package removed without a reboot — the running kernel is no longer installed. Reboot into an installed kernel (`pacman -Q | grep '^linux'`) to restore `veth`.
