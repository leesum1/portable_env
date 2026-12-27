import shutil
import subprocess
from pathlib import Path

import pytest


CSOURCE_FUNC = Path("assets/configs/zsh/csource_func.zsh")


def _csh() -> str | None:
    return shutil.which("csh") or shutil.which("tcsh")


def test_zshrc_loads_the_csource_function():
    zshrc = Path("assets/configs/zsh/zshrc").read_text(encoding="utf-8")

    assert "csource_func.zsh" in zshrc
    assert "csource()" in CSOURCE_FUNC.read_text(encoding="utf-8")


def test_csource_sources_a_csh_script_and_exports_its_environment(tmp_path: Path):
    zsh = shutil.which("zsh")
    if zsh is None or _csh() is None:
        pytest.skip("zsh or csh/tcsh is not installed")

    script = tmp_path / "env.csh"
    script.write_text(
        "#!/bin/csh\n"
        "setenv CSOURCE_NEW_VAR hello_from_csh\n"
        "setenv CSOURCE_OVERWRITE newvalue\n"
        "set CSH_SHELL_ONLY_VAR shell_only\n",
        encoding="utf-8",
    )

    driver = (
        f'source "{CSOURCE_FUNC.resolve()}"\n'
        "export CSOURCE_OVERWRITE=oldvalue\n"
        f'csource "{script}"\n'
        'print -r -- "NEW=${CSOURCE_NEW_VAR:-<unset>}"\n'
        'print -r -- "OVERWRITE=${CSOURCE_OVERWRITE:-<unset>}"\n'
        'print -r -- "EXPORTED=$(printenv CSOURCE_NEW_VAR || print MISSING)"\n'
        'print -r -- "SHELL_ONLY=${CSH_SHELL_ONLY_VAR:-<unset>}"\n'
    )
    completed = subprocess.run([zsh, "-f", "-c", driver], capture_output=True, text=True, check=True)

    assert "NEW=hello_from_csh" in completed.stdout
    assert "OVERWRITE=newvalue" in completed.stdout
    assert "EXPORTED=hello_from_csh" in completed.stdout
    # csh 的 set 只是 shell 变量，不是环境变量，不应泄漏到 zsh
    assert "SHELL_ONLY=<unset>" in completed.stdout


def test_csource_reports_missing_scripts_and_usage(tmp_path: Path):
    zsh = shutil.which("zsh")
    if zsh is None or _csh() is None:
        pytest.skip("zsh or csh/tcsh is not installed")

    driver = (
        f'source "{CSOURCE_FUNC.resolve()}"\n'
        f'csource "{tmp_path / "missing.csh"}"; print -r -- "missing=$?"\n'
        'csource; print -r -- "noargs=$?"\n'
    )
    completed = subprocess.run([zsh, "-f", "-c", driver], capture_output=True, text=True, check=True)

    assert "missing=1" in completed.stdout
    assert "noargs=1" in completed.stdout


def test_csource_unsets_variables_unsetenv_in_csh(tmp_path: Path):
    zsh = shutil.which("zsh")
    if zsh is None or _csh() is None:
        pytest.skip("zsh or csh/tcsh is not installed")

    script = tmp_path / "unset.csh"
    script.write_text(
        "#!/bin/csh\n"
        "unsetenv CSOURCE_DROP\n"
        "setenv CSOURCE_KEEP kept\n",
        encoding="utf-8",
    )

    driver = (
        f'source "{CSOURCE_FUNC.resolve()}"\n'
        "export CSOURCE_DROP=stale\n"
        f'csource "{script}"\n'
        'print -r -- "DROP=${CSOURCE_DROP:-<unset>}"\n'
        'print -r -- "KEEP=${CSOURCE_KEEP:-<unset>}"\n'
        'print -r -- "DROP_EXPORTED=$(printenv CSOURCE_DROP || print MISSING)"\n'
    )
    completed = subprocess.run([zsh, "-f", "-c", driver], capture_output=True, text=True, check=True)

    assert "DROP=<unset>" in completed.stdout
    assert "KEEP=kept" in completed.stdout
    assert "DROP_EXPORTED=MISSING" in completed.stdout
