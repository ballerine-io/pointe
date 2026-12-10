"""bin/voice-daemon's own start: what it leaves in the state folder for the next start and for a person reading it.
The daemon here is a tiny server behind a fake uv (tests/test_start_race.py's rig): nothing calls a vendor."""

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
