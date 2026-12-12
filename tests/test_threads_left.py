"""A background thread of Pointe's own ends with the test that started it, and no test makes `time.sleep` a no-op for
every thread. On 2026-11-30 both met in one xdist worker: the daemon's lifespan (a `with TestClient(daemon.app)`) left
its loop watchdog running, a later test replaced time.sleep with a no-op, the watchdog spun without a pause, and that
test's file copies, 3 s alone, ran over 300 s (tests/conftest.py, `_daemon_threads_end_with_their_test`, `no_sleep`)."""

import re
import threading
import time
from pathlib import Path

import conftest
from pointe import watchdog

ROOT = Path(__file__).resolve().parents[1]
GONE_LOOP = -1  # no thread has this id: a loop that has ended, so the watchdog finds it stalled from the start


def test_the_watchdog_stops_when_asked():
    before = set(threading.enumerate())
    watch = watchdog.start(GONE_LOOP)
    assert [t.name for t in threading.enumerate() if t not in before] == ["loop-watchdog"]
    watch.stop()
    watch.join(2)
    assert not watch.is_alive()


def test_a_leaked_watchdog_beside_a_no_op_sleep_does_not_spin(monkeypatch):
    """The bad co-location, forced: a watchdog whose loop is gone, and time.sleep a no-op for the whole process."""
    watch = watchdog.start(GONE_LOOP)
    try:
        monkeypatch.setattr(time, "sleep", lambda secs: None)
        cpu = time.process_time()
        threading.Event().wait(0.5)
        assert time.process_time() - cpu < 0.2, "the watchdog spins when time.sleep returns at once"
    finally:
        watch.stop()
        watch.join(2)


def test_a_thread_of_pointe_left_running_is_stopped_and_named():
    before = set(threading.enumerate())
    watch = watchdog.start(GONE_LOOP)
    assert conftest.end_daemon_threads(before) == ["loop-watchdog"]
    assert not watch.is_alive()
    assert conftest.end_daemon_threads(before) == []


def test_the_daemons_lifespan_stops_its_watchdog_when_it_ends(monkeypatch):
    """Ended, not only asked to stop: on a loaded CI runner the thread was still alive when the lifespan returned, and
    the leak check failed (CI, 2026-12-01, before 0.12.3). A watchdog slow to leave its loop makes that happen every time."""
    from pointe import daemon

    run = watchdog.Watchdog.run
    monkeypatch.setattr(watchdog.Watchdog, "run", lambda self: (run(self), threading.Event().wait(0.3)))
    monkeypatch.setattr(daemon, "setup", lambda: "test setup")
    monkeypatch.setattr(daemon, "_start_journal", lambda: None)
    monkeypatch.setattr(daemon, "_liveness", lambda: __import__("asyncio").sleep(0))
    from fastapi.testclient import TestClient

    before = set(threading.enumerate())
    with TestClient(daemon.app):
        assert [t.name for t in threading.enumerate() if t not in before and t.name == "loop-watchdog"]
    assert [t.name for t in threading.enumerate() if t not in before and t.name == "loop-watchdog"] == []


def test_no_test_makes_time_sleep_a_no_op_for_every_thread():
    """`monkeypatch.setattr(module.time, "sleep", ...)` replaces the shared time module's sleep; `no_sleep(module)` gives
    the module under test a time of its own."""
    shared = re.compile(r"""setattr\(\s*(?:[\w.]+\.)?time\s*,\s*["']sleep["']""")
    found = [f"{p.name}:{i}" for p in sorted((ROOT / "tests").glob("*.py")) if p.name != Path(__file__).name
             for i, line in enumerate(p.read_text().splitlines(), 1) if shared.search(line)]
    assert not found, "use the no_sleep fixture (tests/conftest.py): " + ", ".join(found)
