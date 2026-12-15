"""Join every Claude Code session (pointe/auto_join.py): the daemon's side of the plugin's auto-join hook. A session
joins as it starts; a compaction, a /clear (a new id in the same process) or a reopen (`claude --resume`, the same id in
a new process) keep it the one Pointe session it was, with its id, name and notes; the setting off, or the user having
taken it off the voice, joins nothing.

Why sessions dropped off before (the root causes these tests hold):
- A reopened session is a new process. The registration was tied to the old one: `_reap_dead` dropped it when it exited,
  and nothing joined the new one. The name the user gave it was lost too: a join built the session from scratch.
- After a /clear (or /resume inside a session) Claude Code runs the same process under a new id, and its hooks carry that
  id. The daemon looked hooks up by the id the session joined with, so its permission prompts silently went back to the
  terminal, `/pointe:leave` said it was not on the voice, and joining it again made a second session of the same process.

    uv run --locked pytest -q tests/test_auto_join.py
"""

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]

SOCKET = "/tmp/cc-socks/synthetic-4242.sock"


@pytest.fixture
def client(tmp_path, monkeypatch):
    (tmp_path / "token").write_text("secret")
    os.environ["CLAUDE_VOICE_STATE"] = str(tmp_path)
    from pointe import daemon
    from fastapi.testclient import TestClient
    from pointe.prefs import Prefs

    monkeypatch.setattr(daemon, "TOKEN", "secret")
    monkeypatch.setattr(daemon, "PREFS", Prefs(tmp_path / "prefs.json"))
    monkeypatch.setattr(daemon, "STATE_DIR", tmp_path)
    for kept in (daemon.REGISTRY.sessions, daemon.REGISTRY.departed, daemon.REGISTRY.kept_names, daemon.REGISTRY.left,
                 daemon.REGISTRY.left_early):
        kept.clear()
    daemon.REGISTRY.active_id, daemon.REGISTRY.recent = None, []
    monkeypatch.setattr(daemon.REGISTRY, "path", None)
    yield daemon, TestClient(daemon.app, base_url="http://127.0.0.1:7860", cookies={"pointe_local": daemon.PAGE_KEY})
    for kept in (daemon.REGISTRY.sessions, daemon.REGISTRY.departed, daemon.REGISTRY.kept_names, daemon.REGISTRY.left,
                 daemon.REGISTRY.left_early):
        kept.clear()
    daemon.REGISTRY.active_id = None


def _join(client, sid, *, auto=True, pid=None, socket=SOCKET, name="", cwd="/tmp/shop", transcript=None, **extra):
    body = {"id": sid, "cwd": cwd, "pid": pid or os.getpid(), "transcript": transcript or f"/tmp/projects/{sid}.jsonl",
            "inbox_socket": socket, "inbox_token": "synthetic-inbox-token", "name": name or Path(cwd).name, **extra}
    if auto:
        body["auto"] = True
    return client.post("/voice/register", headers={"authorization": "Bearer secret"}, json=body)


def test_a_new_session_joins_by_itself_with_the_setting_on_by_default(client):
    daemon, http = client
    assert daemon.PREFS.get("sessions.auto_join") is True
    assert _join(http, "aaaa1111").json()["name"] == "shop"
    assert list(daemon.REGISTRY.sessions) == ["aaaa1111"]


def test_with_the_setting_off_the_hook_joins_nothing_and_a_join_by_hand_still_works(client):
    daemon, http = client
    daemon.PREFS.update({"sessions.auto_join": False})
    assert _join(http, "aaaa1111").json() == {"name": None, "active": False, "joined": False}
    assert daemon.REGISTRY.sessions == {}
    assert _join(http, "aaaa1111", auto=False).json()["name"] == "shop"  # /pointe:voice
    assert list(daemon.REGISTRY.sessions) == ["aaaa1111"]


def test_compaction_keeps_the_one_session(client):
    daemon, http = client
    _join(http, "aaaa1111")
    daemon.REGISTRY.rename("aaaa1111", "billing")
    daemon.REGISTRY.sessions["aaaa1111"].named_by = "user"
    assert _join(http, "aaaa1111").json()["name"] == "billing"  # SessionStart source=compact: the same id
    assert list(daemon.REGISTRY.sessions) == ["aaaa1111"]


def test_a_clear_is_the_same_session_under_its_new_id_not_a_second_one(client):
    daemon, http = client
    _join(http, "aaaa1111")
    daemon.REGISTRY.rename("aaaa1111", "billing")
    daemon.REGISTRY.sessions["aaaa1111"].named_by = "user"
    # SessionStart source=clear: a new id and file, the same process and inbox socket
    assert _join(http, "bbbb2222", transcript="/tmp/projects/bbbb2222.jsonl").json()["name"] == "billing"
    assert list(daemon.REGISTRY.sessions) == ["aaaa1111"]
    session = daemon.REGISTRY.sessions["aaaa1111"]
    assert session.transcript == "/tmp/projects/bbbb2222.jsonl"
    # Its hooks now carry the new id: the permission hook and /pointe:leave still find it (they did not before)
    assert daemon.REGISTRY.find("bbbb2222") is session
    assert daemon.REGISTRY.find("aaaa1111") is session
    assert daemon.REGISTRY.find("cccc3333") is None
    assert http.post("/voice/disconnect", json={"id": "bbbb2222"}).status_code == 200
    assert daemon.REGISTRY.sessions == {}


def _cleared(daemon, http, pid=None):
    """A session the user named, then /clear: it runs on under the new id bbbb2222 in the same process."""
    _join(http, "aaaa1111", pid=pid)
    daemon.REGISTRY.rename("aaaa1111", "billing")
    daemon.REGISTRY.sessions["aaaa1111"].named_by = "user"
    assert _join(http, "bbbb2222", pid=pid, transcript="/tmp/projects/bbbb2222.jsonl").json()["name"] == "billing"


def test_a_cleared_session_resumed_at_once_is_the_same_session_not_a_second_one(client):
    """e2e-0120 live (fake Claude Code process, real hook): /clear, quit, `claude --resume` (the id after the clear,
    a new process and inbox) before Pointe saw the exit made a second session "shop/main-2"; the reaper then dropped
    the first, and the name the user gave was gone."""
    daemon, http = client
    _cleared(daemon, http, pid=_exits())
    got = _join(http, "bbbb2222", socket="/tmp/cc-socks/synthetic-new.sock", transcript="/tmp/projects/bbbb2222.jsonl")
    assert got.json()["name"] == "billing"
    assert list(daemon.REGISTRY.sessions) == ["aaaa1111"] and daemon.REGISTRY.sessions["aaaa1111"].pid == os.getpid()
    asyncio.run(daemon._reap_dead())
    assert [s.name for s in daemon.REGISTRY.sessions.values()] == ["billing"], "the new process is alive: it stays"


def test_a_cleared_session_resumed_after_it_dropped_gets_its_name_back(client):
    daemon, http = client
    _cleared(daemon, http, pid=_exits())
    asyncio.run(daemon._reap_dead())
    assert daemon.REGISTRY.sessions == {}
    got = _join(http, "bbbb2222", socket="/tmp/cc-socks/synthetic-new.sock", transcript="/tmp/projects/bbbb2222.jsonl")
    assert got.json()["name"] == "billing"


def test_a_cleared_session_the_user_took_off_is_not_put_back_by_a_resume(client):
    daemon, http = client
    _cleared(daemon, http)
    http.post("/voice/disconnect", json={"name": "billing"})
    assert _join(http, "bbbb2222", socket="/tmp/cc-socks/synthetic-new.sock", pid=_exits()).json()["joined"] is False


def test_a_session_taken_off_before_its_join_arrived_stays_off(client):
    """The hook joins in the background, so /pointe:leave can come first: the join after it adds nothing."""
    daemon, http = client
    body = {"id": "aaaa1111", "pid": os.getpid(), "inbox_socket": SOCKET}
    assert http.post("/voice/disconnect", json=body).status_code == 404  # it was not on the voice
    assert _join(http, "aaaa1111").json()["joined"] is False
    assert _join(http, "bbbb2222").json()["joined"] is False, "nor after a /clear: the same process, a new id"
    assert daemon.REGISTRY.sessions == {}
    assert _join(http, "aaaa1111", auto=False).json()["name"] == "shop"  # /pointe:voice joins it again
    http.post("/voice/disconnect", json={"name": "no such name"})  # a screen names a session it lists: nothing to keep
    assert "no such name" not in daemon.REGISTRY.left


def test_unknown_ids_never_push_out_a_session_the_user_took_off(client, tmp_path, monkeypatch):
    from pointe.sessions import Registry

    daemon, http = client
    monkeypatch.setattr(daemon.REGISTRY, "path", tmp_path / "sessions.json")
    assert _join(http, "aaaa1111").json()["name"] == "shop"
    assert http.post("/voice/disconnect", json={"id": "aaaa1111"}).status_code == 200
    for n in range(60):
        body = {"id": f"made-up-{n}", "pid": 10_000 + n, "inbox_socket": f"/tmp/none-{n}.sock"}
        assert http.post("/voice/disconnect", json=body).status_code == 404
    assert _join(http, "aaaa1111").json()["joined"] is False
    again = Registry()
    again.load(daemon.REGISTRY.path)
    assert again.was_taken_off("aaaa1111", 0, None), "nor over a restart"
    assert again.was_taken_off("made-up-59", 0, None) and not again.was_taken_off("made-up-0", 0, None), "kept apart, capped"


def test_a_leave_without_its_process_and_inbox_is_not_kept(client):
    """Only /pointe:leave sends both: an id alone, from anything else, says nothing about a join on its way."""
    daemon, http = client
    for body in ({"id": "aaaa1111"}, {"id": "aaaa1111", "pid": 4242}, {"id": "aaaa1111", "inbox_socket": SOCKET},
                 {"id": "aaaa1111", "pid": True, "inbox_socket": SOCKET}):
        assert http.post("/voice/disconnect", json=body).status_code == 404
    assert _join(http, "aaaa1111").json()["name"] == "shop"


def test_pointe_leave_names_the_process_it_runs_in(tmp_path):
    from test_scripts_token import FakeDaemon
    import json

    fake = FakeDaemon(tmp_path / "state", {"disconnected": "shop"})
    try:
        env = fake.env(CLAUDE_CODE_SESSION_ID="aaaa1111", CLAUDE_PID="4242", CLAUDE_CODE_MESSAGING_SOCKET=SOCKET)
        got = subprocess.run([str(ROOT / "bin" / "claude-voice-attach"), "off"], env=env, capture_output=True, text=True,
                             timeout=30)
        assert got.returncode == 0, got.stderr
        assert json.loads(fake.requests[-1]["body"]) == {"id": "aaaa1111", "pid": 4242, "inbox_socket": SOCKET}
    finally:
        fake.close()


def test_two_sessions_in_one_process_list_are_told_apart_by_their_inbox_socket(client):
    daemon, http = client
    _join(http, "aaaa1111", socket="/tmp/cc-socks/synthetic-1.sock")
    _join(http, "bbbb2222", socket="/tmp/cc-socks/synthetic-2.sock", cwd="/tmp/orchard")
    assert sorted(daemon.REGISTRY.sessions) == ["aaaa1111", "bbbb2222"]


def _exits() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def test_a_reopened_session_rejoins_as_itself_with_its_name_and_notes(client):
    daemon, http = client
    old_pid = _exits()  # the first Claude Code process, closed by the time the reaper looks
    _join(http, "aaaa1111", pid=old_pid)
    daemon.REGISTRY.rename("aaaa1111", "billing")
    daemon.REGISTRY.sessions["aaaa1111"].named_by = "user"
    notes = daemon.STATE_DIR / "briefs" / "aaaa1111.json"
    notes.parent.mkdir(exist_ok=True)
    notes.write_text('{"brief": {"goal": "invoice export"}, "size": 10}')
    asyncio.run(daemon._reap_dead())
    assert daemon.REGISTRY.sessions == {}  # it closed: off the voice
    # `claude --resume aaaa1111`: the same id, a new process, SessionStart source=resume
    assert _join(http, "aaaa1111", socket="/tmp/cc-socks/synthetic-new.sock").json()["name"] == "billing"
    assert list(daemon.REGISTRY.sessions) == ["aaaa1111"]
    session = daemon.REGISTRY.sessions["aaaa1111"]
    assert session.named_by == "user" and session.pid == os.getpid()
    assert daemon._brief_of(session) == {"goal": "invoice export"}


def test_a_name_the_user_gave_survives_a_daemon_restart_between_close_and_reopen(tmp_path):
    from pointe.sessions import Registry, Session

    path = tmp_path / "sessions.json"
    before = Registry(path=path)
    before.add(Session(id="aaaa1111", name="billing", cwd="/tmp/shop", pid=os.getpid(), transcript="/tmp/aaaa1111.jsonl",
                       named_by="user"))
    before.remove("aaaa1111")
    after = Registry()
    after.load(path)
    assert after.kept_names == {"aaaa1111": "billing"}


def test_a_session_the_user_took_off_is_not_put_back_by_a_clear_or_a_reopen(client):
    daemon, http = client
    _join(http, "aaaa1111")
    http.post("/voice/disconnect", json={"name": "shop"})
    assert _join(http, "aaaa1111").json()["joined"] is False  # a compaction or a reopen
    assert _join(http, "bbbb2222").json()["joined"] is False  # a /clear: a new id, the same process
    assert daemon.REGISTRY.sessions == {}
    assert _join(http, "bbbb2222", auto=False).json()["name"] == "shop"  # /pointe:voice: the user's own join
    http.post("/voice/disconnect", json={"name": "shop"})
    _join(http, "bbbb2222", auto=False)
    daemon.REGISTRY.sessions.clear()
    assert _join(http, "bbbb2222").json()["name"] == "shop"  # joined by hand since: automatic joins may bring it back


def test_turning_it_on_is_for_the_owners_screens_and_off_from_any(client, monkeypatch):
    daemon, http = client
    monkeypatch.setattr(daemon, "_shows_invite", lambda request: False)  # a page opened over the private network
    assert http.post("/voice/prefs", json={"sessions.auto_join": False}).status_code == 200
    assert http.post("/voice/prefs", json={"sessions.auto_join": True}).status_code == 403
    monkeypatch.setattr(daemon, "_shows_invite", lambda request: True)
    assert http.post("/voice/prefs", json={"sessions.auto_join": True}).json()["sessions.auto_join"] is True


@pytest.mark.parametrize("words, on", [
    ("join every new session", True), ("always join new Claude Code sessions", True),
    ("join all sessions automatically", True), ("turn on auto join", True), ("Pointe, turn on auto-join please", True),
    ("turn on join every Claude Code session", True), ("תצרף כל סשן חדש", True),
    ("stop joining new sessions automatically", False), ("don't join every new session", False),
    ("stop auto joining", False), ("turn off join every Claude Code session", False), ("אל תצרף סשנים חדשים", False),
    ("join every session", None), ("connect to all open Claude Code sessions", None), ("join the billing session", None),
    ("stop", None), ("don't join that session", None),
])
def test_the_spoken_setting(words, on):
    from pointe import auto_join

    assert auto_join.setting_intent(words) is on


def test_by_voice_off_from_any_voice_and_on_only_from_the_owners(client, monkeypatch):
    daemon, _ = client
    said = []

    async def say_fixed(line, *a, **k):
        said.append(line)

    monkeypatch.setattr(daemon, "_say_fixed", say_fixed)
    monkeypatch.setattr(daemon, "_start_owner_refusal", lambda *a, **k: "not the owner")
    asyncio.run(daemon._auto_join_by_voice(False, typed=False))
    assert daemon.PREFS.get("sessions.auto_join") is False
    asyncio.run(daemon._auto_join_by_voice(True, typed=False))
    assert daemon.PREFS.get("sessions.auto_join") is False
    from pointe import auto_join
    assert said == [auto_join.OFF, auto_join.NOT_CHANGED]
    monkeypatch.setattr(daemon, "_start_owner_refusal", lambda *a, **k: None)
    asyncio.run(daemon._auto_join_by_voice(True, typed=False))
    assert daemon.PREFS.get("sessions.auto_join") is True and said[-1] == auto_join.ON


def test_a_session_pointe_starts_is_left_to_its_own_hook():
    from pointe.harnesses import claude_code

    script = claude_code.start_script("/tmp/shop", "shop", "start-synthetic-1").read_text()
    assert "POINTE_START=start-synthetic-1" in script
    assert "export POINTE_START=launch" in (ROOT / "bin" / "claude-voice").read_text()
    assert '[ -z "${POINTE_START:-}" ] || exit 0' in (ROOT / "bin" / "voice-auto-join").read_text()


def test_a_node_keeps_one_session_through_a_clear():
    """node.py registers through the same Registry rules."""
    from pointe.sessions import Registry, Session

    registry = Registry()
    registry.add(Session(id="aaaa1111", name="shop", cwd="/tmp/shop", pid=4242, transcript="/tmp/aaaa1111.jsonl",
                         inbox_socket=SOCKET))
    assert registry.same_session("bbbb2222", "claude-code", 4242, SOCKET) is registry.sessions["aaaa1111"]
    assert registry.same_session("bbbb2222", "opencode", 4242, SOCKET) is None
    assert registry.same_session("bbbb2222", "claude-code", 4242, None) is None
    started = time.time()
    registry.sessions["aaaa1111"].transcript = "/tmp/bbbb2222.jsonl"
    assert registry.find("bbbb2222") is registry.sessions["aaaa1111"] and time.time() - started < 1
