import io
import shutil
from urllib.error import HTTPError
from pathlib import Path
import tomllib

import pytest

from red_env._version import __version__
from red_env.fetchers.github_release import download_package_asset, select_asset_url
from red_env.fetchers import github_release
from red_env.fetchers.token import reset_token_cache
from red_env.manifest.models import PackageSpec, SourceSpec, StrategySpec


def test_download_package_asset_local_file_copies_to_destination(tmp_path: Path):
    manifest_root = tmp_path / "project"
    manifest_root.mkdir()
    assets_dir = manifest_root / "assets" / "tools"
    assets_dir.mkdir(parents=True)
    source_file = assets_dir / "tool-x86_64.tar.gz"
    source_file.write_text("fake archive content", encoding="utf-8")

    downloads_dir = manifest_root / "downloads"
    downloads_dir.mkdir()
    destination = downloads_dir / "tool-x86_64.tar.gz"

    package = PackageSpec(
        id="tool",
        description="tool",
        profiles=["core"],
        architectures=["x86_64"],
        source=SourceSpec(type="local_file", repo="local/tools", file_path="assets/tools/tool-${ARCH}.tar.gz"),
        strategy=StrategySpec(type="archive_tree", extract={"target_dir": "bin", "strip_components": 0}),
    )

    result = download_package_asset(package, "x86_64", destination, manifest_root)

    assert result == destination
    assert destination.read_text(encoding="utf-8") == "fake archive content"


def test_download_package_asset_local_file_raises_when_missing(tmp_path: Path):
    manifest_root = tmp_path / "project"
    manifest_root.mkdir()

    package = PackageSpec(
        id="tool",
        description="tool",
        profiles=["core"],
        architectures=["x86_64"],
        source=SourceSpec(type="local_file", repo="local/tools", file_path="assets/tools/missing-${ARCH}.tar.gz"),
        strategy=StrategySpec(type="archive_tree"),
    )

    destination = manifest_root / "downloads" / "tool-x86_64.tar.gz"

    with pytest.raises(FileNotFoundError, match="local file not found"):
        download_package_asset(package, "x86_64", destination, manifest_root)


def test_select_asset_url_matches_arch_regex():
    release_payload = {
        "assets": [
            {"name": "tool_linux_amd64.tar.gz", "browser_download_url": "https://example.invalid/amd64.tar.gz"},
            {"name": "tool_linux_arm64.tar.gz", "browser_download_url": "https://example.invalid/arm64.tar.gz"},
        ]
    }

    url = select_asset_url(release_payload, r"(?i).*amd64.*tar.gz$")
    assert url == "https://example.invalid/amd64.tar.gz"


def test_select_asset_url_with_unanchored_regex_succeeds():
    release_payload = {
        "assets": [
            {"name": "tool_linux_amd64.tar.gz", "browser_download_url": "https://example.invalid/amd64.tar.gz"},
        ]
    }

    url = select_asset_url(release_payload, r"amd64\.tar\.gz$")
    assert url == "https://example.invalid/amd64.tar.gz"


def test_download_package_asset_raises_for_unknown_arch(tmp_path: Path):
    package = PackageSpec(
        id="fzf",
        description="fzf",
        profiles=["core"],
        architectures=["x86_64"],
        source=SourceSpec(type="github_release", repo="junegunn/fzf"),
        strategy=StrategySpec(
            type="archive_extract",
            match={"x86_64": r"amd64"},
            extract={"include": ["fzf"], "target_dir": "bin"},
        ),
    )

    destination = tmp_path / "asset"
    with pytest.raises(ValueError, match="unsupported architecture"):
        download_package_asset(package, "arm64", destination)


def test_zsh_manifest_uses_local_file_source():
    manifest_path = Path("manifests/packages/zsh.toml")
    manifest = tomllib.loads(manifest_path.read_text(encoding="utf-8"))

    assert manifest["source"]["type"] == "local_file"
    assert "file_path" in manifest["source"]
    assert "${ARCH}" in manifest["source"]["file_path"]


def test_fetch_json_adds_bearer_header_from_gh_token(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "gh-token-value")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    captured: dict[str, object] = {}

    class DummyResponse(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            self.close()

    def fake_urlopen(request, timeout):
        captured["authorization"] = request.get_header("Authorization")
        captured["accept"] = request.get_header("Accept")
        captured["user_agent"] = request.headers.get("User-agent")
        return DummyResponse(b'{"assets": []}')

    monkeypatch.setattr("red_env.fetchers.github_release.urllib.request.urlopen", fake_urlopen)

    payload = github_release._fetch_json("https://api.github.com/repos/owner/repo/releases/latest")
    assert payload == {"assets": []}
    assert captured["authorization"] == "Bearer gh-token-value"
    assert captured["accept"] == "application/vnd.github+json"
    assert captured["user_agent"] == f"red-env/{__version__}"


def test_fetch_json_falls_back_to_github_token(monkeypatch):
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.setenv("GITHUB_TOKEN", "github-token-value")
    captured: dict[str, object] = {}

    class DummyResponse(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            self.close()

    def fake_urlopen(request, timeout):
        captured["authorization"] = request.get_header("Authorization")
        return DummyResponse(b'{"assets": []}')

    monkeypatch.setattr("red_env.fetchers.github_release.urllib.request.urlopen", fake_urlopen)

    github_release._fetch_json("https://api.github.com/repos/owner/repo/releases/latest")
    assert captured["authorization"] == "Bearer github-token-value"


def test_fetch_json_raises_clear_error_on_rate_limit(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "gh-token-value")

    def fake_urlopen(request, timeout):
        raise HTTPError(
            url=request.full_url,
            code=403,
            msg="rate limit exceeded",
            hdrs={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "9999999999"},
            fp=None,
        )

    monkeypatch.setattr("red_env.fetchers.github_release.urllib.request.urlopen", fake_urlopen)

    with pytest.raises(RuntimeError) as excinfo:
        github_release._fetch_json("https://api.github.com/repos/owner/repo/releases/latest")

    message = str(excinfo.value)
    assert "GitHub API rate limit exceeded" in message
    assert "https://api.github.com/repos/owner/repo/releases/latest" in message
    assert "remaining=0" in message
    assert "auth_token=yes" in message


def test_fetch_json_rate_limit_hint_when_no_token(monkeypatch):
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr("red_env.fetchers.token.shutil.which", lambda _name: None)
    reset_token_cache()

    def fake_urlopen(request, timeout):
        raise HTTPError(
            url=request.full_url,
            code=403,
            msg="rate limit exceeded",
            hdrs={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "9999999999"},
            fp=None,
        )

    monkeypatch.setattr("red_env.fetchers.github_release.urllib.request.urlopen", fake_urlopen)

    with pytest.raises(RuntimeError) as excinfo:
        github_release._fetch_json("https://api.github.com/repos/owner/repo/releases/latest")

    message = str(excinfo.value)
    assert "GH_TOKEN" in message
    assert "gh auth token" in message


def test_download_github_archive_falls_back_from_branch_to_tag(monkeypatch, tmp_path: Path):
    destination = tmp_path / "archive.tar.gz"
    attempts: list[str] = []

    def fake_download(url: str, path: Path):
        attempts.append(url)
        if "/refs/heads/" in url:
            raise HTTPError(url=url, code=404, msg="not found", hdrs=None, fp=None)
        path.write_bytes(b"ok")

    monkeypatch.setattr("red_env.fetchers.github_release._download_to_path", fake_download)

    github_release._download_github_archive("zsh-users/zsh-completions", "0.36.0", destination)

    assert attempts == [
        "https://github.com/zsh-users/zsh-completions/archive/refs/heads/0.36.0.tar.gz",
        "https://github.com/zsh-users/zsh-completions/archive/refs/tags/0.36.0.tar.gz",
    ]
    assert destination.read_bytes() == b"ok"


def test_download_github_archive_uses_explicit_ref_without_fallback(monkeypatch, tmp_path: Path):
    destination = tmp_path / "archive.tar.gz"
    attempts: list[str] = []

    def fake_download(url: str, path: Path):
        attempts.append(url)
        path.write_bytes(b"ok")

    monkeypatch.setattr("red_env.fetchers.github_release._download_to_path", fake_download)

    github_release._download_github_archive("owner/repo", "refs/tags/v1.0.0", destination)

    assert attempts == ["https://github.com/owner/repo/archive/refs/tags/v1.0.0.tar.gz"]


def test_download_package_asset_prefers_the_strategy_match_for_archive_tree(tmp_path: Path, monkeypatch):
    package = PackageSpec(
        id="python",
        description="python",
        profiles=["core"],
        architectures=["x86_64", "arm64"],
        source=SourceSpec(type="github_release", repo="astral-sh/python-build-standalone"),
        strategy=StrategySpec(
            type="archive_tree",
            match={
                "x86_64": r"^cpython-3\.12\.\d+\+\d+-x86_64-unknown-linux-gnu-install_only_stripped\.tar\.gz$",
                "arm64": r"^cpython-3\.12\.\d+\+\d+-aarch64-unknown-linux-gnu-install_only_stripped\.tar\.gz$",
            },
            extract={"target_dir": "python", "strip_components": 1},
        ),
    )

    names = [
        "cpython-3.12.16+20261110-x86_64_v3-unknown-linux-gnu-install_only_stripped.tar.gz",
        "cpython-3.12.16+20261110-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz",
        "cpython-3.13.9+20261110-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz",
    ]
    monkeypatch.setattr(
        "red_env.fetchers.github_release._fetch_json",
        lambda _url: {
            "assets": [
                {"name": name, "browser_download_url": f"https://example.invalid/{name}"} for name in names
            ]
        },
    )
    downloaded: list[str] = []
    monkeypatch.setattr(
        "red_env.fetchers.github_release._download_to_path",
        lambda url, destination: downloaded.append(url),
    )

    destination = tmp_path / "python-x86_64.tar.gz"
    download_package_asset(package, "x86_64", destination)

    assert downloaded == [
        "https://example.invalid/cpython-3.12.16+20261110-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz"
    ]


def test_download_package_asset_pins_a_release_tag_when_ref_is_set(tmp_path: Path, monkeypatch):
    package = PackageSpec(
        id="tmux",
        description="tmux",
        profiles=["core"],
        architectures=["x86_64"],
        source=SourceSpec(type="github_release", repo="mjakob-gh/build-static-tmux", ref="v3.6b"),
        strategy=StrategySpec(
            type="direct_binary",
            match={"x86_64": r"^tmux\.linux-amd64\.stripped\.gz$"},
            extract={"decompress": "gzip", "target_dir": "bin", "target_name": "tmux"},
        ),
    )
    urls: list[str] = []
    monkeypatch.setattr(
        "red_env.fetchers.github_release._fetch_json",
        lambda url: urls.append(url)
        or {
            "assets": [
                {
                    "name": "tmux.linux-amd64.stripped.gz",
                    "browser_download_url": "https://example.invalid/tmux.linux-amd64.stripped.gz",
                }
            ]
        },
    )
    downloaded: list[str] = []
    monkeypatch.setattr(
        "red_env.fetchers.github_release._download_to_path",
        lambda url, destination: downloaded.append(url),
    )

    download_package_asset(package, "x86_64", tmp_path / "tmux.bin")

    assert urls == ["https://api.github.com/repos/mjakob-gh/build-static-tmux/releases/tags/v3.6b"]
    assert downloaded == ["https://example.invalid/tmux.linux-amd64.stripped.gz"]


def test_download_package_asset_honours_ref_for_source_archives(tmp_path: Path, monkeypatch):
    package = PackageSpec(
        id="tool",
        description="tool",
        profiles=["core"],
        architectures=["x86_64"],
        source=SourceSpec(type="github_release_source", repo="owner/tool", ref="v1.2.3"),
        strategy=StrategySpec(type="zig_build", extract={"rust_version": "1.99.1"}),
    )
    archived: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "red_env.fetchers.github_release._download_github_archive",
        lambda repo, ref, destination: archived.append((repo, ref)),
    )

    def fail_fetch(_url):
        raise AssertionError("a pinned ref must not query the latest release")

    monkeypatch.setattr("red_env.fetchers.github_release._fetch_json", fail_fetch)

    download_package_asset(package, "x86_64", tmp_path / "tool.tar.gz")

    assert archived == [("owner/tool", "v1.2.3")]
