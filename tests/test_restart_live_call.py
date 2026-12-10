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


def _bin(tmp_path) -> tuple[Path, Path, dict]:
    """bin/pointe and bin/uv-sync beside a fake running voice-daemon, and a fake uv whose guard says a call is live
    unless told --during-call."""
    bin_ = tmp_path / "plugin" / "bin"
    bin_.mkdir(parents=True)
    for name in ("pointe", "uv-sync"):
        shutil.copy(ROOT / "bin" / name, bin_ / name)
    calls = tmp_path / "calls"
    (bin_ / "voice-daemon").write_text(f'#!/bin/bash\necho "daemon $*" >> {calls}\n[ "$1" = status ] && echo "running (pid 1)"\nexit 0\n')
    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "uv").write_text(f'#!/bin/bash\necho "uv $*" >> {calls}\ncase "$*" in *"keys.py guard"*--during-call*) exit 0 ;; '
                             '*"keys.py guard"*) echo "A call from the iPhone is live, on lantern: restarting ..."; exit 1 ;; '
                             'esac\nexit 0\n')
    for f in (*bin_.iterdir(), fake / "uv"):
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
