"""pointe alias (pointe/shell_alias.py): one block in the shell's startup file that defines a shortcut running
`claude "$@"`, never `claude` itself; install and remove are idempotent and leave the rest of the file as it was; cc
warns about the C compiler and offers cl; pointe setup offers it. Every file is under a throwaway HOME.

    uv run --locked pytest -q tests/test_shell_alias.py
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pointe import shell_alias  # noqa: E402

MINE = "export EDITOR=vim\nalias ll='ls -l'\n"


def _env(home: Path, shell: str = "/bin/zsh", **extra) -> dict:
    return {"HOME": str(home), "SHELL": shell, "CLAUDE_VOICE_STATE": str(home / ".claude-voice"), **extra}


@pytest.mark.parametrize("shell, rc", [("/bin/zsh", ".zshrc"), ("/opt/homebrew/bin/bash", ".bashrc")])
def test_install_adds_one_function_to_the_shells_file_and_remove_takes_it_out(tmp_path, shell, rc, capsys):
    (tmp_path / rc).write_text(MINE)
    env = _env(tmp_path, shell)
    assert shell_alias.install("cc", env=env, compiler=False) == 0
    text = (tmp_path / rc).read_text()
    assert text.startswith(MINE) and text.count(shell_alias.BEGIN) == 1
    assert 'cc() { claude "$@"; }' in text and "claude()" not in text
    out = capsys.readouterr().out
    assert 'cc() { claude "$@"; }' in out and str(tmp_path / rc) in out  # it says what it added, and where
    assert shell_alias.install("cc", env=env, compiler=False) == 0  # again: nothing changes
    assert (tmp_path / rc).read_text() == text and "has it already" in capsys.readouterr().out
    assert shell_alias.remove(env=env) == 0
    assert (tmp_path / rc).read_text() == MINE
    assert shell_alias.remove(env=env) == 0 and (tmp_path / rc).read_text() == MINE  # again: nothing to remove


def test_the_function_runs_claude_with_every_argument(tmp_path):
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "claude").write_text('#!/bin/sh\nprintf "%s|" "$@"\n')
    (fake / "claude").chmod(0o755)
    env = _env(tmp_path, "/bin/bash")
    shell_alias.install("cl", env=env, compiler=False)
    got = subprocess.run(["/bin/bash", "-c", f'source {tmp_path / ".bashrc"}; cl --resume "two words"'],
                         env={"PATH": f"{fake}:/usr/bin:/bin", "HOME": str(tmp_path)}, capture_output=True, text=True)
    assert got.stdout == "--resume|two words|"


def test_a_zdotdir_and_a_symlinked_dotfile_are_respected(tmp_path):
    dotfiles = tmp_path / "dotfiles"
    dotfiles.mkdir()
    (dotfiles / "zshrc").write_text(MINE)
    zdot = tmp_path / "zdot"
    zdot.mkdir()
    (zdot / ".zshrc").symlink_to(dotfiles / "zshrc")
    env = _env(tmp_path, ZDOTDIR=str(zdot))
    shell_alias.install("cc", env=env, compiler=False)
    assert (zdot / ".zshrc").is_symlink() and shell_alias.BEGIN in (dotfiles / "zshrc").read_text()


def test_another_name_replaces_the_block_and_claude_itself_is_refused(tmp_path):
    env = _env(tmp_path)
    shell_alias.install("cc", env=env, compiler=False)
    shell_alias.install("cl", env=env, compiler=False)
    text = (tmp_path / ".zshrc").read_text()
    assert text.count(shell_alias.BEGIN) == 1 and "cl() {" in text and "cc() {" not in text
    assert shell_alias.install("claude", env=env, compiler=False) == 2
    assert shell_alias.install("rm -rf", env=env, compiler=False) == 2
    assert "cl() {" in (tmp_path / ".zshrc").read_text()


def test_cc_warns_about_the_c_compiler_and_offers_cl(tmp_path, capsys):
    env = _env(tmp_path)
    asked = []
    assert shell_alias.install(env=env, compiler=True, ask=lambda q: asked.append(q) or "cl") == 0
    assert asked == ["Name the shortcut cc or cl? [cc/cl] "]
    assert "C compiler" in capsys.readouterr().out and "cl() {" in (tmp_path / ".zshrc").read_text()
    shell_alias.remove(env=env)
    assert shell_alias.install(env=env, compiler=True, ask=None) == 0  # not at a terminal: cc, with the way to cl
    out = capsys.readouterr().out
    assert "pointe alias install --name cl" in out and "cc() {" in (tmp_path / ".zshrc").read_text()
    shell_alias.remove(env=env)
    assert shell_alias.install(env=env, compiler=False, ask=pytest.fail) == 0  # no compiler: no question
    assert shell_alias.install(env=_env(tmp_path / "x"), compiler=True, ask=lambda q: "gcc") == 2


def test_another_shell_gets_the_line_to_add_itself(tmp_path, capsys):
    assert shell_alias.install("cc", env=_env(tmp_path, "/usr/bin/fish"), compiler=False) == 1
    assert 'cc() { claude "$@"; }' in capsys.readouterr().out and not list(tmp_path.iterdir())


def test_with_auto_join_off_install_says_the_shortcut_does_not_join(tmp_path, capsys):
    state = tmp_path / ".claude-voice"
    state.mkdir()
    (state / "prefs.json").write_text('{"sessions.auto_join": false}')
    shell_alias.install("cc", env=_env(tmp_path), compiler=False)
    assert "pointe auto-join on" in capsys.readouterr().out


def test_bin_pointe_alias_install_and_remove(tmp_path):
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "SHELL": "/bin/zsh",
           "CLAUDE_VOICE_STATE": str(tmp_path / "state")}
    run = lambda *a: subprocess.run([str(ROOT / "bin" / "pointe"), "alias", *a], env=env, capture_output=True, text=True,
                                    stdin=subprocess.DEVNULL)
    got = run("install", "--name", "cl")
    assert got.returncode == 0 and "cl() {" in (tmp_path / ".zshrc").read_text(), got.stdout + got.stderr
    assert "The Pointe shortcut is cl" in run("status").stdout
    assert run("remove").returncode == 0 and shell_alias.BEGIN not in (tmp_path / ".zshrc").read_text()


def test_pointe_setup_offers_it_once(tmp_path, monkeypatch):
    from pointe import terminal_setup

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("SHELL", "/bin/zsh")
    monkeypatch.delenv("ZDOTDIR", raising=False)
    installs, asked = [], []
    monkeypatch.setattr(terminal_setup.shell_alias, "install", lambda **k: installs.append(k) or 0)
    monkeypatch.setattr(terminal_setup, "ask", lambda q, default=False, **k: asked.append((q, default)) or True)
    assert terminal_setup.offer_shortcut() is True and len(installs) == 1
    assert "cc shortcut" in asked[0][0] and asked[0][1] is True
    (tmp_path / ".zshrc").write_text(shell_alias.block("cc"))
    asked.clear()
    assert terminal_setup.offer_shortcut() is False and asked == []  # there already: not asked again
    assert "offer_shortcut()" in Path(terminal_setup.__file__).read_text()


def test_bash_gets_bashrc_and_never_a_new_bash_profile_that_would_hide_profile(tmp_path, monkeypatch):
    """Ubuntu's ~/.profile puts ~/.local/bin on PATH and sources ~/.bashrc, and a bash login shell reads only the first
    of ~/.bash_profile and ~/.profile: pointe setup codex created ~/.bash_profile, and SSH logins lost pointe and uv."""
    from pointe import terminal_setup

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("SHELL", "/bin/bash")
    monkeypatch.setattr(terminal_setup.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(terminal_setup.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0))
    monkeypatch.setattr(terminal_setup, "ask", lambda q, default=False, **k: True)
    assert terminal_setup.codex() == 0
    assert not (tmp_path / ".bash_profile").exists() and terminal_setup.RC_MARK in (tmp_path / ".bashrc").read_text()
    (tmp_path / ".bash_profile").write_text("export A=1\n")  # a login file of its own that skips ~/.bashrc
    assert shell_alias.rc_file({"HOME": str(tmp_path), "SHELL": "/bin/bash"}) == tmp_path / ".bash_profile"
