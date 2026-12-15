"""`pointe setup codex` and `pointe setup opencode`: the codex line it writes into the shell's startup file, and the
words it says on a machine that is not a Mac."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
from pointe import terminal_setup  # noqa: E402
from pointe import uninstall  # noqa: E402

OLD_ALIAS = """alias codex='command codex app-server daemon start >/dev/null 2>&1; command codex --remote unix:// -C "$PWD"'"""
SHELLS = [s for s in ("bash", "zsh") if shutil.which(s)]


def _typed(tmp_path, shell: str, lines: list[str]) -> list[str]:
    """Each line typed after the codex line, in `shell`; what the fake codex was run with, one entry per run."""
    fake, work = tmp_path / "fake", tmp_path / "shop"
    fake.mkdir()
    work.mkdir()
    log = tmp_path / "codex-runs"
    (fake / "codex").write_text(f'#!/bin/sh\nprintf "%s|" "$@" >> "{log}"\necho >> "{log}"\n')
    (fake / "codex").chmod(0o755)
    script = tmp_path / "typed.sh"
    script.write_text("\n".join(["shopt -s expand_aliases" if shell == "bash" else "", terminal_setup.CODEX_ALIAS,
                                 f'cd "{work}"', *lines, ""]))
    argv = [shell, "--norc", "--noprofile", str(script)] if shell == "bash" else [shell, "-f", str(script)]
    got = subprocess.run(argv, env={"PATH": f"{fake}:/usr/bin:/bin", "HOME": str(tmp_path)}, capture_output=True,
                         text=True, timeout=30)
    assert got.returncode == 0, got.stderr
    return [line.rstrip("|").replace(str(work.resolve()), "<here>").replace(str(work), "<here>")
            for line in log.read_text().splitlines()]


@pytest.mark.parametrize("shell", SHELLS)
def test_the_codex_line_sends_the_tui_to_the_shared_app_server_and_leaves_other_commands_alone(tmp_path, shell):
    """Codex 0.160 refuses --remote on every subcommand but the TUI's own (`--remote unix://` is only supported for
    interactive TUI commands, not `codex exec`): the old alias broke codex exec, codex login and the rest."""
    runs = _typed(tmp_path, shell, ["codex", 'codex "fix the failing test"', "codex resume --last", "codex exec hi",
                                    "codex login", "codex mcp list", "codex review"])
    start, remote = "app-server|daemon|start", "--remote|unix://|-C|<here>"
    assert runs == [start, remote, start, f"{remote}|fix the failing test", start, f"{remote}|resume|--last",
                    "exec|hi", "login", "mcp|list", "review"]


def test_uninstall_still_finds_the_codex_line():
    text = f"export EDITOR=vi\n\n{terminal_setup.RC_MARK}\n{terminal_setup.CODEX_ALIAS}\n"
    assert uninstall._without_alias(text) == "export EDITOR=vi\n"


@pytest.fixture
def codex_here(tmp_path, monkeypatch):
    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "codex").write_text("#!/bin/sh\nexit 0\n")
    (fake / "codex").chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake}:/usr/bin:/bin")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("SHELL", "/bin/zsh")
    monkeypatch.delenv("ZDOTDIR", raising=False)
    return tmp_path / ".zshrc"


@pytest.mark.parametrize("answer", ["y", "n"])
def test_setup_codex_offers_to_replace_the_old_line(codex_here, monkeypatch, capsys, answer):
    codex_here.write_text(f"export EDITOR=vi\n\n{terminal_setup.RC_MARK}\n{OLD_ALIAS}\n")
    monkeypatch.setattr("builtins.input", lambda q: answer)
    assert terminal_setup.codex() == 0
    want = terminal_setup.CODEX_ALIAS if answer == "y" else OLD_ALIAS
    assert codex_here.read_text() == f"export EDITOR=vi\n\n{terminal_setup.RC_MARK}\n{want}\n"
    assert "older codex line" in capsys.readouterr().out


def test_setup_codex_with_the_current_line_changes_nothing(codex_here, monkeypatch, capsys):
    codex_here.write_text(f"{terminal_setup.RC_MARK}\n{terminal_setup.CODEX_ALIAS}\n")
    monkeypatch.setattr("builtins.input", lambda q: pytest.fail(f"asked {q!r}"))
    assert terminal_setup.codex() == 0 and "has it already" in capsys.readouterr().out


@pytest.mark.parametrize("system,word", [("Linux", "machine"), ("Darwin", "Mac")])
def test_setup_names_this_machine_as_it_is(tmp_path, monkeypatch, capsys, system, word):
    monkeypatch.setattr(terminal_setup.platform, "system", lambda: system)
    monkeypatch.setenv("PATH", str(tmp_path))  # neither codex nor opencode here
    assert terminal_setup.codex() == 1 and terminal_setup.opencode() == 1
    said = capsys.readouterr().out
    assert f"Codex is not on this {word}" in said and f"OpenCode is not on this {word}" in said
    assert ("Mac" in said) == (system == "Darwin")


def test_setup_yes_takes_each_questions_default_and_reads_no_answer(tmp_path, monkeypatch, capsys):
    """`pointe setup --yes` was a usage error. It runs the guided setup with each question's default answer, said
    beside the question, and reads nothing from the terminal."""
    import json

    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(terminal_setup, "YES", False, raising=False)
    monkeypatch.setattr(terminal_setup.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(terminal_setup, "chrome", lambda: True)
    monkeypatch.setattr(terminal_setup, "run", lambda *a: 0)
    monkeypatch.setattr(terminal_setup.shutil, "which", lambda name: None)
    monkeypatch.setattr(terminal_setup, "missing", lambda s: list(s.keys))  # no key saved
    monkeypatch.setattr("builtins.input", lambda q: pytest.fail(f"asked {q!r}"))
    assert terminal_setup.main(["--yes", "--no-open"]) == 0
    out = capsys.readouterr().out
    assert "Start with Free start? [Y/n] yes" in out and "Save the Gemini key: pointe key gemini" in out, out
    assert json.loads((tmp_path / "config.json").read_text())["setup"] == "free"
    assert terminal_setup.ask("Add it to ~/.zshrc?") is False, "a question whose default is no is answered no"
    assert terminal_setup.ask("Add a cc shortcut?", default=True, startup_file=True) is False
    assert "leaves your shell's startup file alone" in capsys.readouterr().out


def test_when_the_page_does_not_open_setup_never_says_to_type_the_page_key(tmp_path, monkeypatch, capsys):
    """An address with the page key typed into a browser stays in its history: voice-open's own line says why it did
    not open, and pointe open asks for a new one-time code."""
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(terminal_setup, "YES", False, raising=False)
    monkeypatch.setattr(terminal_setup.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(terminal_setup, "chrome", lambda: True)
    monkeypatch.setattr(terminal_setup, "desktop", lambda: True)
    monkeypatch.setattr(terminal_setup, "run", lambda *a: 1 if a[0] == "voice-open" else 0)
    monkeypatch.setattr(terminal_setup.shutil, "which", lambda name: None)
    monkeypatch.setattr(terminal_setup, "missing", lambda s: [])
    monkeypatch.setattr("builtins.input", lambda q: pytest.fail(f"asked {q!r}"))
    terminal_setup.main(["--yes"])
    out = capsys.readouterr().out
    assert "The page did not open by itself" in out and "pointe open" in out, out
    assert "?key=" not in out and "page_key" not in out, out


def _first_call(tmp_path, monkeypatch, heard: int, desktop: bool = True) -> tuple[int, list]:
    """`pointe setup --yes` with its keys saved, whose first-call check ends with exit code `heard`."""
    ran = []
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(terminal_setup, "YES", False, raising=False)
    monkeypatch.setattr(terminal_setup.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(terminal_setup, "chrome", lambda: True)
    monkeypatch.setattr(terminal_setup, "desktop", lambda: desktop)
    monkeypatch.setattr(terminal_setup, "run", lambda *a: ran.append(a) or (heard if a[0] == "claude-voice-attach" else 0))
    monkeypatch.setattr(terminal_setup.shutil, "which", lambda name: None)
    monkeypatch.setattr(terminal_setup, "missing", lambda s: [])
    return terminal_setup.main(["--yes"]), ran


def test_setup_says_done_only_when_pointe_answered_the_first_words(tmp_path, monkeypatch, capsys):
    code, ran = _first_call(tmp_path, monkeypatch, heard=0)
    out = capsys.readouterr().out
    assert ("claude-voice-attach", "heard", "180") in ran
    assert code == 0 and "\nDone. Setup: " in out and "not checked yet" not in out, out
    assert (tmp_path / "setup-done").exists()


@pytest.mark.parametrize("case", ["nobody was heard", "no desktop", "answered before"])
def test_setup_whose_first_call_was_not_checked_says_so_and_how_to_try_again(tmp_path, monkeypatch, capsys, case):
    """The check's answer was dropped: setup printed "Done" over a call nobody had heard. An answer from an earlier
    call (first-hello was there before this one) says nothing about this one either."""
    code, ran = _first_call(tmp_path, monkeypatch, heard=3 if case == "answered before" else 1,
                            desktop=case != "no desktop")
    out = capsys.readouterr().out
    assert "Installed. First call not checked yet." in out and "Done" not in out, out
    assert "pointe open" in out and "say hello" in out, "how to try again"
    assert not (tmp_path / "setup-done").exists()
    assert code == 0, "0: Pointe is installed and runs; the words say whether the first call was checked"


def _heard(state: Path, secs: str = "1") -> subprocess.CompletedProcess:
    return subprocess.run([str(ROOT / "bin" / "claude-voice-attach"), "heard", secs], capture_output=True, text=True, timeout=30,
                          env={"PATH": "/usr/bin:/bin", "HOME": str(state), "CLAUDE_VOICE_STATE": str(state)})


def test_the_first_call_check_counts_only_a_hello_answered_now(tmp_path):
    import os
    import time

    marker = tmp_path / "first-hello"
    assert _heard(tmp_path).returncode == 1
    marker.write_text("hello answered\n")
    got = _heard(tmp_path)
    assert got.returncode == 0 and "Pointe heard you. You're set up." in got.stdout
    old = time.time() - 3600
    os.utime(marker, (old, old))
    got = _heard(tmp_path)
    assert got.returncode == 3 and "You're set up" not in got.stdout and "before" in got.stdout
    for words in ("", "calls before this marker\n"):  # an older Pointe's marker, and one written for an earlier journal
        marker.write_text(words)
        assert _heard(tmp_path).returncode == 3, words


def test_setup_yes_adds_no_shortcut_to_the_shells_startup_file(tmp_path, monkeypatch):
    """The cc shortcut's question defaults to yes, and its yes edits ~/.zshrc or ~/.bashrc: --yes leaves it to you."""
    monkeypatch.setattr(terminal_setup, "YES", True)
    monkeypatch.setattr(terminal_setup.shell_alias, "rc_file", lambda: tmp_path / ".zshrc")
    monkeypatch.setattr(terminal_setup.shell_alias, "install", lambda **k: pytest.fail("the startup file was edited"))
    assert terminal_setup.offer_shortcut() is False



def _pointe_setup(tmp_path, *args: str, tty: bool) -> str:
    """bin/pointe setup beside scripts that only write down that they ran; stdin a terminal or not. What ran."""
    import os
    import pty

    bin_ = tmp_path / "plugin" / "bin"
    bin_.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "bin" / "pointe", bin_ / "pointe")
    calls, fake = tmp_path / "calls", tmp_path / "fake"
    fake.mkdir(exist_ok=True)
    calls.unlink(missing_ok=True)
    recorder = f'#!/bin/bash\necho "$(basename "$0") $*" >> {calls}\nexit 0\n'
    for name in ("uv-sync", "voice-first-run", "pointe-python"):
        (bin_ / name).write_text(recorder)
    (fake / "uv").write_text(recorder)
    for f in (*bin_.iterdir(), *fake.iterdir()):
        f.chmod(0o755)
    main, side = pty.openpty() if tty else (None, None)
    try:
        got = subprocess.run([str(bin_ / "pointe"), "setup", *args], env={"PATH": f"{fake}:/usr/bin:/bin", "HOME": str(tmp_path)},
                             capture_output=True, text=True, stdin=side if tty else subprocess.DEVNULL, timeout=30)
    finally:
        for fd in (main, side):
            if fd is not None:
                os.close(fd)
    assert got.returncode == 0, got.stderr
    return calls.read_text()


@pytest.mark.parametrize("args,tty,runs", [
    (("--yes",), True, "terminal_setup.py --yes"),
    (("--yes",), False, "setups.py --yes"),  # Claude's Bash tool, a script: the list, never a window or a question
    (("--yes", "--no-open"), False, "terminal_setup.py --no-open --yes"),  # --no-open opens nothing, asks nothing
    (("--no-open", "--yes"), False, "terminal_setup.py --no-open --yes"),
    (("--yes", "free"), True, "setups.py free --yes"),
    (("free", "--yes"), True, "setups.py free --yes"),
    (("--yes", "codex"), True, "terminal_setup.py codex --yes"),
])
def test_bin_pointe_setup_yes_runs_the_guided_setup_only_at_a_terminal(tmp_path, args, tty, runs):
    """`pointe setup --yes` was a usage error."""
    assert runs in _pointe_setup(tmp_path, *args, tty=tty)


@pytest.mark.parametrize("args", [["--yes"], ["free", "--yes"], ["--yes", "free"]])
def test_setups_takes_yes_in_any_place(tmp_path, monkeypatch, capsys, args):
    from pointe import setups

    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path / "state"))
    monkeypatch.setattr(setups, "_missing_keys", lambda s: [])
    monkeypatch.setattr(setups, "_saved_and_refused", lambda: (set(), set()))
    assert setups.main(args) == 0, capsys.readouterr().out
