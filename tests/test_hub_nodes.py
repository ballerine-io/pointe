"""The hub's side of the node link, against a fake node (docs/design/multi-machine.md): pairing, the /voice/node socket,
the mirror files, and RemoteHarness. The daemon's own use of a remote session (status, routing, read-outs) is
tested in the daemon's files."""

import asyncio
import json
import os
import stat
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.websockets import WebSocketDisconnect

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
from pointe import harnesses  # noqa: E402
from pointe import hub_nodes  # noqa: E402
from pointe import nodelink  # noqa: E402
from pointe.harnesses.remote import RemoteHarness  # noqa: E402
from pointe.nodelink import HUB_FRAMES, decode, encode  # noqa: E402
from pointe import sessions  # noqa: E402
from pointe.sessions import Registry, Session  # noqa: E402


class Clock:
    def __init__(self, now: float = 1_000_000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


class Host:
    """What daemon.py lends the hub on harnesses.HOST (register_remote and friends), recorded. The real
    daemon path is tested at the end of this file."""

    def __init__(self, registry: Registry):
        self.registry = registry
        self.calls: list[tuple] = []
        self.held = True
        self.call_up, self.approvals_terminal = True, False
        self.vendors = lambda: ["Anthropic", "Soniox"]
        self.call_state = lambda: {"up": self.call_up, "approvals_terminal": self.approvals_terminal}

    async def register_remote(self, node_id, machine, entry):
        self.calls.append(("register", node_id, machine, entry["id"]))
        sid = nodelink.hub_session_id(node_id, entry["id"])
        if sid not in self.registry.sessions:
            s = Session(id=sid, name=entry["name"], cwd=entry["cwd"], machine=machine, harness=entry["harness"],
                        harness_data={"remote_id": entry["id"], "node_id": node_id, "files": entry.get("files", [])})
            s.transcript = harnesses.of(s).transcript_path(s)
            self.registry.add(s)
        return self.registry.sessions[sid]

    async def remote_permission(self, session, request_id, tool, description, preview, readable, **kw):
        self.calls.append(("permission", session.id, request_id, tool, description, preview, readable) + ((kw,) if kw else ()))
        if "digest" in kw:  # as daemon.remote_permission keeps the digest of the request it put
            session.harness_data["digest"] = [request_id, kw["digest"]]
        return self.held

    def remote_resolved(self, session, request_id, how):
        self.calls.append(("resolved", session.id, request_id, how))

    def remote_confirmed(self, session, request_id, ok, why=None):
        self.calls.append(("confirmed", session.id, request_id, ok, why))


class Pipe:
    """The hub's end of a WebSocket, with a fake node at the other end, in the same event loop."""

    def __init__(self):
        self.to_hub: asyncio.Queue = asyncio.Queue()
        self.to_node: asyncio.Queue = asyncio.Queue()
        self.closed: tuple | None = None

    async def accept(self):
        pass

    async def send_text(self, text):
        if self.closed:
            raise RuntimeError("closed")
        await self.to_node.put(text)

    async def receive_text(self):
        item = await self.to_hub.get()
        if item is None:
            raise WebSocketDisconnect(1000)
        return item

    async def close(self, code=1000, reason=None):
        if not self.closed:
            self.closed = (code, reason)
            await self.to_node.put(None)
            await self.to_hub.put(None)  # as Starlette's receive raises once the hub closed


class FakeNode:
    def __init__(self, hub, entry, sessions=(), now=None):
        self.hub, self.entry, self.pipe = hub, entry, Pipe()
        self.sessions = list(sessions)
        self.now = now
        self.task = None
        self.pings = 0

    async def connect(self, key=None, protocol=nodelink.PROTOCOL, node_id=None):
        self.task = asyncio.create_task(self.hub.serve(self.pipe))
        challenge = await self.recv("challenge")
        auth = nodelink.answer(key or self.entry["key"], challenge["nonce"], challenge["hub"]["id"])
        await self.send("hello", protocol=protocol, auth=auth, now=self.now if self.now is not None else hub_nodes.time.time(),
                        node={"id": node_id or self.entry["id"], "name": self.entry["name"], "os": "linux",
                              "arch": "x86_64", "version": "1.0.1", "harnesses": ["claude-code"]})
        return await self.recv()

    async def send(self, t, **fields):
        await self.pipe.to_hub.put(encode(t, **fields))

    async def send_sessions(self, *entries):
        await self.send("sessions", sessions=list(entries))
        await settle()

    async def recv(self, t=None, timeout=2.0):
        """The next frame (of type t), pings answered and skipped; None once the hub closed."""
        while True:
            text = await asyncio.wait_for(self.pipe.to_node.get(), timeout)
            if text is None:
                return None
            frame = decode(text, HUB_FRAMES)
            if frame["t"] == "ping":
                self.pings += 1
                await self.send("pong", id=frame["id"])
                continue
            if t is None or frame["t"] == t:
                return frame

    async def drop(self):
        await self.pipe.to_hub.put(None)
        await asyncio.wait_for(self.task, 2)


async def settle():
    for _ in range(20):
        await asyncio.sleep(0)


def entry(sid="s1", name="shop", **over):
    return {"id": sid, "name": name, "name_given": False, "cwd": f"/home/u/{name}", "pid": 4242, "harness": "claude-code",
            "home": "", "title": None, "capabilities": {"approvals": True}, "files": ["a.py"], **over}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(nodelink, "PING_SECS", 3600.0)  # no pings unless a test asks for them
    monkeypatch.setattr(hub_nodes, "HISTORY_QUIET_SECS", 0.0)  # a backlog becomes the mirror at the next tick
    monkeypatch.setattr(sessions, "MACHINES", {})
    (tmp_path / "config.json").write_text(json.dumps({"machine": "studio"}))
    registry = Registry()
    host = Host(registry)
    clock, mono = Clock(), Clock(5000.0)
    hub = hub_nodes.Hub(tmp_path, registry, host, clock=clock, monotonic=mono)
    harnesses.set_remote(hub.wrap)
    yield hub, host, registry, clock, mono, tmp_path
    harnesses.set_remote(None)


def paired(hub, name="devbox"):
    status, body = hub.pair({"code": hub.invites.make(), "name": name, "os": "linux"}, "10.0.0.1")
    assert status == 200, body
    return hub.nodes.get(body["node_id"])


def run(coro):
    """The scenario, then its loop's tasks cancelled and given CLEANUP_SECS to end. asyncio.run waits for them without
    a limit, and a task cancelled inside asyncio.create_subprocess_exec (guests.HostSide._send_files lists a session's
    files with git) never ends: a link test that failed with the machine's tasks still running hung instead of showing
    its error. A scenario that waits forever ends at LINK_TEST_SECS."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(asyncio.wait_for(coro, LINK_TEST_SECS))
    finally:
        left = [t for t in asyncio.all_tasks(loop) if not t.done()]
        for task in left:
            task.cancel()
        if left:
            loop.run_until_complete(asyncio.wait(left, timeout=CLEANUP_SECS))
        loop.run_until_complete(loop.shutdown_asyncgens())
        loop.run_until_complete(loop.shutdown_default_executor(CLEANUP_SECS))
        asyncio.set_event_loop(None)
        loop.close()


LINK_TEST_SECS = 30  # the slowest link test takes about 2 s
CLEANUP_SECS = 2


# ---------- the nodes file ----------

def test_node_keys_are_kept_0600_and_survive_a_restart(world):
    hub, host, registry, clock, mono, state = world
    node = paired(hub)
    path = state / "nodes.json"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    again = hub_nodes.NodesRegistry(path)
    assert again.get(node["id"])["key"] == node["key"] and again.hub_id == hub.nodes.hub_id
    assert len(node["key"]) == 64 and set(node) >= {"id", "name", "os", "key", "paired_at"}


def test_node_ids_never_share_the_six_hex_their_session_ids_are_prefixed_with(world, monkeypatch):
    hub = world[0]
    ids, real = iter(["aaaaaa0001", "aaaaaa0002", "bbbbbb0003"]), hub_nodes.secrets.token_hex
    monkeypatch.setattr(hub_nodes.secrets, "token_hex", lambda n: next(ids) if n == 8 else real(n))
    first, second = hub.nodes.add("one", "linux"), hub.nodes.add("two", "linux")
    assert first["id"][:6] != second["id"][:6]


# ---------- the link: challenge, hello, one connection per key ----------

def test_a_good_hello_gets_welcome_with_the_call_state_vendors_and_resume(world):
    hub, host, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        welcome = await fake.connect()
        assert welcome == {"t": "welcome", "protocol": nodelink.PROTOCOL, "features": [], "call_up": True, "approvals_terminal": False,
                           "vendors": ["Anthropic", "Soniox"], "resume": {}}
        assert hub.live[node["id"]].online
        await fake.drop()

    run(go())


def test_the_challenge_names_this_hub(world):
    hub, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        fake.task = asyncio.create_task(hub.serve(fake.pipe))
        challenge = await fake.recv("challenge")
        assert challenge["hub"] == {"id": hub.nodes.hub_id, "name": "studio"} and len(challenge["nonce"]) == 64
        await fake.drop()

    run(go())


@pytest.mark.parametrize("how", ["wrong key", "unknown node", "not a hello"])
def test_a_failed_hmac_is_closed_4401_and_a_malformed_hello_4400(world, how):
    hub, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        if how == "not a hello":
            fake.task = asyncio.create_task(hub.serve(fake.pipe))
            await fake.recv("challenge")
            await fake.send("pong", id=1)
            assert await fake.recv() is None
        else:
            kw = {"key": "cd" * 32} if how == "wrong key" else {"node_id": "f" * 16}
            assert await fake.connect(**kw) is None
        expected = nodelink.CLOSE_BAD_HELLO if how == "not a hello" else nodelink.CLOSE_UNAUTHORIZED
        assert fake.pipe.closed[0] == expected
        assert not hub.live[node["id"]].online

    run(go())


def test_an_old_protocol_is_refused_4426_with_a_reason(world, monkeypatch):
    hub, *_ = world
    monkeypatch.setattr(nodelink, "MIN_PROTOCOL", 2)
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        assert await fake.connect(protocol=1) is None
        assert fake.pipe.closed[0] == nodelink.CLOSE_TOO_OLD and "update" in fake.pipe.closed[1]

    run(go())


def test_a_second_connection_with_the_same_key_is_closed_4409_and_the_first_stays(world):
    hub, *_ = world
    node = paired(hub)

    async def answer_pings(fake):
        while await fake.recv("never", timeout=10) is not None:
            pass

    async def go():
        first, clone = FakeNode(hub, node), FakeNode(hub, node)
        assert (await first.connect())["t"] == "welcome"
        reader = asyncio.create_task(answer_pings(first))  # alive: the hub's probe of it gets a pong
        assert await clone.connect() is None
        reader.cancel()
        assert clone.pipe.closed[0] == nodelink.CLOSE_ALREADY_CONNECTED
        assert hub.live[node["id"]].online and first.pipe.closed is None
        await first.send_sessions(entry())
        assert hub.registry.sessions  # the first still talks to the hub
        await first.drop()

    run(go())


def test_a_revoked_node_cannot_connect(world):
    hub, *_ = world
    node = paired(hub)

    async def go():
        assert await hub.revoke("devbox")
        fake = FakeNode(hub, node)
        assert await fake.connect() is None and fake.pipe.closed[0] == nodelink.CLOSE_UNAUTHORIZED

    run(go())


def test_skew_is_measured_from_hello_into_the_machine_table(world):
    hub, host, registry, clock, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node, now=clock.now + 90)  # the node's clock is 90 s ahead
        await fake.connect()
        assert sessions.MACHINES["devbox"].skew == pytest.approx(-90)  # sessions.recent_history shifts `since` by it
        await fake.drop()

    run(go())


def test_a_snapshot_goes_to_register_remote_with_the_node_and_machine(world):
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry(), entry("s2", "api"))
        assert [c for c in host.calls if c[0] == "register"] == [("register", node["id"], "devbox", "s1"),
                                                                 ("register", node["id"], "devbox", "s2")]
        s = registry.sessions[nodelink.hub_session_id(node["id"], "s1")]
        assert isinstance(harnesses.of(s), RemoteHarness) and s.alive()
        await fake.send("files", id="s1", names=["b.py", "c.py"])
        await settle()
        assert s.harness_data["files"] == ["b.py", "c.py"]
        await fake.drop()

    run(go())


def test_a_session_missing_from_a_new_snapshot_or_said_to_have_left_is_no_longer_alive(world):
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry("s1"), entry("s2", "api"))
        s1, s2 = (registry.sessions[nodelink.hub_session_id(node["id"], i)] for i in ("s1", "s2"))
        await fake.send_sessions(entry("s2", "api"))
        assert not s1.alive() and s2.alive()  # the daemon's _reap_dead takes it off at its next check
        await fake.send("session.left", id="s2", why="exited")
        await settle()
        assert not s2.alive()
        await fake.drop()

    run(go())


def test_a_session_with_an_id_that_could_walk_a_path_is_not_registered_or_mirrored(world):
    hub, host, registry, *_, state = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry("../../evil"))
        assert not registry.sessions and not [c for c in host.calls if c[0] == "register"]
        await fake.send("transcript", id="../../evil", gen=0, offset=0, next_offset=3, entries=["{}\n"])
        await settle()
        assert not list(state.parent.glob("evil*")) and not list(state.rglob("*evil*"))
        await fake.drop()

    run(go())


# ---------- mirrors ----------

def _line(text):
    return json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}) + "\n"


def test_transcript_frames_append_to_a_private_mirror_and_persist_the_nodes_offset(world):
    hub, host, registry, *_, state = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        masked = _line("key [masked]")  # the node masked it: shorter than its 300 bytes in the node's file
        await fake.send("transcript", id="s1", gen=0, offset=0, next_offset=300, entries=[masked])
        await settle()
        s = registry.sessions[nodelink.hub_session_id(node["id"], "s1")]
        mirror = Path(harnesses.of(s).transcript_path(s))
        assert mirror == state / "harness" / "remote" / node["id"] / "s1.0.jsonl"
        assert mirror.read_text() == masked and mirror.stat().st_size != 300
        assert (mirror.parent / "s1.0.offset").read_text().strip() == "300"
        assert stat.S_IMODE(mirror.stat().st_mode) == 0o600
        assert stat.S_IMODE(mirror.parent.stat().st_mode) == 0o700
        assert stat.S_IMODE((state / "harness" / "remote").stat().st_mode) == 0o700
        await fake.send("transcript", id="s1", gen=0, offset=300, next_offset=320, entries=[_line("more")])
        await settle()
        assert (mirror.parent / "s1.0.offset").read_text().strip() == "320" and mirror.read_text().count("\n") == 2
        await fake.drop()

    run(go())


def test_a_gap_is_refused_with_resume_from_the_stored_offset(world):
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        await fake.send("transcript", id="s1", gen=0, offset=0, next_offset=50, entries=[_line("one")])
        await fake.send("transcript", id="s1", gen=0, offset=80, next_offset=99, entries=[_line("gap")])
        assert (await fake.recv("resume"))["resume"] == {"s1": {"gen": 0, "offset": 50}}
        await settle()
        s = registry.sessions[nodelink.hub_session_id(node["id"], "s1")]
        assert "gap" not in Path(harnesses.of(s).transcript_path(s)).read_text()
        await fake.drop()

    run(go())


def test_after_a_hub_restart_welcome_resumes_from_the_offset_file_never_the_mirror_size(world):
    hub, host, registry, clock, mono, state = world
    node = paired(hub)

    async def first():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        await fake.send("transcript", id="s1", gen=0, offset=0, next_offset=4000, entries=[_line("masked [x]")])
        await settle()
        await fake.drop()

    run(first())
    reborn = hub_nodes.Hub(state, Registry(), Host(Registry()), clock=clock, monotonic=mono)

    async def second():
        fake = FakeNode(reborn, node)
        welcome = await fake.connect()
        assert welcome["resume"] == {"s1": {"gen": 0, "offset": 4000}}
        await fake.send("transcript", id="s1", gen=0, offset=4100, next_offset=4200, entries=[_line("gap")])
        assert (await fake.recv("resume"))["resume"] == {"s1": {"gen": 0, "offset": 4000}}
        await fake.drop()

    run(second())


def test_a_repoint_moves_the_transcript_path_to_the_new_gen_and_prunes_the_old(world):
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        await fake.send("transcript", id="s1", gen=0, offset=0, next_offset=10, entries=[_line("before /clear")])
        await settle()
        s = registry.sessions[nodelink.hub_session_id(node["id"], "s1")]
        old = Path(harnesses.of(s).transcript_path(s))
        await fake.send("transcript.repointed", id="s1", gen=1)
        await settle()
        new = Path(harnesses.of(s).transcript_path(s))
        assert new.name == "s1.1.jsonl" and new.exists() and not old.exists()
        assert not old.with_suffix(".offset").exists()
        await fake.send("transcript", id="s1", gen=1, offset=0, next_offset=7, entries=[_line("after")])
        await settle()
        assert "after" in new.read_text()
        assert (await asyncio.wait_for(_resume_of(hub, node), 1)) == {"s1": {"gen": 1, "offset": 7}}
        await fake.drop()

    async def _resume_of(hub, node):
        return hub.mirrors.resume(node["id"])

    run(go())


def test_a_frame_for_a_newer_gen_is_a_repoint(world):
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        await fake.send("transcript", id="s1", gen=2, offset=0, next_offset=5, entries=[_line("new file")])
        await settle()
        s = registry.sessions[nodelink.hub_session_id(node["id"], "s1")]
        assert Path(harnesses.of(s).transcript_path(s)).name == "s1.2.jsonl"
        await fake.send("transcript", id="s1", gen=1, offset=5, next_offset=9, entries=[_line("stale gen")])
        assert (await fake.recv("resume"))["resume"] == {"s1": {"gen": 2, "offset": 5}}
        await fake.drop()

    run(go())


def test_the_follower_reads_the_mirror_and_reopens_after_a_repoint(world, monkeypatch):
    from pointe import sessions

    hub, host, registry, *_ = world
    monkeypatch.setattr(sessions, "REPOINT_EVERY_SECS", 0.05)
    node = paired(hub)
    fed = []

    async def feed(session, text, respond):
        fed.append(text)

    async def wait_for(what):
        for _ in range(100):
            if any(what in t for t in fed):
                return
            await asyncio.sleep(0.05)
        raise AssertionError(f"{what!r} never fed: {fed}")

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        await fake.send("transcript", id="s1", gen=0, offset=0, next_offset=1, entries=[_line("history")])
        await settle()
        s = registry.sessions[nodelink.hub_session_id(node["id"], "s1")]
        [watcher] = harnesses.of(s).watch(s, feed)
        task = asyncio.create_task(watcher)
        await asyncio.sleep(0.2)
        await fake.send("transcript", id="s1", gen=0, offset=1, next_offset=2, entries=[_line("working on it")])
        await wait_for("working on it")
        await fake.send("transcript.repointed", id="s1", gen=1)
        await asyncio.sleep(0.4)  # the follower sees the move and opens the new mirror
        await fake.send("transcript", id="s1", gen=1, offset=0, next_offset=3, entries=[_line("after the clear")])
        await wait_for("after the clear")
        assert not any("history" in t for t in fed)
        task.cancel()
        await fake.drop()

    run(go())


def test_mirrors_of_a_departed_session_are_pruned_seven_days_after_it_left(world):
    hub, host, registry, clock, mono, state = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry("s1"), entry("s2", "api"))
        for sid in ("s1", "s2"):
            await fake.send("transcript", id=sid, gen=0, offset=0, next_offset=3, entries=[_line(sid)])
        await fake.send_sessions(entry("s2", "api"))  # s1 left
        await fake.drop()

    run(go())
    registry.remove(nodelink.hub_session_id(node["id"], "s1"))  # what the daemon's _reap_dead does
    folder = state / "harness" / "remote" / node["id"]
    hub.prune()
    assert (folder / "s1.0.jsonl").exists()  # just left
    clock.now += 6 * 86400
    hub.prune()
    assert (folder / "s1.0.jsonl").exists()
    clock.now += 2 * 86400
    hub.prune()
    assert not (folder / "s1.0.jsonl").exists() and not (folder / "s1.0.offset").exists()
    assert (folder / "s2.0.jsonl").exists()  # still on the voice, however quiet


# ---------- RemoteHarness ----------

def test_alive_comes_from_node_state_with_ten_minutes_of_grace_offline(world):
    hub, host, registry, clock, mono, state = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry("s1"), entry("s2", "api"))
        s1 = registry.sessions[nodelink.hub_session_id(node["id"], "s1")]
        assert s1.alive()
        await fake.drop()
        assert not sessions.MACHINES["devbox"].online and sessions.MACHINES["devbox"].since == clock.now
        assert not hub.live[node["id"]].online and s1.alive()  # offline, kept
        mono.now += nodelink.OFFLINE_GRACE_SECS - 1
        assert s1.alive()
        mono.now += 2
        assert not s1.alive()  # _reap_dead moves it to departed

    run(go())


def test_alive_is_never_a_pid_check(world, monkeypatch):
    hub, host, registry, *_ = world
    node = paired(hub)
    monkeypatch.setattr(os, "kill", lambda *a: (_ for _ in ()).throw(AssertionError("a pid check")))

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry(pid=999999))  # no such pid on this machine
        assert registry.sessions[nodelink.hub_session_id(node["id"], "s1")].alive()
        await fake.drop()

    run(go())


def test_after_a_hub_restart_a_remote_session_is_offline_since_load_until_its_node_reconnects(world):
    hub, host, registry, clock, mono, state = world
    node = paired(hub)
    reborn = hub_nodes.Hub(state, Registry(), Host(Registry()), clock=clock, monotonic=mono)
    harnesses.set_remote(reborn.wrap)
    s = Session(id=nodelink.hub_session_id(node["id"], "s1"), name="shop", cwd="/x", machine="devbox",
                harness_data={"remote_id": "s1", "node_id": node["id"]})
    assert s.alive() and not reborn.live[node["id"]].online and sessions.MACHINES["devbox"].since == clock.now
    mono.now += nodelink.OFFLINE_GRACE_SECS + 1
    assert not s.alive()
    unknown = Session(id="x-s1", name="x", cwd="/", machine="gone", harness_data={"remote_id": "s1", "node_id": "zz"})
    assert not unknown.alive()  # a node that is no longer paired


def test_alive_right_after_reconnect_waits_for_the_first_snapshot(world):
    hub, host, registry, clock, mono, state = world
    node = paired(hub)
    reborn = hub_nodes.Hub(state, Registry(), Host(Registry()), clock=clock, monotonic=mono)
    harnesses.set_remote(reborn.wrap)
    s = Session(id=nodelink.hub_session_id(node["id"], "s1"), name="shop", cwd="/x", machine="devbox",
                harness_data={"remote_id": "s1", "node_id": node["id"]})

    async def go():
        fake = FakeNode(reborn, node)
        await fake.connect()
        assert s.alive()  # online, no snapshot yet: not reaped in that window
        await fake.send_sessions(entry("s2", "api"))
        assert not s.alive()
        await fake.drop()

    run(go())


def test_a_remote_session_takes_its_labels_from_the_inner_adapter_and_has_no_forked_side_questions(world):
    hub, host, registry, *_ = world
    s = Session(id="n-s1", name="shop", cwd="/x", machine="devbox", harness="opencode",
                harness_data={"remote_id": "s1", "node_id": "n"})
    adapter = harnesses.of(s)
    inner = harnesses.get("opencode")
    assert isinstance(adapter, RemoteHarness)
    assert (adapter.label, adapter.agent, adapter.name, adapter.permission_deadline) == \
        (inner.label, inner.agent, inner.name, inner.permission_deadline)
    assert adapter.capabilities() == {**inner.capabilities(), "side_questions": False, "interrupt": None}  # no stop over the link
    assert adapter.noise("hello") == inner.noise("hello")
    assert run(adapter.side_question(s, "what is it doing")) is None


def test_a_send_goes_over_the_link_and_its_result_is_honoured(world):
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        s = registry.sessions[nodelink.hub_session_id(node["id"], "s1")]
        for ok in (True, False):
            sending = asyncio.create_task(harnesses.of(s).send(s, "pull the branch"))
            frame = await fake.recv("send")
            assert frame["id"] == "s1" and frame["text"] == "pull the branch"  # the node adds the voice tag
            await fake.send("send.result", req=frame["req"], ok=ok)
            assert await sending is ok
        await fake.drop()

    run(go())


def test_a_send_the_nodes_claude_code_held_or_refused_is_marked_on_the_hub(world):
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        s = registry.sessions[nodelink.hub_session_id(node["id"], "s1")]
        for why in ("held", "refused"):
            sending = asyncio.create_task(harnesses.of(s).send(s, "pull the branch"))
            frame = await fake.recv("send")
            await fake.send("send.result", req=frame["req"], ok=False, held=why)
            assert await sending is False
        assert s.held_at is not None and s.refused_at is not None
        await fake.drop()

    run(go())


@pytest.mark.slow
def test_a_send_with_no_result_in_time_or_to_an_offline_node_is_false(world, monkeypatch):
    hub, host, registry, *_ = world
    monkeypatch.setattr(nodelink, "SEND_TIMEOUT_SECS", 0.05)
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        s = registry.sessions[nodelink.hub_session_id(node["id"], "s1")]
        assert await harnesses.of(s).send(s, "pull") is False
        await fake.drop()
        assert await harnesses.of(s).send(s, "pull") is False

    run(go())


def test_leave_sends_leave(world):
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        s = registry.sessions[nodelink.hub_session_id(node["id"], "s1")]
        await harnesses.of(s).leave(s)
        assert (await fake.recv("leave"))["id"] == "s1"
        await fake.drop()

    run(go())


# ---------- permissions ----------

def _request(**over):
    return {"id": "s1", "request_id": "p1", "tool": "Bash", "description": "List files", "preview": '{"command": "ls"}',
            "readable": "run: ls", "deadline_ms": 280000, **over}


def test_a_request_goes_to_remote_permission_with_the_nodes_readable_and_holding_follows_once_held(world):
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        await fake.send("permission.request", **_request(readable="run: echo okay"))
        assert (await fake.recv("permission.holding", timeout=0.5))["request_id"] == "p1"
        [call] = [c for c in host.calls if c[0] == "permission"]
        # the node's own read-out, unchanged: the daemon's guards.remote_readable makes the cheap checks
        assert call == ("permission", nodelink.hub_session_id(node["id"], "s1"), "p1", "Bash", "List files",
                        '{"command": "ls"}', "run: echo okay")
        await fake.drop()

    run(go())



def test_a_request_the_node_masked_reaches_the_daemon_marked_masked(world):
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        await fake.send("permission.request", **_request(readable=None, masked=True))
        await fake.recv("permission.holding", timeout=0.5)
        await fake.drop()

    run(go())
    [call] = [c for c in host.calls if c[0] == "permission"]
    assert call[-1] == {"masked": True}


def test_an_answer_names_back_the_digest_a_machine_with_people_offered_the_request_with(world):
    """guests.HostSide.offer names each request as offered: the answer names it back, only for that request id, and
    only for a machine this voice dialed (a node of the user's own sends none)."""
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        s = registry.sessions[nodelink.hub_session_id(node["id"], "s1")]
        hub.live[node["id"]].machine.dialed = True
        await fake.send("permission.request", **_request(digest="d1"))
        await fake.recv("permission.holding", timeout=0.5)
        for rid, named in (("p1", "d1"), ("p2", None)):
            answering = asyncio.create_task(hub.answer(s, rid, "allow", "tap"))
            frame = await fake.recv("permission.answer")
            assert frame.get("digest") == named
            await fake.send("permission.answered", request_id=rid, ok=True)
            assert await answering == (True, None)
        hub.live[node["id"]].machine.dialed = False
        await fake.send("permission.request", **_request(request_id="p3", digest="d3"))
        await fake.recv("permission.holding", timeout=0.5)
        answering = asyncio.create_task(hub.answer(s, "p3", "allow", "tap"))
        assert "digest" not in await fake.recv("permission.answer")
        await fake.send("permission.answered", request_id="p3", ok=True)
        await answering
        await fake.drop()

    run(go())


def test_a_nodes_read_out_over_a_thousand_characters_is_dropped_never_cut(world):
    """hub_nodes.MAX_READABLE_CHARS: a voice's yes must match the read-out exactly, so a cut one would approve words
    nobody heard. Over the limit it is None (tap only); at the limit it passes whole."""
    hub, host, registry, *_ = world
    node = paired(hub)
    at_limit = "run: " + "a" * (hub_nodes.MAX_READABLE_CHARS - 5)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        await fake.send("permission.request", **_request(readable=at_limit + "a"))
        await fake.send("permission.request", **_request(request_id="p2", readable=at_limit))
        await fake.recv("permission.holding", timeout=0.5)
        await fake.recv("permission.holding", timeout=0.5)
        await fake.drop()

    run(go())
    over, whole = [c for c in host.calls if c[0] == "permission"]
    assert over[-1] is None and whole[-1] == at_limit

def test_no_holding_when_the_daemon_does_not_hold_it(world):
    hub, host, registry, *_ = world
    host.held = False  # no call up, or approvals in the terminal: the node hands it back after 10 s
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        await fake.send("permission.request", **_request())
        with pytest.raises(asyncio.TimeoutError):
            await fake.recv("permission.holding", timeout=0.2)
        await fake.drop()

    run(go())


def test_a_pending_prompt_in_a_snapshot_is_put_to_the_user_again_once(world):
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        pending = {k: v for k, v in _request().items() if k != "id"}
        await fake.send_sessions(entry(pending=pending))
        assert (await fake.recv("permission.holding"))["request_id"] == "p1"
        await settle()
        assert [c[2] for c in host.calls if c[0] == "permission"] == ["p1"]  # the daemon puts it once (its own rule)
        await fake.drop()

    run(go())


def test_a_resolved_prompt_clears_the_card(world):
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        await fake.send("permission.resolved", id="s1", request_id="p1", how="terminal")
        await settle()
        assert ("resolved", nodelink.hub_session_id(node["id"], "s1"), "p1", "terminal") in host.calls
        await fake.drop()

    run(go())


def test_a_verdict_goes_out_as_permission_answer_and_the_nodes_refusal_comes_back(world):
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        s = registry.sessions[nodelink.hub_session_id(node["id"], "s1")]
        answering = asyncio.create_task(hub.answer(s, "p1", "allow", "voice", spoken="run: ls"))
        frame = await fake.recv("permission.answer")
        assert frame == {"t": "permission.answer", "id": "s1", "request_id": "p1", "verdict": "allow", "how": "voice",
                         "spoken": "run: ls"}
        await fake.send("permission.answered", request_id="p1", ok=False, why="stale")
        assert await answering == (False, "stale")
        tapped = asyncio.create_task(hub.answer(s, "p2", "deny", "tap"))
        frame = await fake.recv("permission.answer")
        assert "spoken" not in frame
        await fake.send("permission.answered", request_id="p2", ok=True)
        assert await tapped == (True, None)
        await fake.drop()
        assert await hub.answer(s, "p3", "allow", "tap") == (False, "offline")

    run(go())


def test_an_answer_sent_with_no_reply_in_time_is_unconfirmed_until_the_node_says(world, monkeypatch):
    """The node may have taken it: never "not taken". Its late reply settles it, and meanwhile no second answer for
    that request goes out, so a reply is never taken for the other answer's."""
    hub, host, registry, *_ = world
    monkeypatch.setattr(nodelink, "SEND_TIMEOUT_SECS", 0.05)
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        s = registry.sessions[nodelink.hub_session_id(node["id"], "s1")]
        assert await hub.answer(s, "p1", "allow", "tap") == (False, "unconfirmed")
        assert (await fake.recv("permission.answer"))["request_id"] == "p1"
        assert await hub.answer(s, "p1", "deny", "tap") == (False, "unsettled")
        assert hub.unconfirmed == {(node["id"], "p1"): s.id}
        with pytest.raises(asyncio.TimeoutError):
            await fake.recv("permission.answer", timeout=0.2)  # nothing sent
        other = FakeNode(hub, paired(hub, "laptop"))  # another machine's word on that request id settles nothing
        await other.connect()
        await other.send("permission.answered", request_id="p1", ok=True)
        await settle()
        assert not [c for c in host.calls if c[0] == "confirmed"]
        await other.drop()
        await fake.send("permission.answered", request_id="p1", ok=True)
        await settle()
        assert ("confirmed", s.id, "p1", True, None) in host.calls
        answering = asyncio.create_task(hub.answer(s, "p1", "deny", "tap"))  # settled: an answer goes out again
        frame = await fake.recv("permission.answer")
        assert frame["verdict"] == "deny"
        await fake.send("permission.answered", request_id="p1", ok=False, why="stale")
        assert await answering == (False, "stale")
        await fake.send("permission.answered", request_id="p1", ok=True)  # nothing waits on it: not a confirmation
        await settle()
        assert [c for c in host.calls if c[0] == "confirmed"] == [("confirmed", s.id, "p1", True, None)]
        await fake.drop()

    run(go())


def test_an_unconfirmed_answer_holds_back_only_its_own_machines_request_and_ends_with_its_link(world, monkeypatch):
    hub, host, registry, *_ = world
    monkeypatch.setattr(nodelink, "SEND_TIMEOUT_SECS", 0.05)
    devbox, laptop = paired(hub), paired(hub, "laptop")

    async def go():
        slow, other = FakeNode(hub, devbox), FakeNode(hub, laptop)
        await slow.connect()
        await slow.send_sessions(entry())
        await other.connect()
        await other.send_sessions(entry())
        here = registry.sessions[nodelink.hub_session_id(devbox["id"], "s1")]
        there = registry.sessions[nodelink.hub_session_id(laptop["id"], "s1")]
        assert await hub.answer(here, "p1", "allow", "tap") == (False, "unconfirmed")
        answering = asyncio.create_task(hub.answer(there, "p1", "allow", "tap"))  # the same id on another machine
        await other.recv("permission.answer")
        await other.send("permission.answered", request_id="p1", ok=True)
        assert await answering == (True, None)
        await slow.drop()  # nothing more comes on that link
        back = FakeNode(hub, devbox)
        await back.connect()
        await back.send_sessions(entry())
        answering = asyncio.create_task(hub.answer(here, "p1", "deny", "tap"))
        assert (await back.recv("permission.answer"))["verdict"] == "deny"
        await back.send("permission.answered", request_id="p1", ok=True)
        assert await answering == (True, None)
        await back.drop()
        await other.drop()

    run(go())


def test_an_unconfirmed_answer_whose_prompt_went_back_to_its_terminal_was_not_taken(world, monkeypatch):
    hub, host, registry, *_ = world
    monkeypatch.setattr(nodelink, "SEND_TIMEOUT_SECS", 0.05)
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        s = registry.sessions[nodelink.hub_session_id(node["id"], "s1")]
        assert await hub.answer(s, "p1", "allow", "voice", spoken="run: ls") == (False, "unconfirmed")
        await fake.send("permission.resolved", id="s1", request_id="p1", how="terminal")
        await settle()
        assert ("confirmed", s.id, "p1", False, "terminal") in host.calls and ("resolved", s.id, "p1", "terminal") in host.calls
        await fake.drop()

    run(go())


def test_an_answer_the_link_dropped_under_is_unconfirmed_and_one_never_sent_is_offline(world, monkeypatch):
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        s = registry.sessions[nodelink.hub_session_id(node["id"], "s1")]
        answering = asyncio.create_task(hub.answer(s, "p1", "allow", "tap"))
        await fake.recv("permission.answer")
        await fake.drop()
        assert await answering == (False, "unconfirmed")
        assert await hub.answer(s, "p2", "allow", "tap") == (False, "offline")
        again = FakeNode(hub, node)  # back on a new link, still holding the prompt: an answer to it goes out again
        await again.connect()
        await again.send_sessions(entry())
        answering = asyncio.create_task(hub.answer(s, "p1", "deny", "tap"))
        assert (await again.recv("permission.answer"))["verdict"] == "deny"
        await again.send("permission.answered", request_id="p1", ok=True)
        assert await answering == (True, None)
        await again.drop()

    run(go())


def test_the_call_state_reaches_every_node(world):
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        hub.on_call({"up": True, "approvals_terminal": True})  # HOST.on_call: plain, from the event loop
        assert await fake.recv("call") == {"t": "call", "up": True, "approvals_terminal": True}
        await fake.drop()

    run(go())


# ---------- heartbeat, revoke, bye ----------

def test_a_silent_node_is_closed_4408_and_its_sessions_go_offline_not_away(world, monkeypatch):
    hub, host, registry, clock, mono, state = world
    monkeypatch.setattr(nodelink, "PING_SECS", 0.01)
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        mono.now += nodelink.DEAD_AFTER_SECS + 1  # no pong in time
        await asyncio.wait_for(fake.task, 2)
        assert fake.pipe.closed[0] == nodelink.CLOSE_DEAD
        assert not hub.live[node["id"]].online and sessions.MACHINES["devbox"].since == clock.now
        assert list(registry.sessions) == [nodelink.hub_session_id(node["id"], "s1")]
        assert registry.sessions[nodelink.hub_session_id(node["id"], "s1")].alive()

    run(go())


def test_pings_carry_the_round_trip(world, monkeypatch):
    hub, *_ = world
    monkeypatch.setattr(nodelink, "PING_SECS", 0.01)
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        rtts = []
        while 0 not in rtts and len(rtts) < 20:
            ping = decode(await asyncio.wait_for(fake.pipe.to_node.get(), 1), HUB_FRAMES)
            rtts.append(ping["rtt_ms"])
            await fake.send("pong", id=ping["id"])
        assert rtts[0] is None and 0 in rtts and sessions.MACHINES["devbox"].rtt_ms == 0  # the clock stood still
        await fake.drop()

    run(go())


def test_revoke_sends_unpaired_closes_the_link_and_takes_its_sessions_off(world):
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        assert await hub.revoke("devbox")
        assert (await fake.recv("unpaired"))["t"] == "unpaired"
        assert await fake.recv() is None
        assert not registry.sessions[nodelink.hub_session_id(node["id"], "s1")].alive()
        assert hub.nodes.get(node["id"]) is None and node["id"] not in hub.live and "devbox" not in sessions.MACHINES
        assert not await hub.revoke("devbox")

    run(go())


def test_bye_forgets_the_node(world):
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        await fake.send("bye")
        await asyncio.wait_for(fake.task, 2)
        assert hub.nodes.get(node["id"]) is None and not registry.sessions[nodelink.hub_session_id(node["id"], "s1")].alive()

    run(go())


def test_machines_lists_each_node_for_status(world):
    hub, host, registry, clock, *_ = world
    node = paired(hub)
    assert hub.machines() == [{"id": node["id"], "name": "devbox", "here": False, "os": "linux", "online": False,
                               "since": clock.now, "sessions": 0, "rtt_ms": None,
                               "key_fp": nodelink.fingerprint(node["key"])}]

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry(), entry("s2", "api"))
        [m] = hub.machines()
        assert m["online"] and m["since"] is None and m["sessions"] == 2
        await fake.drop()

    run(go())


# ---------- pairing ----------

def test_pairing_with_the_code_returns_a_key_and_records_who_paired(world):
    hub, host, registry, clock, mono, state = world
    code = hub.invites.make()
    status, body = hub.pair({"code": code, "name": "devbox", "os": "linux", "arch": "x86_64", "version": "1.0.1"},
                            "100.101.5.7")
    assert status == 200
    assert set(body) == {"node_id", "node_key", "name", "hub", "vendors"} and len(body["node_key"]) == 64
    assert body["hub"] == {"id": hub.nodes.hub_id, "name": "studio"} and body["vendors"] == ["Anthropic", "Soniox"]
    assert hub.nodes.get(body["node_id"])["key"] == body["node_key"]
    assert hub.invites.paired == {"name": "devbox", "address": "100.101.5.7", "network": "Tailscale",
                                  "key_fp": nodelink.fingerprint(body["node_key"])}
    assert not hub.invites.outstanding


def test_the_invite_name_wins_over_the_nodes(world):
    hub = world[0]
    code = hub.invites.make(name="buildbox")
    status, body = hub.pair({"code": code, "name": "ubuntu-22", "os": "linux"}, "192.168.1.9")
    assert status == 200 and hub.nodes.get(body["node_id"])["name"] == "buildbox"
    assert body["name"] == "buildbox"  # the node learns the name it is known by
    assert hub.invites.paired["network"] == "LAN"


def test_an_invite_code_is_8_letters_of_32_and_kept_only_hashed_on_the_hub(world):
    hub, *_, state = world
    code = hub.invites.make()
    letters = code.replace("-", "")
    assert len(letters) == 8 and set(letters) <= set(hub_nodes.CODE_ALPHABET) and len(hub_nodes.CODE_ALPHABET) == 32
    assert not any(code in p.read_text(errors="ignore") or letters in p.read_text(errors="ignore")
                   for p in state.rglob("*") if p.is_file())
    assert hub.pair({"code": letters.lower(), "name": "devbox", "os": "linux"}, "10.0.0.2")[0] == 200  # typed loosely


def test_the_invite_expires_after_ten_minutes_of_the_hubs_monotonic_clock(world):
    hub, host, registry, clock, mono, state = world
    code = hub.invites.make()
    clock.now -= 3600  # the wall clock is not what counts
    mono.now += hub_nodes.INVITE_SECS + 1
    assert hub.pair({"code": code, "name": "devbox", "os": "linux"}, "10.0.0.2") == (403, hub_nodes.NO_SUCH_INVITE)


def test_cancel_closes_the_route(world):
    hub = world[0]
    code = hub.invites.make()
    hub.invites.cancel()
    assert hub.pair({"code": code, "name": "devbox", "os": "linux"}, "10.0.0.2") == (403, hub_nodes.NO_SUCH_INVITE)


@pytest.mark.parametrize("name,why", [
    ("dev", "cannot be picked by voice"),
    ("studio", "this Mac"),
    ("shop", "shop/main"),
    ("taken", "already paired"),
    ("bad*name!", "letters"),
])
def test_a_node_name_the_voice_could_not_tell_apart_is_refused(world, name, why):
    hub, host, registry, *_ = world
    hub.nodes.add("taken", "linux")
    registry.add(Session(id="local1", name="shop/main", cwd="/x"))
    code = hub.invites.make()
    status, message = hub.pair({"code": code, "name": name, "os": "linux"}, "10.0.0.2")
    assert status == 409 and why in message
    assert hub.invites.outstanding  # a refused name does not use the code up


def test_a_revoked_machine_can_pair_again_under_its_name_while_its_old_sessions_are_still_listed(world):
    """From the two-machine run: revoke devbox, invite devbox again (a rotated certificate). Its own leftover session,
    named "shop/main devbox" by the machine suffix, is not a session the new name could be confused with."""
    hub, host, registry, *_ = world
    node = paired(hub)
    run(hub.revoke("devbox"))
    registry.add(Session(id=nodelink.hub_session_id(node["id"], "s1"), name="shop/main devbox", cwd="/x", machine="devbox",
                         harness_data={"node_id": node["id"], "remote_id": "s1"}))  # not reaped yet
    status, body = hub.pair({"code": hub.invites.make(name="devbox"), "name": "devbox", "os": "linux"}, "10.0.0.1")
    assert status == 200, body


def test_a_name_shared_with_a_session_on_another_machine_is_still_refused(world):
    hub, host, registry, *_ = world
    registry.add(Session(id="local9", name="orion notes", cwd="/y"))
    assert "shares a word" in (hub.name_problem("orion") or "")


def test_rate_limit_is_a_burst_of_five_per_address_then_a_slow_refill(world):
    hub, host, registry, clock, mono, state = world
    hub.invites.make()
    bad = {"code": "AAAA-AAAA", "name": "devbox", "os": "linux"}
    assert [hub.pair(bad, "10.0.0.2")[0] for _ in range(6)] == [403] * 5 + [429]
    assert [hub.pair(bad, f"10.0.1.{i}")[0] for i in range(6)] == [403] * 6  # each address has its own bucket
    assert hub.invites.wrong == 11  # a 429 was never compared, so it does not count
    mono.now += hub_nodes.INVITE_SECS / (hub_nodes.PAIR_WRONG_PER_INVITE - hub_nodes.PAIR_BURST - 1) + 0.1
    assert [hub.pair(bad, "10.0.0.2")[0] for _ in range(2)] == [403, 429]  # one token back


def test_a_used_code_cannot_pair_twice(world):
    hub = world[0]
    code = hub.invites.make()
    assert hub.pair({"code": code, "name": "devbox", "os": "linux"}, "10.0.0.2")[0] == 200
    assert hub.pair({"code": code, "name": "other", "os": "linux"}, "10.0.0.3") == (403, hub_nodes.NO_SUCH_INVITE)


def test_a_newly_joined_sessions_backlog_goes_into_the_record_but_is_never_fed_as_news(world, monkeypatch):
    """The node ships a session the hub has no offset for from byte 0: what came before the join."""
    hub, host, registry, *_ = world
    monkeypatch.setattr(hub_nodes, "HISTORY_QUIET_SECS", 0.3)
    node = paired(hub)
    fed = []

    async def feed(session, text, respond):
        fed.append(text)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        s = registry.sessions[nodelink.hub_session_id(node["id"], "s1")]
        [watcher] = harnesses.of(s).watch(s, feed)
        task = asyncio.create_task(watcher)  # the worker starts at register, before any transcript arrives
        await fake.send("transcript.repointed", id="s1", gen=0)
        for i in range(3):
            await fake.send("transcript", id="s1", gen=0, offset=i, next_offset=i + 1, entries=[_line(f"old {i}")])
            await asyncio.sleep(0.05)
        mirror = Path(harnesses.of(s).transcript_path(s))
        assert not mirror.exists()  # still arriving: the follower waits for the file
        await asyncio.sleep(1.6)  # quiet: it becomes the mirror, and the follower opens it at its end
        assert "old 2" in mirror.read_text()
        await fake.send("transcript", id="s1", gen=0, offset=3, next_offset=4, entries=[_line("live now")])
        for _ in range(60):
            if fed:
                break
            await asyncio.sleep(0.05)
        assert any("live now" in t for t in fed) and not any("old" in t for t in fed), fed
        task.cancel()
        await fake.drop()

    run(go())


def test_after_a_clear_the_new_files_lines_are_live(world):
    hub, host, registry, *_ = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        await fake.send("transcript", id="s1", gen=0, offset=0, next_offset=1, entries=[_line("one")])
        await settle()
        await fake.send("transcript.repointed", id="s1", gen=1)
        await settle()
        assert not hub.mirrors.in_backlog(node["id"], "s1")  # a mirror existed: gen 1 is the session's new file
        await fake.drop()

    run(go())


# ---------- through the real daemon (register_remote, _reap_dead, status) ----------

from test_orchestrator import d  # noqa: E402,F401  (a fixture)


@pytest.fixture
def real(d, tmp_path, monkeypatch):
    monkeypatch.setattr(nodelink, "PING_SECS", 3600.0)
    monkeypatch.setattr(hub_nodes, "HISTORY_QUIET_SECS", 0.0)
    monkeypatch.setattr(sessions, "MACHINES", {})
    (tmp_path / "config.json").write_text(json.dumps({"machine": "studio"}))
    clock, mono = Clock(), Clock(5000.0)
    hub = hub_nodes.Hub(tmp_path, d.REGISTRY, clock=clock, monotonic=mono)  # host: harnesses.HOST, as the daemon set it
    harnesses.set_remote(hub.wrap)
    yield d, hub, mono
    harnesses.set_remote(None)


def test_the_daemon_keeps_an_offline_nodes_session_for_the_grace_then_reaps_it(real):
    d, hub, mono = real
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        sid = nodelink.hub_session_id(node["id"], "s1")
        assert d.REGISTRY.sessions[sid].machine == "devbox"
        await d._reap_dead()
        assert sid in d.REGISTRY.sessions  # online, listed
        await fake.drop()
        mono.now += nodelink.OFFLINE_GRACE_SECS - 1
        await d._reap_dead()
        assert sid in d.REGISTRY.sessions and not sessions.online(d.REGISTRY.sessions[sid])
        mono.now += 2
        await d._reap_dead()
        assert sid not in d.REGISTRY.sessions

    run(go())


def test_a_node_session_back_after_its_machine_was_offline_keeps_its_name_and_was_not_called_closed(real, monkeypatch):
    """The node's session was reaped after the grace and said as "closed" (it was only offline), and when the machine
    came back it lost the name the user had given it (register_remote never read the names kept for a return)."""
    d, hub, mono = real
    said = []

    async def say(text):
        said.append(text)

    monkeypatch.setattr(d, "say", say)
    monkeypatch.setattr(d, "_add_worker", lambda s: asyncio.sleep(0))
    monkeypatch.setattr(d, "_refresh_brief", lambda s: asyncio.sleep(0))
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry(title="Fix the cart"))
        sid = nodelink.hub_session_id(node["id"], "s1")
        d.REGISTRY.rename(sid, "billing")
        d.REGISTRY.sessions[sid].named_by = "user"
        await fake.drop()
        d.state.conn = SimpleNamespace(workers={})
        mono.now += nodelink.OFFLINE_GRACE_SECS + 1
        await d._reap_dead()
        d.state.conn = None
        assert sid not in d.REGISTRY.sessions and said and "billing went offline with devbox" in said[0]
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry(title="Fix the cart"))
        assert d.REGISTRY.sessions[sid].name == "billing"
        await fake.drop()

    run(go())


def test_only_a_session_its_node_says_joined_inside_its_own_turn_has_that_turns_end_kept_quiet(real, monkeypatch):
    """A session listed when its node linked is not running /pointe:voice: its next finished turn is news. Only one the
    node announces as registered from inside that turn (`session.joined`, `joining`) has that turn's end kept quiet,
    and a snapshot cannot claim it for itself."""
    d, hub, mono = real
    monkeypatch.setattr(d, "_add_worker", lambda s: asyncio.sleep(0))
    monkeypatch.setattr(d, "_refresh_brief", lambda s: asyncio.sleep(0))
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry("s1"), entry("s2", "api", joining=True))
        await fake.send("session.joined", id="s3", joining=True)
        await fake.send("session.joined", id="s4", joining=False)
        await fake.send_sessions(entry("s1"), entry("s2", "api"), entry("s3", "web"), entry("s4", "docs"))
        joining = {s.name: s.joining for s in d.REGISTRY.sessions.values()}
        assert joining == {"shop": False, "api": False, "web": True, "docs": False}
        await fake.drop()

    run(go())


def test_the_daemon_reaps_a_session_its_node_says_left(real):
    d, hub, mono = real
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry(), entry("s2", "api"))
        await fake.send("session.left", id="s1", why="exited")
        await settle()
        await d._reap_dead()
        assert [s.name for s in d.REGISTRY.sessions.values()] == ["api"]
        await fake.drop()

    run(go())


def test_the_status_shows_the_node_and_its_sessions(real):
    from test_orchestrator import client_for

    d, hub, mono = real
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        return fake

    fake = None

    async def both():
        nonlocal fake
        fake = await go()
        status = await asyncio.to_thread(lambda: client_for(d).get("/voice/status").json())
        await fake.drop()
        return status

    status = run(both())
    names = [m["name"] for m in status["machines"]]
    assert names[0] == "studio" and "devbox" in names
    devbox = next(m for m in status["machines"] if m["name"] == "devbox")
    assert devbox["online"] and devbox["key_fp"] == nodelink.fingerprint(node["key"])
    [shop] = [s for s in status["sessions"] if s["name"].startswith("shop")]
    assert shop["machine"] == "devbox" and shop["online"]


def test_with_no_call_up_the_daemon_does_not_hold_a_remote_prompt_so_no_holding(real):
    d, hub, mono = real
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        await fake.send("permission.request", **_request())
        with pytest.raises(asyncio.TimeoutError):
            await fake.recv("permission.holding", timeout=0.2)
        await fake.drop()

    run(go())


# ---------- the daemon wires the link (integration) ----------

def test_the_daemon_installs_the_node_link(d):
    paths = {getattr(r, "path", None) for r in d.app.routes}
    assert {nodelink.PATH, nodelink.PAIR_PATH, "/voice/hub/invite", "/voice/hub/nodes", "/voice/hub/revoke"} <= paths
    assert isinstance(d.HUB, hub_nodes.Hub) and d.HUB.registry is d.REGISTRY
    assert harnesses.HOST.invite == d.HUB.invites.status and harnesses.HOST.on_call == d.HUB.on_call


def test_the_hub_tells_a_node_its_vendors_by_name_never_a_model_or_key(d, monkeypatch):
    assert harnesses.HOST.vendors is d._vendor_names
    assert d._vendor_names() == ["Gemini", "Soniox", "ElevenLabs"]  # the fixture's brain/reader/checker are gemini:...
    monkeypatch.setattr(d, "_setup", d.vendors.Setup(brain="anthropic:claude-sonnet-5-5", reader="gemini:gemini-3.8-flash",
                                                     checker="anthropic:claude-haiku-5-5", ears="soniox",
                                                     mouth="local:kokoro-mlx:af_heart"))
    assert d._vendor_names() == ["Anthropic", "Gemini", "Soniox"]  # a local mouth sends nothing anywhere
    monkeypatch.setattr(d.vendors, "local_only", lambda: True)
    assert d._vendor_names() == []



def test_a_prompt_re_offered_on_a_new_link_is_asked_again_but_a_duplicate_on_one_link_is_not(real, monkeypatch):
    from test_orchestrator import fake_conn

    d, hub, mono = real
    node = paired(hub)
    put: list[str] = []
    original = d._put_permission

    async def recording(session, request_id, *a, **k):
        put.append(request_id)
        return await original(session, request_id, *a, **k)

    monkeypatch.setattr(d, "_put_permission", recording)
    d.state.conn = fake_conn()
    pending = {k: v for k, v in _request().items() if k != "id"}

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry(pending=pending))  # a snapshot listing it, and the frame: one link, one ask
        await fake.send("permission.request", **_request())
        await fake.recv("permission.holding")
        await settle()
        assert put == ["p1"]
        await fake.drop()  # the link drops; the node keeps the prompt held for its grace window and comes back
        again = FakeNode(hub, node)
        await again.connect()
        await again.send_sessions(entry(pending=pending))
        await again.send("permission.request", **_request())
        assert (await again.recv("permission.holding"))["request_id"] == "p1"
        await settle()
        assert put == ["p1", "p1"]  # the owner is asked again: the prompt the node re-offers is read out once more
        await again.drop()

    run(go())


def test_a_machine_signed_out_on_disk_is_refused_and_its_live_link_closes(world):
    """`pointe pair rotate` or `off` in a terminal empties nodes.json under the running daemon."""
    hub, host, registry, *_ = world
    node, other = paired(hub), hub.nodes.add("laptop", "macos")

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry())
        hub.nodes.path.write_text(json.dumps({"hub_id": hub.nodes.hub_id, "nodes": []}))
        await hub.drop_unpaired()
        assert (await fake.recv("unpaired"))["t"] == "unpaired"
        assert await fake.recv() is None
        assert not registry.sessions[nodelink.hub_session_id(node["id"], "s1")].alive()
        assert node["id"] not in hub.live and "devbox" not in sessions.MACHINES
        late = FakeNode(hub, other)
        assert await late.connect() is None and late.pipe.closed[0] == nodelink.CLOSE_UNAUTHORIZED

    run(go())


async def _never(*_a, **_k):
    await asyncio.Event().wait()


@pytest.mark.parametrize("how", ["revoked here", "signed out on disk"])
def test_a_machine_that_reads_nothing_does_not_hold_up_the_sign_out_of_the_next(world, monkeypatch, how):
    hub, *_ = world
    monkeypatch.setattr(hub_nodes, "TELL_SECS", 0.05, raising=False)
    first, second = paired(hub), paired(hub, "laptop")

    async def go():
        stuck, fake = FakeNode(hub, first), FakeNode(hub, second)
        await stuck.connect(), await fake.connect()
        stuck.pipe.send_text = stuck.pipe.close = _never
        if how == "revoked here":
            await asyncio.wait_for(hub.revoke("devbox"), 2)
            await asyncio.wait_for(hub.revoke("laptop"), 2)
        else:
            hub.nodes.path.write_text(json.dumps({"hub_id": hub.nodes.hub_id, "nodes": []}))
            await asyncio.wait_for(hub.drop_unpaired(), 2)
        assert (await fake.recv("unpaired"))["t"] == "unpaired"
        await asyncio.wait_for(stuck.task, 2)  # its link ends too, with nobody told
        assert not hub.live

    run(go())


def test_machines_signed_out_together_are_all_cut_off_before_the_first_is_told(world):
    hub, *_ = world
    entries = [paired(hub), paired(hub, "laptop")]

    async def go():
        fakes = [FakeNode(hub, e) for e in entries]
        for fake in fakes:
            await fake.connect()
        nodes = [hub.live[e["id"]] for e in entries]
        await nodes[0].lock.acquire()  # a frame on its way: the next one waits
        waiting = asyncio.create_task(hub._send(nodes[0], "{}"))
        await settle()
        written = []
        for fake in fakes:
            fake.pipe.send_text = lambda text: written.append(text) or _never()
        hub.nodes.path.write_text(json.dumps({"hub_id": hub.nodes.hub_id, "nodes": []}))
        ending = asyncio.create_task(hub.drop_unpaired())
        await asyncio.sleep(0)
        assert [n.socket for n in nodes] == [None, None]
        nodes[0].lock.release()
        assert await asyncio.wait_for(waiting, 1) is False
        heard = []
        hub._on_frame = lambda node, frame: heard.append(frame) or _never()
        await fakes[0].send_sessions(entry())
        assert heard == [] and all(json.loads(w)["t"] == "unpaired" for w in written)
        ending.cancel()

    run(go())


def test_a_machine_signed_out_while_its_sessions_join_adds_no_more(world):
    hub, host, registry, *_ = world
    devbox = paired(hub)

    async def go():
        fake = FakeNode(hub, devbox)
        await fake.connect()
        joined, first = [], asyncio.Event()

        async def register(node_id, name, e):
            joined.append(e["id"])
            await first.wait()

        host.register_remote = register
        node = hub.live[devbox["id"]]
        snapshot = asyncio.create_task(hub._snapshot(node, [entry("s1"), entry("s2", "docs")]))
        await settle()
        hub._cut(node)
        first.set()
        await asyncio.wait_for(snapshot, 1)
        assert joined == ["s1"]

    run(go())


def test_a_machine_revoked_while_a_new_connection_of_its_is_weighed_stays_out(world, monkeypatch):
    hub, *_ = world
    monkeypatch.setattr(hub_nodes, "STALE_PROBE_SECS", 0.3)
    entry = paired(hub)

    async def go():
        old, new = FakeNode(hub, entry), FakeNode(hub, entry)
        await old.connect()
        joining = asyncio.create_task(new.connect())
        for _ in range(100):  # the hub asks the old link whether it still answers
            if hub.live[entry["id"]].probing:
                break
            await asyncio.sleep(0.01)
        await hub.revoke("devbox")
        assert await asyncio.wait_for(joining, 3) is None and new.pipe.closed[0] == nodelink.CLOSE_UNAUTHORIZED
        assert not hub.live and "devbox" not in sessions.MACHINES

    run(go())


def test_revoking_a_machine_ends_a_code_made_for_one_of_its_name(world):
    hub, *_ = world
    paired(hub)
    for name, after in (("devbox", 403), ("laptop", 200)):
        if hub.nodes.by_name("devbox") is None:
            paired(hub)
        code = hub.invites.make(name=name)
        run(hub.revoke("devbox"))
        assert hub.pair({"code": code, "name": name, "os": "linux"}, "10.0.0.1")[0] == after, name


# ---------- before the HMAC: what a stranger on the network can hold ----------

class AddressedPipe(Pipe):
    def __init__(self, host):
        super().__init__()
        self.client = type("Client", (), {"host": host})()
        self.accepted = False

    async def accept(self):
        self.accepted = True


def test_sockets_waiting_for_a_hello_are_capped_per_address_and_in_all(world, monkeypatch):
    """/voice/node is open before any proof and waits HELLO_WAIT_SECS for the hello: a stranger must not hold an
    unbounded number of those. Past the cap a socket is refused before it is accepted; a node retries with backoff."""
    hub, *_ = world
    monkeypatch.setattr(hub_nodes, "MAX_WAITING_PER_ADDRESS", 2, raising=False)
    monkeypatch.setattr(hub_nodes, "MAX_WAITING", 3, raising=False)
    node = paired(hub)

    async def go():
        silent = [AddressedPipe("100.64.0.9") for _ in range(2)]
        tasks = [asyncio.create_task(hub.serve(p)) for p in silent]
        await settle()
        assert all(p.accepted and p.closed is None for p in silent)  # each holds a challenge, waiting for a hello
        third = AddressedPipe("100.64.0.9")
        await asyncio.wait_for(hub.serve(third), 1)
        assert not third.accepted and third.closed is not None  # its address holds its share
        other = AddressedPipe("100.64.0.10")
        tasks.append(asyncio.create_task(hub.serve(other)))
        await settle()
        assert other.accepted and other.closed is None
        fourth = AddressedPipe("100.64.0.11")
        await asyncio.wait_for(hub.serve(fourth), 1)
        assert not fourth.accepted and fourth.closed is not None  # all of them together hold the rest
        await silent[0].to_hub.put(None)  # one gives up: its place is free again
        await settle()
        fake = FakeNode(hub, node)
        assert (await fake.connect())["t"] == "welcome"
        await fake.drop()
        assert hub._waiting == {"100.64.0.9": 1, "100.64.0.10": 1}  # a welcomed link no longer counts as waiting
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        assert hub._waiting == {}

    run(go())


def _logged(level="INFO"):
    from loguru import logger
    lines: list[str] = []
    sink = logger.add(lambda m: lines.append(str(m)), level=level, diagnose=False, backtrace=False)
    return lines, lambda: logger.remove(sink)


def _raw_hello(name, node_id="f" * 16):
    return json.dumps({"t": "hello", "protocol": nodelink.PROTOCOL, "auth": "00" * 32, "now": 1.0,
                       "node": {"id": node_id, "name": name, "os": "linux", "arch": "x86_64", "version": "1.0.1",
                                "harnesses": ["claude-code"]}})


def test_a_refused_hello_with_a_megabyte_name_logs_under_a_kilobyte(world):
    """/voice/node takes no secret before the hello: what a stranger puts in it must not reach daemon.log whole."""
    hub, *_ = world
    lines, done = _logged()

    async def go():
        for name in ("x" * (nodelink.MAX_FRAME_BYTES - 400), "y" * 5000):
            pipe = AddressedPipe("100.64.0.9")
            task = asyncio.create_task(hub.serve(pipe))
            await pipe.to_node.get()  # the challenge
            await pipe.to_hub.put(_raw_hello(name))
            await asyncio.wait_for(task, 2)
            assert pipe.closed is not None

    try:
        run(go())
    finally:
        done()
    assert sum(len(line) for line in lines) < 1024, lines


def test_a_refused_hello_is_logged_once_per_address_a_minute(world):
    hub, host, registry, clock, mono, state = world
    lines, done = _logged()

    async def refuse(address):
        pipe = AddressedPipe(address)
        task = asyncio.create_task(hub.serve(pipe))
        await pipe.to_node.get()
        await pipe.to_hub.put(_raw_hello("stranger"))
        await asyncio.wait_for(task, 2)
        assert pipe.closed[0] == nodelink.CLOSE_UNAUTHORIZED

    async def go():
        for _ in range(50):
            await refuse("100.64.0.9")
        assert len([x for x in lines if "refused" in x]) == 1
        await refuse("100.64.0.10")  # another address is told
        assert len([x for x in lines if "refused" in x]) == 2
        mono.now += hub_nodes.REFUSED_LOG_SECS + 1  # and the first again, a window later
        await refuse("100.64.0.9")
        assert len([x for x in lines if "refused" in x]) == 3

    try:
        run(go())
    finally:
        done()


def test_an_addresss_over_rate_pairing_guesses_are_logged_once_per_invite(world):
    hub = world[0]
    hub.invites.make()
    bad = {"code": "AAAA-AAAA", "name": "devbox", "os": "linux"}
    lines, done = _logged()
    try:
        codes = [hub.pair(bad, "10.0.0.2")[0] for _ in range(200)]
    finally:
        done()
    assert codes[:5] == [403] * 5 and set(codes[5:]) == {429}
    assert len([x for x in lines if "too many attempts" in x]) == 1
    assert len([x for x in lines if "wrong code" in x]) == 5  # every compared guess still is (at most 20 an invite)


def test_a_hub_that_cannot_read_its_machines_at_start_never_tells_one_to_delete_its_key(world):
    """nodes.json unreadable at start (set aside): the hub knows no machine, which is not the same as having revoked
    them. A node closed 4401 deletes its key; this close keeps it and retries, so once the file is repaired every machine
    comes back. A pairing after it writes a new file, and 4401 means revoked again (the start's log line says so)."""
    hub, *_, tmp = world
    node = paired(hub)
    path = tmp / "nodes.json"
    path.write_text('{"hub_id": "' + hub.nodes.hub_id + '", "nodes": [{"id": ')
    hub.nodes = hub_nodes.NodesRegistry(path)

    async def go():
        fake = FakeNode(hub, node)
        assert await fake.connect() is None
        assert fake.pipe.closed[0] == nodelink.CLOSE_HUB_UNREADABLE, fake.pipe.closed
        paired(hub, "other")
        again = FakeNode(hub, node)
        assert await again.connect() is None and again.pipe.closed[0] == nodelink.CLOSE_UNAUTHORIZED

    run(go())


def test_machines_known_before_nodes_json_is_damaged_under_the_daemon_stay_through_a_new_pairing(world):
    """Damaged under the running daemon: the machines it read before stay paired (they link, and can be revoked), an
    unknown one is told to try again later, and a new pairing writes them all back, the damaged file set aside."""
    hub, *_, tmp = world
    linked, offline = paired(hub), paired(hub, "laptop")
    path = tmp / "nodes.json"

    async def go():
        fake = FakeNode(hub, linked)
        await fake.connect()
        path.write_text("{not json")
        stranger = FakeNode(hub, {**offline, "id": "f" * 16})
        assert await stranger.connect() is None and stranger.pipe.closed[0] == nodelink.CLOSE_HUB_UNREADABLE
        back = FakeNode(hub, offline)
        assert (await back.connect())["t"] == "welcome", "a machine read before links as ever"
        paired(hub, "studio2")
        await hub.drop_unpaired()
        assert hub.live[linked["id"]].online and not hub.nodes.unreadable
        names = sorted(n["name"] for n in json.loads(path.read_text())["nodes"])
        assert names == ["devbox", "laptop", "studio2"], names
        [aside] = tmp.glob("nodes.json.broken-*")
        assert aside.read_text() == "{not json"
        assert await hub.revoke("laptop")
        frames = []
        while not fake.pipe.to_node.empty():
            text = fake.pipe.to_node.get_nowait()
            frames.append(None if text is None else json.loads(text)["t"])
        assert "unpaired" not in frames and None not in frames, frames
        await fake.drop()

    run(go())


def test_a_snapshot_with_more_sessions_than_a_machine_runs_is_cut_keeping_the_ones_that_wait(world):
    """A machine this hub paired, or one it dialed, lists its sessions; each listed one becomes a session on the voice.
    A list far longer than any machine runs is cut at MAX_SNAPSHOT_SESSIONS, the ones waiting on a prompt kept first."""
    hub, host, registry, *_ = world
    node = paired(hub)
    many = hub_nodes.MAX_SNAPSHOT_SESSIONS + 50

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(*[entry(f"s{i}", f"n{i}") for i in range(many - 1)],
                                 entry("waits", "waits", pending={"request_id": "r1"}))
        registered = [c[3] for c in host.calls if c[0] == "register"]
        assert len(registered) == hub_nodes.MAX_SNAPSHOT_SESSIONS and registered[0] == "waits"
        assert len(hub.live[node["id"]].sessions) == hub_nodes.MAX_SNAPSHOT_SESSIONS
        await fake.drop()

    run(go())


@pytest.mark.parametrize("damage", ["{not json", "null", "[]", "a folder"])
def test_a_linked_machine_stays_linked_and_keeps_its_key_while_nodes_json_is_unreadable(world, damage):
    """The pass that closes the links of machines signed out on disk (`drop_unpaired`) must tell a damaged file from a
    sign-out: an `unpaired` frame makes the node delete its key."""
    hub, host, registry, *_, tmp = world
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        if damage == "a folder":  # a read that fails with something other than "no such file"
            hub.nodes.path.unlink()
            hub.nodes.path.mkdir()
        else:
            hub.nodes.path.write_text(damage)
        try:
            await hub.drop_unpaired()
            assert hub.nodes.unreadable and hub.live[node["id"]].online
            stranger = FakeNode(hub, {**node, "id": "f" * 16})
            assert await stranger.connect() is None and stranger.pipe.closed[0] == nodelink.CLOSE_HUB_UNREADABLE
        finally:
            if hub.nodes.path.is_dir():
                hub.nodes.path.rmdir()
        frames = []
        while not fake.pipe.to_node.empty():
            text = fake.pipe.to_node.get_nowait()
            frames.append(None if text is None else json.loads(text)["t"])
        assert "unpaired" not in frames and None not in frames, frames
        await fake.drop()

    run(go())


def test_a_nodes_file_repaired_by_its_mode_alone_is_read_again(world):
    """A file written with a mode the daemon cannot read is not recorded as read: chmod changes no inode, time or size,
    so a repair that only restores the mode would otherwise go unseen until the daemon restarts."""
    hub, *_ = world
    paired(hub)
    text, path = hub.nodes.path.read_text(), hub.nodes.path
    path.unlink()
    path.write_text(text)  # written again, by something that left it unreadable
    path.chmod(0)
    try:
        hub.nodes.refresh()
        assert hub.nodes.unreadable
    finally:
        hub.nodes.path.chmod(0o600)
    assert hub.nodes.by_name("devbox") is not None and not hub.nodes.unreadable
