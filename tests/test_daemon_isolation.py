"""The daemon module is shared by every test in a process (tests/test_orchestrator.py `d`): what one test leaves in it
must not reach the next."""

import json

from pointe import daemon
from test_orchestrator import d  # noqa: F401  (d is the daemon fixture)


def test_a_daemon_test_starts_with_nothing_an_earlier_test_left_waiting(request, monkeypatch, tmp_path):
    """As a test whose assertion failed before its own clean-up: a question left open named itself in the next call's
    greeting, so the model never got the first turn (tests/test_first_hello.py), its item stayed open, and the brain
    kept its answer tool. The leak is made here, then the fixture is set up as for the next test."""
    earlier = daemon.attention.Store(tmp_path / "earlier")
    request.addfinalizer(earlier.close)
    # the earlier test's leftovers go into objects of this test's own, which monkeypatch puts back at its end
    monkeypatch.setattr(daemon, "ATTENTION", earlier)
    monkeypatch.setattr(daemon.TOOLS, "_standard_tools", list(daemon.TOOLS.standard_tools))
    monkeypatch.setattr(daemon.ASKS, "asks", {})
    daemon.ASKS.open("Which region should the retry fix ship to first?", [], "Codex in billing")
    assert daemon.ASKS.opening_note() and daemon.ATTENTION.open_items() and daemon.ANSWER_TOOL in daemon.TOOLS.standard_tools
    d = request.getfixturevalue("d")
    assert not d.ATTENTION.open_items() and d.ANSWER_TOOL not in d.TOOLS.standard_tools  # before a sweep could close it
    assert not d.ASKS.asks and d.ASKS.opening_note() is None and d.ASKS.voice_used_at == 0.0


def test_a_daemon_test_starts_with_no_session_notes_an_earlier_test_saved(request):
    """The state folder is fixed by the first import and shared by every test in a process: notes an earlier test saved
    there for session s1 (tests/test_brief_prune.py; tests/test_security.py when its folder was that one) were the next
    test's notes on its own s1, and its call skipped the "still catching up" greeting (tests/test_first_hello.py)."""
    from test_orchestrator import add

    left = daemon.STATE_DIR / "briefs" / "s1.json"
    left.parent.mkdir(parents=True, exist_ok=True)
    request.addfinalizer(lambda: left.unlink(missing_ok=True))
    left.write_text(json.dumps({"brief": {"goal": "Ship the export"}, "size": 10}))
    d = request.getfixturevalue("d")
    assert d._brief_of(add(d, "s1", "billing")) is None


def test_what_a_daemon_test_keeps_for_a_session_that_left_ends_with_it(request):
    """The registry keeps, for sessions that left, the name the user gave each (so a reopen gets it back), the ones the
    user took off the voice and the Sessions manager's Left the voice. A name one test kept for session a renamed every
    later test's session a in that process: tests/test_http.py registered "alpha/main" and got "alpha" back, six tests
    failing whenever xdist ran them after tests/test_sessions_manager_api.py. They go into stores of the test's own."""
    from test_orchestrator import add

    shared = {kept: getattr(daemon.REGISTRY, kept) for kept in ("kept_names", "left", "gone")}
    d = request.getfixturevalue("d")
    s = add(d, "isolation-kept", "alpha", named_by="user")
    d.REGISTRY.took_off(s)
    d.REGISTRY.remove(s.id)
    assert all(s.id in getattr(d.REGISTRY, kept) for kept in shared)
    assert not [kept for kept, store in shared.items() if s.id in store]


def test_a_daemon_test_starts_with_no_memory_line_an_earlier_test_kept_on_a_screen(request, monkeypatch, tmp_path):
    """Memory's routes keep the store the daemon made at its import (api/memory.py), so a test that patched d.MEMORY
    still kept its screen's line in the shared one (tests/test_memory_hook.py's confirm). The line waited to be said at
    the next turn surely in the owner's voice, in any later test of that process: in tests/test_drive.py that turn was
    a yes in drive mode, the announcement closed the request's window, and the yes approved nothing."""
    from test_orchestrator import client_for

    earlier = daemon.memory.Memory(tmp_path / "earlier", prefs=lambda: daemon.PREFS)
    for name, value in vars(earlier).items():  # the shared store holds the earlier test's lines until this test ends
        monkeypatch.setattr(daemon.MEMORY, name, value, raising=False)
    daemon.MEMORY.add("release notes go last", how="typed", where="page")
    d = request.getfixturevalue("d")
    assert not d.MEMORY.unannounced() and not d.memory.unannounced()
    assert client_for(d).post("/voice/memory/add", json={"text": "tests run first"}).json()["kind"] == "kept"
    assert [line.text for line in d.MEMORY.unannounced()] == ["tests run first"]  # the routes' store is this test's own
