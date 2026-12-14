"""`pointe restart` over a live call (keys.py guard says which call, tests/test_restart_during_call.py): at a terminal
it asks, and only a yes ends the call; with no terminal it refuses with exit 3, which install.sh reads to keep Pointe
running from the old folder (tests/test_install.py)."""

import os
import pty
import select
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


GUARD_SAYS_A_CALL = ('*"keys.py guard"*) echo "A call from the iPhone is live, on lantern: restarting Pointe now would '
                     'end it, so Pointe keeps running as it is. It uses the change once restarted after the call '
                     '(pointe restart), or now, ending the call: pointe restart --during-call."; exit 3 ;; ')
# The guard itself failing (uv cannot sync, an import error): exit 1 or 2 with a traceback, which is not a call.
GUARD_BREAKS = '*"keys.py guard"*) echo "Traceback (most recent call last):" >&2; exit 1 ;; '


def _bin(tmp_path, guard: str = GUARD_SAYS_A_CALL) -> tuple[Path, Path, dict]:
    """bin/pointe and bin/uv-sync beside a fake running voice-daemon, and a fake uv whose guard says a call is live
    (exit 3) unless told --during-call."""
    bin_ = tmp_path / "plugin" / "bin"
    bin_.mkdir(parents=True)
    for name in ("pointe", "uv-sync"):
        shutil.copy(ROOT / "bin" / name, bin_ / name)
    calls = tmp_path / "calls"
    (bin_ / "voice-daemon").write_text(f'#!/bin/bash\necho "daemon $*" >> {calls}\n[ "$1" = status ] && echo "running (pid 1)"\nexit 0\n')
    # pointe update: a standalone install whose install.sh only notes that it ran
    standalone = tmp_path / "pointe-home" / "9.9.1"
    standalone.mkdir(parents=True)
    (standalone / "install.sh").write_text(f'#!/bin/bash\necho "install.sh $*" >> {calls}\nexit 0\n')
    (bin_ / "pointe-installs").write_text(f'#!/bin/bash\n[ "$1" = list ] && printf "standalone\\t9.9.1\\t%s\\n" "{standalone}"\nexit 0\n')
    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "uv").write_text(f'#!/bin/bash\necho "uv $*" >> {calls}\ncase "$*" in *"keys.py guard"*--during-call*) exit 0 ;; '
                             f'{guard}esac\nexit 0\n')
    for f in (*bin_.iterdir(), fake / "uv", standalone / "install.sh"):
        f.chmod(0o755)
    return bin_ / "pointe", calls, {"PATH": f"{fake}:/usr/bin:/bin", "HOME": str(tmp_path),
                                    "CLAUDE_VOICE_STATE": str(tmp_path / "state")}


def test_with_no_terminal_a_restart_over_a_call_is_refused_with_exit_3(tmp_path):
    pointe, calls, env = _bin(tmp_path)
    got = subprocess.run([str(pointe), "restart"], env=env, capture_output=True, text=True, timeout=30,
                         stdin=subprocess.DEVNULL)
    assert got.returncode == 3 and "A call from the iPhone is live" in got.stderr, got
    assert "daemon stop" not in calls.read_text()


def _at_a_terminal(argv: list[str], env: dict, answer: str) -> str:
    """Runs argv with a terminal of its own, types `answer` once it asks, and returns all it printed."""
    master, slave = pty.openpty()
    proc = subprocess.Popen(argv, env=env, stdin=slave, stdout=slave, stderr=slave, close_fds=True)
    os.close(slave)
    out, typed, deadline = b"", False, time.monotonic() + 30
    try:
        while time.monotonic() < deadline:
            if not typed and b"[y/N]" in out:
                os.write(master, answer.encode())
                typed = True
            if select.select([master], [], [], 0.2)[0]:
                try:
                    chunk = os.read(master, 4096)
                except OSError:  # Linux: the other end closed
                    break
                if not chunk:
                    break
                out += chunk
            elif proc.poll() is not None:
                break
    finally:
        os.close(master)
        proc.wait(timeout=10)
    return out.decode(errors="replace")


@pytest.mark.parametrize("answer, stopped", [("n\n", False), ("\n", False), ("y\n", True)])
def test_at_a_terminal_it_asks_and_only_yes_ends_the_call(tmp_path, answer, stopped):
    pointe, calls, env = _bin(tmp_path)
    said = _at_a_terminal([str(pointe), "restart"], env, answer)
    assert "A call from the iPhone is live" in said and "Restart now, ending the call? [y/N]" in said, said
    assert ("daemon stop" in calls.read_text()) is stopped, said


def test_a_guard_that_fails_is_not_a_live_call(tmp_path):
    """Only the guard's exit 3 says a call is live: a guard that could not run (uv, an import error) is said as that,
    and nothing restarts, asks to end a call, or claims one."""
    pointe, calls, env = _bin(tmp_path, GUARD_BREAKS)
    got = subprocess.run([str(pointe), "restart"], env=env, capture_output=True, text=True, timeout=30,
                         stdin=subprocess.DEVNULL)
    assert got.returncode == 1, got
    assert "could not tell whether a call is live" in got.stderr and "A call" not in got.stderr, got.stderr
    assert "daemon stop" not in calls.read_text()


def test_at_a_terminal_a_guard_that_fails_asks_nothing(tmp_path):
    pointe, calls, env = _bin(tmp_path, GUARD_BREAKS)
    said = _at_a_terminal([str(pointe), "restart"], env, "y\n")
    assert "[y/N]" not in said and "could not tell whether a call is live" in said, said
    assert "daemon stop" not in calls.read_text()


def test_an_update_during_a_call_names_the_update_command_not_a_restart(tmp_path):
    """Following the line must update: `pointe restart --during-call` ends the call and installs nothing."""
    pointe, calls, env = _bin(tmp_path)
    got = subprocess.run([str(pointe), "update"], env=env, capture_output=True, text=True, timeout=30,
                         stdin=subprocess.DEVNULL)
    assert got.returncode == 1, got
    assert "A call from the iPhone is live, on lantern" in got.stderr, got.stderr
    assert "pointe update --during-call" in got.stderr and "pointe restart" not in got.stderr, got.stderr
    assert "install.sh" not in calls.read_text()


def test_an_update_told_during_call_installs(tmp_path):
    pointe, calls, env = _bin(tmp_path)
    got = subprocess.run([str(pointe), "update", "--during-call"], env=env, capture_output=True, text=True, timeout=30,
                         stdin=subprocess.DEVNULL)
    assert got.returncode == 0 and "install.sh --update" in calls.read_text(), got


def test_an_update_whose_guard_fails_installs_nothing_and_says_why(tmp_path):
    pointe, calls, env = _bin(tmp_path, GUARD_BREAKS)
    got = subprocess.run([str(pointe), "update"], env=env, capture_output=True, text=True, timeout=30,
                         stdin=subprocess.DEVNULL)
    assert got.returncode == 1 and "could not tell whether a call is live" in got.stderr, got
    assert "install.sh" not in calls.read_text()
