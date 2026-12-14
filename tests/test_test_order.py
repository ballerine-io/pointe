"""Tests that pass alone must pass after the ones that ran before them in one process.

test_o100 (test_orchestrator.py) replaced daemon.post_channel by plain assignment, so it stayed replaced for the rest
of the process: test_alerts.py's tap to a channel session then "reached" the stub and never the channel (CI, run
in one worker after test_orchestrator.py). Each pair here is run in that order, in one pytest process.

    uv run pytest -q tests/test_test_order.py
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

PAIRS = [("tests/test_orchestrator.py::test_o100_a_yes_that_answered_a_permission_gets_one_reply",
          "tests/test_alerts.py::test_a_tap_reaches_a_channel_session_before_any_call_has_run")]


@pytest.mark.parametrize("first,then", PAIRS)
def test_a_test_passes_after_the_one_that_ran_before_it(first, then):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "CI"))}
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:randomly", "-p", "no:cacheprovider",
                          "-n", "0", first, then], cwd=ROOT, env=env, capture_output=True, text=True, timeout=240)
    assert run.returncode == 0, run.stdout[-3000:] + run.stderr[-2000:]
    assert "2 passed" in run.stdout, run.stdout[-2000:]
