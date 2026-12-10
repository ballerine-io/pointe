"""bin/voice-daemon's own start: what it leaves in the state folder for the next start and for a person reading it.
The daemon here is a tiny server behind a fake uv (tests/test_start_race.py's rig): nothing calls a vendor."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from test_start_race import _kill_listeners, _make

pytestmark = pytest.mark.skipif(not shutil.which("lsof") or sys.platform == "win32", reason="needs lsof")


@pytest.fixture
def plugin(tmp_path):
    made = _make(tmp_path)
    yield made
    script, env, port, *_ = made
    subprocess.run([str(script), "stop"], env=env, capture_output=True, timeout=60)
    _kill_listeners(port)


def _start(script: Path, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run([str(script), "ensure"], env=env, capture_output=True, text=True, timeout=60)


def test_a_start_keeps_the_last_runs_log_beside_the_new_one(plugin):
    """The log of a run that crashed is the evidence, and the start that recovers from the crash used to delete it."""
    script, env, port, state, *_ = plugin
    state.mkdir(parents=True, exist_ok=True)
    (state / "daemon.log").write_text("the run before: Traceback (most recent call last)\n")
    got = _start(script, env)
    assert got.returncode == 0, got.stdout + got.stderr
    assert (state / "daemon.log.1").read_text() == "the run before: Traceback (most recent call last)\n"
    assert "the run before" not in (state / "daemon.log").read_text()
    assert oct((state / "daemon.log.1").stat().st_mode & 0o777) == "0o600"  # it holds session content
    subprocess.run([str(script), "stop"], env=env, capture_output=True, timeout=60)
    assert _start(script, env).returncode == 0
    assert "the run before" not in (state / "daemon.log.1").read_text(), "one run kept, not every run"


def test_the_token_is_made_without_openssl(plugin):
    """A Linux box may have no openssl: the token comes from Pointe's own Python, and a start never leaves an empty one."""
    script, env, port, state, fake, _ = plugin
    (fake / "openssl").write_text("#!/bin/sh\nexit 127\n")
    (fake / "openssl").chmod(0o755)
    venv = script.parents[1] / ".venv" / "bin"
    venv.mkdir(parents=True)
    (venv / "python").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')  # a wrapper, never a link to a real binary
    (venv / "python").chmod(0o755)
    got = _start(script, env)
    assert got.returncode == 0, got.stdout + got.stderr
    assert re.fullmatch(r"[0-9a-f]{48}", (state / "token").read_text().strip())
    assert oct((state / "token").stat().st_mode & 0o777) == "0o600"


def test_a_start_that_cannot_make_a_token_says_so_and_leaves_none(plugin):
    script, env, port, state, fake, _ = plugin
    (fake / "openssl").write_text("#!/bin/sh\nexit 127\n")
    (fake / "openssl").chmod(0o755)
    got = _start(script, env)  # no .venv in this copy, and no openssl
    assert got.returncode == 1 and "token" in got.stderr, got.stdout + got.stderr
    assert not (state / "token").exists()
