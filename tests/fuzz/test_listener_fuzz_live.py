"""The fuzzer against a real daemon process, both listeners, for a few seconds: the acceptance run's short form.

The daemon is tests/fuzz/fuzz_rig.py (daemon.py's app, voice replaced, keys made up, no Keychain), on a throwaway state
folder and HOME, on ports drawn by tests/ports.py: never 7860 or 7443. The ten-minute run is the same code:

    uv run --locked python -I tests/fuzz/listener_fuzz.py --minutes 10
"""

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path[0:0] = [str(HERE), str(HERE.parent)]
import listener_fuzz as lf  # noqa: E402


@pytest.mark.slow
def test_a_short_run_against_a_live_daemon_finds_nothing_and_the_daemon_lives(tmp_path):
    with lf.Daemon(tmp_path) as daemon:
        assert {daemon.port, daemon.tls_port}.isdisjoint({7860, 7443})
        assert daemon.control() == 200, "the token opens the status: the listener is not refusing everything"
        report = lf.run(daemon.target(), lf.Generator(daemon.routes(), 5, daemon.port, daemon.tls_port), seconds=15,
                        health_every=50, alive=daemon.alive)
        assert daemon.alive() and daemon.control() == 200
        during = daemon.refusals()
        # Past the guard, with the token: Use this setup runs `pointe setup free --restart --during-call` on the Mac. The rig
        # refuses it, and that one refusal is all it records.
        status = daemon.send_with_token("POST", "/voice/setup", {"id": "free"})
        after = daemon.refusals()
    assert report.sent > 300 and report.clean, report.render(daemon.port, daemon.tls_port)
    tls = sum(n for listener, n in report.listeners.items() if listener == "tls")
    assert tls > 50 and report.statuses[403] > 100, report.render(daemon.port, daemon.tls_port)
    assert during == [], f"the daemon tried to start {[(r['event'], r['argv']) for r in during]}"
    assert status == 500 and [(r["event"], r["argv"][0][1:]) for r in after] == [("_run_on_the_mac", ["setup", "free", "--restart", "--during-call"])], (
        status, after)
