import os
import shutil
import subprocess
from pathlib import Path

import pytest


def test_oh_my_zsh_config_declares_plugins():
    zshrc = Path("assets/configs/zsh/zshrc").read_text(encoding="utf-8")

    # 检查插件声明
    assert "plugins=(" in zshrc
    assert "git" in zshrc
    assert "extract" in zshrc
    assert "z" in zshrc
    assert "zsh-autosuggestions" in zshrc
    assert "zsh-syntax-highlighting" in zshrc


def test_zshrc_uses_oh_my_zsh_bootstrap():
    zshrc = Path("assets/configs/zsh/zshrc").read_text(encoding="utf-8")

    # 检查 oh-my-zsh 初始化
    assert 'ZSH="${RED_ENV_HOME}/cache/oh-my-zsh"' in zshrc
    assert 'source "${ZSH}/oh-my-zsh.sh"' in zshrc


def test_zshrc_warns_instead_of_silently_dropping_plugins():
    zshrc = Path("assets/configs/zsh/zshrc").read_text(encoding="utf-8")

    # 缺 oh-my-zsh 时必须说清楚，否则用户只会看到"插件配了却不生效"
    assert "oh-my-zsh not found at" in zshrc
    assert "else" in zshrc
    # 这个分支永远为假：install.sh 把 bundle/<name> 复制到 ~/.red_env/<name>，
    # 所以 ~/.red_env/bundle/cache 不存在。
    assert "bundle/cache/oh-my-zsh" not in zshrc


def test_zshrc_uses_utf8_locale_with_fallback_for_minimal_containers():
    zshrc = Path("assets/configs/zsh/zshrc").read_text(encoding="utf-8")

    assert "locale -a" in zshrc
    assert "en_US\\.utf-?8" in zshrc
    assert "export LANG=C.UTF-8" in zshrc
    assert "export LC_ALL=C.UTF-8" in zshrc
    assert 'RED_ENV_VERIFY_INTERACTIVE' in zshrc


def test_zshrc_uses_the_minimal_theme():
    zshrc = Path("assets/configs/zsh/zshrc").read_text(encoding="utf-8")

    # minimal 是 oh-my-zsh 自带主题，不需要额外字体；实际提示符由 PROMPT 覆盖
    assert 'ZSH_THEME="minimal"' in zshrc
    assert 'ZSH_THEME="robbyrussell"' not in zshrc


def test_zshrc_prompt_is_a_copyable_scp_target():
    zshrc = Path("assets/configs/zsh/zshrc").read_text(encoding="utf-8")

    # 第一行必须是 user@host:/绝对路径，整行复制就能当 scp 的目标；
    # 第二行才是输入行。git 状态不显示。
    assert "PROMPT=$'%n@%m:%/\\n» '" in zshrc
    assert "$(vcs_status)" not in zshrc
    assert "PROMPT='%2~" not in zshrc


def test_standalone_oh_my_zsh_config_matches_the_theme():
    config = Path("assets/configs/zsh/oh-my-zsh-config").read_text(encoding="utf-8")

    assert 'ZSH_THEME="minimal"' in config
    assert 'ZSH_THEME="robbyrussell"' not in config


def _yazi_block() -> str:
    """Return the `y` wrapper definition exactly as the shipped zshrc has it."""
    lines = Path("assets/configs/zsh/zshrc").read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("if command -v yazi"))
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == "fi")
    return "\n".join(lines[start : end + 1])


def test_zshrc_defines_a_yazi_wrapper_that_reuses_the_cwd_file():
    zshrc = Path("assets/configs/zsh/zshrc").read_text(encoding="utf-8")

    assert "function y()" in zshrc
    # yazi 退出时把最后所在目录写进 --cwd-file，函数据此 cd
    assert '--cwd-file="$cwd_file"' in zshrc
    assert 'builtin cd -- "$cwd"' in zshrc
    # 临时文件必须清理，否则每次 y 都会在 /tmp 留下一个文件
    assert 'rm -f -- "$cwd_file"' in zshrc


def test_yazi_wrapper_changes_directory_after_yazi_exits(tmp_path):
    zsh = shutil.which("zsh")
    if zsh is None:
        pytest.skip("zsh is not installed")

    start_dir = tmp_path / "start"
    target_dir = tmp_path / "target"
    start_dir.mkdir()
    target_dir.mkdir()

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    # 26.x 的 yazi 写裸路径（旧版以 NUL 结尾），两种情况都要能 cd
    (fake_bin / "yazi").write_text(
        "#!/bin/sh\n"
        'for arg in "$@"; do case "$arg" in --cwd-file=*) f="${arg#--cwd-file=}" ;; esac; done\n'
        'if [ -n "$YAZI_STUB_TARGET" ]; then printf "%s" "$YAZI_STUB_TARGET" > "$f"; else : > "$f"; fi\n',
        encoding="utf-8",
    )
    (fake_bin / "yazi").chmod(0o755)

    script = f'{_yazi_block()}\ncd "{start_dir}"\ny\nprint -r -- "PWD=$(pwd)"\n'

    def run_with(target: str) -> str:
        env = dict(os.environ, PATH=f"{fake_bin}:{os.environ['PATH']}", YAZI_STUB_TARGET=target)
        completed = subprocess.run(
            [zsh, "-f", "-c", script], capture_output=True, text=True, env=env, check=True
        )
        return completed.stdout.strip().splitlines()[-1]

    assert run_with(str(target_dir)) == f"PWD={target_dir}"
    # 空的 cwd 文件表示用户没有切换目录，此时不应该动当前目录
    assert run_with("") == f"PWD={start_dir}"


def test_zshrc_puts_the_bundled_python_ahead_of_the_system_one():
    lines = Path("assets/configs/zsh/zshrc").read_text(encoding="utf-8").splitlines()
    path_line = next(line for line in lines if line.startswith("export PATH="))

    # uv 和 pip 需要一个解释器；bundle 自带的那份必须排在系统 python 前面，
    # 否则离线机器上 uv 只会看到不存在的系统解释器。
    assert "${RED_ENV_HOME}/python/bin" in path_line
    assert path_line.index("${RED_ENV_HOME}/python/bin") < path_line.index("${PATH}")
