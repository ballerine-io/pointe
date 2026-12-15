"""A permission request that waited when Pointe stopped (sessions.Registry.load). The connection Pointe held it on ended
with the old process, and its own prompt can have been answered meanwhile: it never comes back as a card that can be
answered. The session says there is one to check in its terminal, until Claude Code's own list, its record or the agent
itself says whether it still waits. A session on another machine is its node's to say.

    uv run --locked pytest -q tests/test_restart_requests.py
"""

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe import attention, handoffs, since  # noqa: E402
from pointe import sessions as sessions_module  # noqa: E402
from pointe.sessions import Registry, Session, pick_nudge  # noqa: E402
from test_found_defects_node_link import _restored_remote  # noqa: E402
from test_hold_without_call import LINE, add, client, h, page, until  # noqa: E402,F401  (h is a fixture)
from test_hub_nodes import FakeNode, _request, entry as node_entry, paired, real, run, settle  # noqa: E402,F401
from test_orchestrator import _nudges, _run_nudger, d, fake_conn  # noqa: E402,F401  (d is a fixture)
from test_terminal_prompt import entry, later, probe, roster  # noqa: E402,F401  (roster is a fixture)

ME = os.getpid()
TO_CHECK = "A request from before the restart, to check in its terminal."


def _waiting(h, tmp_path, *asks, channel: str | None = None) -> dict[str, tuple[str, str]]:
    """Each (session id, name, command) asks, Pointe is killed while they wait, and starts again on what it had written.
    Session id -> (the request's id, its digest)."""
    path = tmp_path / "sessions.json"
    h.REGISTRY.path = path
    for sid, name, _ in asks:
        transcript = tmp_path / f"{sid}.jsonl"
        transcript.write_text(LINE)
        add(h, sid, name, transcript=str(transcript), channel_url=channel)
    page(h)
    asked = {}

    async def go():
        async with client(h, cli=True) as c:
            if channel:
                for n, (sid, _, command) in enumerate(asks):
                    await c.post("/voice/permission", json={"channel_url": channel, "request_id": "abcd" + "efgh"[n],
                                                            "tool_name": "Bash", "description": "", "input_preview":
                                                            json.dumps({"command": command})})
            tasks = [] if channel else [asyncio.create_task(h.permission_hook(_Hook(
                sid, str(tmp_path / f"{sid}.jsonl"), command), f"Bearer {h.TOKEN}")) for sid, _, command in asks]
            assert await until(lambda: all(h.REGISTRY.sessions[sid].permission_id for sid, *_ in asks))
            for sid, *_ in asks:
                rid = h.REGISTRY.sessions[sid].permission_id
                asked[sid] = (rid, h.ATTENTION.find(attention.permission_key(sid, rid)).action_digest)
            h.REGISTRY.save()
            written = path.read_text()
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        path.write_text(written)  # killed: nothing cleared the requests from the file

    asyncio.run(go())
    _start(h, path)
    return asked


class _Hook:
    """The PermissionRequest hook's request, connected until its daemon is gone."""

    def __init__(self, sid: str, transcript: str, command: str):
        self.body = {"session_id": sid, "transcript_path": transcript, "hook_event_name": "PermissionRequest",
                     "tool_name": "Bash", "tool_input": {"command": command}}

    async def json(self):
        return self.body

    async def is_disconnected(self):
        return False


def _start(h, path: Path) -> None:
    h.REGISTRY.sessions.clear()
    h.REGISTRY.active_id = None
    h.REGISTRY.load(path)


def _get(h, route: str) -> dict:
    async def go():
        async with client(h, cli=True) as c:
            return (await c.get(route)).json()

    return asyncio.run(go())


def _answer(h, name: str, rid: str, digest: str, decision: str = "allow"):
    async def go():
        async with client(h, cli=True) as c:
            return await c.post("/voice/approve", json={"session": name, "request_id": rid, "decision": decision,
                                                        "action_digest": digest})

    return asyncio.run(go())


# ---------- never answerable again ----------

@pytest.mark.parametrize("channel", [None, "http://127.0.0.1:1/c"])
def test_a_request_from_before_the_restart_is_to_check_in_the_terminal_never_to_answer(h, tmp_path, monkeypatch, channel):
    posts = []

    async def post(session, where, body):
        posts.append(body)
        return True

    monkeypatch.setattr(h, "post_channel", post)
    asked = _waiting(h, tmp_path, ("s1", "bluebell", "touch stop.txt"), channel=channel)
    [row] = _get(h, "/voice/status")["sessions"]
    assert (row["waiting"], row["request"], row["request_id"], row["voice_can_approve"]) == (False, None, None, False)
    assert row["needs"] == TO_CHECK
    assert [r for r in _get(h, "/voice/inbox")["needs_you"] if r["can_approve"] or r["can_deny"]] == []
    rid, digest = asked["s1"]
    assert h.ATTENTION.find(attention.permission_key("s1", rid)).state == "handed_back"
    for decision in ("allow", "deny"):
        assert _answer(h, "bluebell", rid, digest, decision).status_code == 409
    assert posts == []


def test_two_sessions_that_waited_each_have_one_to_check(h, tmp_path):
    asked = _waiting(h, tmp_path, ("s1", "bluebell", "touch a.txt"), ("s2", "harbor", "touch b.txt"))
    rows = _get(h, "/voice/status")["sessions"]
    assert [(r["name"], r["request_id"], r["needs"]) for r in rows] == \
        [("bluebell", None, TO_CHECK), ("harbor", None, TO_CHECK)]
    for sid, name in (("s1", "harbor"), ("s2", "bluebell")):  # nor one session's request under the other's name
        assert _answer(h, name, *asked[sid]).status_code == 409


def test_the_same_command_asked_again_is_a_new_request_and_the_old_answer_is_not_its(h, tmp_path):
    old, old_digest = _waiting(h, tmp_path, ("s1", "bluebell", "touch stop.txt"))["s1"]
    s = h.REGISTRY.sessions["s1"]

    async def go():
        hook = asyncio.create_task(h.permission_hook(_Hook("s1", s.transcript, "touch stop.txt"), f"Bearer {h.TOKEN}"))
        assert await until(lambda: bool(s.permission_id))
        assert s.permission_id != old and s.blocked_on == "", "the card is the new request's alone"
        new = h.ATTENTION.find(attention.permission_key("s1", s.permission_id)).action_digest
        async with client(h, cli=True) as c:
            async def answer(rid, digest):
                return (await c.post("/voice/approve", json={"session": "bluebell", "request_id": rid, "decision": "allow",
                                                             "action_digest": digest})).status_code

            assert await answer(old, old_digest) == 409
            assert await answer(s.permission_id, old_digest) == 409
            assert not hook.done()
            assert await answer(s.permission_id, new) == 200
        return await hook

    got = asyncio.run(go())
    assert got["hookSpecificOutput"]["decision"]["behavior"] == "allow"


# ---------- and never lost while it may still wait ----------

def test_claude_code_says_it_still_waits_and_the_screens_say_so(h, tmp_path, roster):
    cc, _, says = roster
    _waiting(h, tmp_path, ("s1", "bluebell", "touch stop.txt"))
    s = h.REGISTRY.sessions["s1"]
    says["entries"] = [entry(ME, "waiting", "permission prompt")]
    probe(cc, s)
    assert s.blocked_on == "permission prompt"
    assert _get(h, "/voice/status")["sessions"][0]["needs"] == "A permission prompt in its terminal."


def test_claude_code_says_it_was_answered_and_nothing_is_left_of_it(h, tmp_path, roster):
    cc, _, says = roster
    _waiting(h, tmp_path, ("s1", "bluebell", "touch stop.txt"))
    s = h.REGISTRY.sessions["s1"]
    says["entries"] = [entry(ME, "idle")]
    probe(cc, s)
    assert s.blocked_on == "" and _get(h, "/voice/status")["sessions"][0]["needs"] is None


def test_with_no_word_from_claude_code_it_stays_to_check_until_the_session_moves(h, tmp_path, roster, monkeypatch):
    cc, _, says = roster
    _waiting(h, tmp_path, ("s1", "bluebell", "touch stop.txt"))
    s = h.REGISTRY.sessions["s1"]
    says["entries"] = None  # an older Claude Code, or none on the path
    os.utime(s.transcript, (time.time() - 60,) * 2)
    probe(cc, s)
    assert s.blocked_on == sessions_module.ASKED_BEFORE, "its record did not move since the restart: not known"
    monkeypatch.setattr(sessions_module, "TERMINAL_NEWS_AFTER_SECS", 0.0)
    [row] = _get(h, "/voice/inbox")["needs_you"]
    assert (row["can_approve"], row["can_deny"], row["title"]) == (False, False, "Check bluebell's terminal")
    assert row["words"] == "It asked for approval before Pointe restarted. If it still waits, answer it there."
    with open(s.transcript, "a") as f:
        f.write('{"type": "user", "message": {"role": "user", "content": "go on"}}\n')
    os.utime(s.transcript, (time.time() + 5,) * 2)
    later(cc, monkeypatch)
    probe(cc, s)
    assert s.blocked_on == ""


def test_a_second_restart_keeps_what_is_still_to_check(h, tmp_path):
    _waiting(h, tmp_path, ("s1", "bluebell", "touch stop.txt"))
    _start(h, tmp_path / "sessions.json")
    assert _get(h, "/voice/status")["sessions"][0]["needs"] == TO_CHECK


def test_it_is_never_said_as_a_session_that_is_stuck(h, tmp_path):
    """Continuity and tell say "waits at a prompt" as a fact: what is not known is not told so."""
    _waiting(h, tmp_path, ("s1", "bluebell", "touch stop.txt"))
    s = h.REGISTRY.sessions["s1"]
    assert since.snapshot(s).blocked_on == "" and handoffs.source_of(s).blocked_on == ""


def test_the_spoken_reminder_says_to_check_not_that_it_waits(h, tmp_path, monkeypatch):
    _waiting(h, tmp_path, ("s1", "bluebell", "touch stop.txt"))
    s = h.REGISTRY.sessions["s1"]
    now = time.time()
    s.blocked_since = now - 120
    assert pick_nudge([s], now, 0.0, 0.0) is s
    assert h._terminal_reminder(s, now) == (
        "[idle session] bluebell asked for approval before Pointe restarted, and Pointe cannot tell whether it still "
        "waits. In one short sentence, tell the user to check that session's terminal.")


def test_the_reminder_is_said_once_also_after_another_restart(h, tmp_path, monkeypatch):
    """With no word from Claude Code (no `claude` on the path, an old one, no answer in time) the mark can stay: the
    reminder is not said every five minutes for it."""
    monkeypatch.setattr(h, "NUDGE_CONNECT_GRACE_SECS", 0.0)
    _waiting(h, tmp_path, ("s1", "bluebell", "touch stop.txt"))
    h.REGISTRY.sessions["s1"].blocked_since = time.time() - 900

    def reminders() -> int:
        conn = h.state.conn = fake_conn()
        h.state.last_nudge_at = h.state.last_user_speech_at = 0.0
        s = h.REGISTRY.sessions["s1"]
        if s.nudged_at:
            s.nudged_at = time.time() - 2 * sessions_module.NUDGE_REPEAT_SECS  # the five minutes are over
        asyncio.run(_run_nudger(h, monkeypatch, 0.3))
        h.state.conn = None
        return len(_nudges(conn))

    assert [reminders(), reminders()] == [1, 0]
    _start(h, tmp_path / "sessions.json")
    s = h.REGISTRY.sessions["s1"]
    assert s.blocked_on == sessions_module.ASKED_BEFORE and reminders() == 0
    s.needs, s.idle_since = {"need": "a choice of database", "unblock": "use Postgres"}, time.time() - 900
    assert pick_nudge([s], time.time(), 0.0, 0.0) is s, "what else it waits for is still brought up"


def test_another_restart_keeps_since_when_so_the_alert_is_not_a_new_one(h, tmp_path, monkeypatch):
    monkeypatch.setattr(sessions_module, "TERMINAL_NEWS_AFTER_SECS", 0.0)
    _waiting(h, tmp_path, ("s1", "bluebell", "touch stop.txt"))
    s = h.REGISTRY.sessions["s1"]
    s.blocked_since = time.time() - 900

    def alert() -> str:
        items = []
        h._attention_of(h.REGISTRY.sessions["s1"], items, False)
        return items[0]["id"]

    first = alert()
    h.REGISTRY.save()
    _start(h, tmp_path / "sessions.json")
    assert alert() == first


def test_a_record_written_while_pointe_was_down_does_not_clear_it(h, tmp_path, roster, monkeypatch):
    """Claude Code writes entries that are no answer into the record of a session at a prompt, and what was written
    before the first read is not told apart: only what comes after it counts."""
    cc, _, says = roster
    _waiting(h, tmp_path, ("s1", "bluebell", "touch stop.txt"))
    says["entries"] = None
    s = h.REGISTRY.sessions["s1"]
    s.blocked_since = time.time() - 900  # from the restart before this one; the record is newer
    monkeypatch.setattr(cc, "_record_read", {})  # a new process has read nothing
    monkeypatch.setattr(cc, "_record_seen", {})
    probe(cc, s)
    assert s.blocked_on == sessions_module.ASKED_BEFORE


# ---------- the session itself ----------

def test_a_session_that_exited_meanwhile_leaves_nothing(tmp_path):
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    path = tmp_path / "sessions.json"
    r = Registry(path=path)
    r.add(Session(id="s1", name="bluebell", cwd="/tmp", pid=gone.pid, transcript="/tmp/none.jsonl", permission_id="p1"))
    r.save()
    again = Registry()
    again.load(path)
    assert again.sessions == {}


def test_a_session_resumed_in_a_new_process_has_nothing_to_check(h, tmp_path):
    _waiting(h, tmp_path, ("s1", "bluebell", "touch stop.txt"))
    s = h.REGISTRY.sessions["s1"]
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        body = {"id": "s1", "cwd": "/tmp", "transcript": s.transcript, "auto": True}
        asyncio.run(h._join({**body, "pid": s.pid}))  # a compaction: the same process, so still to check
        assert s.blocked_on == sessions_module.ASKED_BEFORE
        asyncio.run(h._join({**body, "pid": proc.pid}))
        assert s.blocked_on == "" and s.blocked_since is None, "that prompt went with the process that drew it"
    finally:
        proc.kill()
        proc.wait()


def test_a_session_with_no_request_comes_back_as_it_was(tmp_path):
    path = tmp_path / "sessions.json"
    r = Registry(path=path)
    r.add(Session(id="s1", name="bluebell", cwd="/tmp", pid=ME, transcript="/tmp/none.jsonl", blocked_on="dialog open"))
    r.save()
    again = Registry()
    again.load(path)
    assert again.sessions["s1"].blocked_on == "", "a prompt in its terminal is read again, never remembered"


# ---------- another machine's session: its node says what waits ----------

def test_another_machines_request_stays_until_its_node_says(h, tmp_path):
    path = tmp_path / "sessions.json"
    r = Registry(path=path)
    r.add(Session(id="n-s1", name="shop", cwd="/srv/shop", machine="devbox", permission_id="p1", permission_full="Bash\nls"))
    r.save()
    again = Registry()
    again.load(path)
    s = again.sessions["n-s1"]
    assert (s.permission_id, s.permission_full, s.blocked_on) == ("p1", "Bash\nls", "")


def test_on_a_node_the_next_request_or_a_new_process_settles_it(tmp_path):
    import test_node

    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])

    async def scenario(hub, n):
        body = test_node._body(tmp_path)
        await n.register(body)
        s = n.registry.sessions["sess-1"]
        s.blocked_on, s.blocked_since = sessions_module.ASKED_BEFORE, 1.0
        await n.register({**body, "pid": proc.pid})
        assert s.blocked_on == ""
        s.blocked_on, s.blocked_since = sessions_module.ASKED_BEFORE, 1.0
        await hub.send("call", up=True, approvals_terminal=False)
        await asyncio.sleep(0.2)
        hook = asyncio.create_task(n.permission_hook({"session_id": "sess-1", "tool_name": test_node.READABLE[0],
                                                      "tool_input": test_node.READABLE[1]}))
        await hub.next("permission.request")
        assert s.blocked_on == ""
        hook.cancel()
        await asyncio.gather(hook, return_exceptions=True)

    try:
        test_node.run(scenario, tmp_path)
    finally:
        proc.kill()
        proc.wait()


def test_a_node_that_holds_another_request_now_ends_the_card_from_before(real):
    """p1 was answered at its terminal while the hub was down, and p2 waits there now. With no call p2 is not put here:
    p1's card must not stand in for it."""
    d, hub, _ = real
    node = paired(hub)
    s = _restored_remote(d, hub, node)
    d.state.conn = None

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        pending = {k: v for k, v in _request().items() if k != "id"}
        await fake.send_sessions(node_entry(pending={**pending, "request_id": "p1"}))
        await settle()
        assert s.permission_id == "p1", "the node still holds it"
        await fake.send_sessions(node_entry(pending={**pending, "request_id": "p2"}))
        await settle()
        assert s.permission_id is None
        await fake.drop()

    run(go())
