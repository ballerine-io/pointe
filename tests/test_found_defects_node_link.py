"""Link, hub and node protocol: each test here is written to FAIL on a pre-release build and names the defect."""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
from pointe import harnesses  # noqa: E402
from pointe import hub_nodes  # noqa: E402
from pointe import nodelink  # noqa: E402
from pointe import sessions  # noqa: E402
from pointe.sessions import Session  # noqa: E402
from test_hub_nodes import FakeNode, _request, entry, paired, real, run, settle  # noqa: E402,F401  (real is a fixture)
from test_hub_nodes import world  # noqa: E402,F401
import test_node  # noqa: E402
from test_node import FakeHub, _body  # noqa: E402
from test_orchestrator import d, fake_conn  # noqa: E402,F401


# ---------- 3. the node never gets past a transcript line longer than READ_MAX ----------

def test_a_line_longer_than_one_read_does_not_stall_shipping_for_good(tmp_path, monkeypatch):
    monkeypatch.setattr(test_node.node, "READ_MAX", 4096)  # the real cap is 4 MB: a pasted screenshot is bigger
    big = json.dumps({"type": "user", "image": "x" * 5000}) + "\n"  # one line over READ_MAX
    small = json.dumps({"type": "assistant", "message": {"content": "done"}}) + "\n"

    async def scenario(hub, n):
        body = _body(tmp_path)
        Path(body["transcript"]).write_text(big + small)
        await n.register(body)
        await hub.next("transcript.repointed")
        try:
            frame = await hub.next("transcript", timeout=2)
        except asyncio.TimeoutError:
            pytest.fail("nothing shipped: the node re-reads the same READ_MAX bytes every poll and never advances")
        assert frame["next_offset"] == len((big + small).encode())
        assert frame["entries"] == [small]  # the oversize line is skipped, its bytes counted, the rest ships

    test_node.run(scenario, tmp_path)


# ---------- 1. hub restart, then the page connects: the one held prompt is asked twice ----------

def _restored_remote(d, hub, node, request_id="p1"):
    """A remote session as Registry.load brings it back after a hub restart: machine set, its prompt still pending
    (PERSISTED carries permission_id, permission_text, permission_spoken)."""
    sid = nodelink.hub_session_id(node["id"], "s1")
    s = Session(id=sid, name="shop", cwd="/home/u/shop", machine="devbox", harness="claude-code",
                harness_data={"remote_id": "s1", "node_id": node["id"], "files": []},
                permission_id=request_id, permission_text="[permission request] Bash: List files\n{\"command\": \"ls\"}",
                permission_full="Bash: List files\n{\"command\": \"ls\"}", permission_spoken="run: ls", permission_cut=False)
    s.transcript = harnesses.of(s).transcript_path(s)
    d.REGISTRY.add(s)
    d.REGISTRY.active_id = sid
    return s


def test_after_a_hub_restart_the_held_prompt_is_asked_once_when_the_page_connects(real, monkeypatch):
    d, hub, mono = real
    node = paired(hub)
    session = _restored_remote(d, hub, node)
    asked: list[str] = []
    original = d._ask_permission

    async def counting(s):
        asked.append(s.permission_id)
        return await original(s)

    async def no_worker(_s):
        pass

    monkeypatch.setattr(d, "_ask_permission", counting)
    monkeypatch.setattr(d, "_add_worker", no_worker)
    monkeypatch.setattr(harnesses.HOST, "on_call", hub.on_call, raising=False)  # as hub_nodes.install wires it
    d.state.conn, d.state.call_sent = None, None
    pending = {k: v for k, v in _request().items() if k != "id"}

    async def go():
        fake = FakeNode(hub, node)
        welcome = await fake.connect()
        assert welcome["call_up"] is False
        await fake.send_sessions(entry(pending=pending))  # the node still holds it (within its grace window)
        assert asked == []  # no call yet: not put
        await d._on_connect(fake_conn())  # the page reconnects; _notify_call sends `call {up: true}`
        call = await fake.recv("call")
        assert call["up"] is True
        await fake.send("permission.request", **_request())  # node._reoffer: the same request_id again
        await fake.recv("permission.holding")
        await settle()
        await fake.drop()

    run(go())
    assert asked == ["p1"], f"the one held prompt was asked {len(asked)} times: {asked}"


def test_a_reoffer_that_lands_while_the_page_connects_is_asked_once(real, monkeypatch):
    """From the two-machine run on 1.13.2: after a hub restart the node's re-offer (sent on `call {up: true}`, which
    _on_connect sends first) arrived before _on_connect marked the prompt as held on this link, so it was put and read
    out, and then _on_connect asked it again: the read-out twice back to back, and the yes after it fell inside the
    second one's playback and did not count."""
    d, hub, mono = real
    node = paired(hub)
    session = _restored_remote(d, hub, node)
    asked: list[str] = []
    original = d._ask_permission
    reoffered = asyncio.Event()

    async def counting(s):
        asked.append(s.permission_id)
        return await original(s)

    async def slow_worker(_s):  # _on_connect is mid-way when the node's re-offer lands
        await reoffered.wait()

    monkeypatch.setattr(d, "_ask_permission", counting)
    monkeypatch.setattr(d, "_add_worker", slow_worker)
    monkeypatch.setattr(harnesses.HOST, "on_call", hub.on_call, raising=False)
    d.state.conn, d.state.call_sent = None, None
    pending = {k: v for k, v in _request().items() if k != "id"}

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry(pending=pending))
        connecting = asyncio.create_task(d._on_connect(fake_conn()))
        call = await fake.recv("call")
        assert call["up"] is True
        await fake.send("permission.request", **_request())
        await fake.recv("permission.holding")
        reoffered.set()
        await connecting
        await settle()
        await fake.drop()

    run(go())
    assert asked == ["p1"], f"the one held prompt was asked {len(asked)} times: {asked}"


# ---------- 2. a snapshot that lands while the answer is in flight resurrects the prompt ----------

def test_a_snapshot_during_delivery_of_an_answer_does_not_bring_the_prompt_back(real, monkeypatch):
    d, hub, mono = real
    node = paired(hub)
    put: list[str] = []
    original = d._put_permission

    async def recording(session, request_id, *a, **k):
        put.append(request_id)
        return await original(session, request_id, *a, **k)

    async def no_worker(_s):
        pass

    monkeypatch.setattr(d, "_put_permission", recording)
    monkeypatch.setattr(d, "_add_worker", no_worker)
    d.state.conn = fake_conn()
    pending = {k: v for k, v in _request().items() if k != "id"}

    async def go():
        fake = FakeNode(hub, node)
        await fake.connect()
        await fake.send_sessions(entry(pending=pending))
        await fake.send("permission.request", **_request())
        await fake.recv("permission.holding")
        await settle()
        session = d.REGISTRY.sessions[nodelink.hub_session_id(node["id"], "s1")]
        assert put == ["p1"] and session.permission_id == "p1"
        answering = asyncio.create_task(d._apply_answer(session, "p1", "allow", "tapped"))
        answer = await fake.recv("permission.answer")
        assert answer["request_id"] == "p1"
        # The node's liveness tick sends a snapshot (a title changed) before its permission.answered goes out; the
        # prompt is still listed as pending there because the node has not released the hook yet.
        await fake.send_sessions(entry(pending=pending, title="New title"))
        await fake.send("permission.answered", request_id="p1", ok=True)
        assert await answering is True
        await settle()
        await fake.drop()
        return session

    session = run(go())
    assert put == ["p1"], f"the answered prompt was put to the user again: {put}"
    assert session.permission_id is None, "a prompt the node released is pending again on the hub (a ghost card)"


# ---------- 4. a /resume on the node ships an old conversation as live news ----------

def test_a_move_to_a_file_that_already_holds_a_conversation_is_shipped_as_history(tmp_path):
    home = tmp_path / "claude-home"
    (home / "sessions").mkdir(parents=True)
    (home / "projects" / "p").mkdir(parents=True)
    old = "".join(json.dumps({"type": "assistant", "message": {"content": f"turn {i} finished"}}) + "\n" for i in range(50))

    async def scenario(hub, n):
        body = _body(tmp_path)
        Path(body["transcript"]).write_text('{"n": 0}\n')
        await n.register(body)
        await hub.next("transcript")
        resumed = home / "projects" / "p" / "old-id.jsonl"
        resumed.write_text(old)  # /resume: Claude Code moves the session onto a file that already happened
        (home / "sessions" / f"{os.getpid()}.json").write_text(json.dumps({"sessionId": "old-id"}))
        repointed = await hub.next("transcript.repointed")
        assert repointed.get("history") is True, (
            "a repoint onto a file that already holds a conversation is sent as a live move: the hub writes it "
            "straight into the mirror and the follower feeds whatever lands after its reopen as news")

    test_node.run(scenario, tmp_path)


# ---------- a stale-probe takeover from another address is told to the owner ----------

def _takeover(hub, node, old_address, new_address):
    from types import SimpleNamespace

    async def go():
        old, new = FakeNode(hub, node), FakeNode(hub, node)
        old.pipe.client, new.pipe.client = SimpleNamespace(host=old_address), SimpleNamespace(host=new_address)
        assert (await old.connect())["t"] == "welcome"
        assert (await new.connect())["t"] == "welcome"  # old answers no ping: its link is replaced
        await asyncio.wait_for(old.task, 2)
        notice = hub.live[node["id"]].machine.notice
        await new.drop()
        return notice

    return run(go())


def test_a_link_replaced_from_another_address_is_told_to_the_owner(world, monkeypatch):
    hub, *_ = world
    monkeypatch.setattr(hub_nodes, "STALE_PROBE_SECS", 0.2, raising=False)
    node = paired(hub)
    notice = _takeover(hub, node, "100.64.0.5", "100.64.0.99")
    assert "100.64.0.99" in notice and "100.64.0.5" in notice and "revoke" in notice


def test_a_link_replaced_from_the_same_address_says_nothing(world, monkeypatch):
    hub, *_ = world
    monkeypatch.setattr(hub_nodes, "STALE_PROBE_SECS", 0.2, raising=False)
    node = paired(hub)
    assert _takeover(hub, node, "100.64.0.5", "100.64.0.5") == ""


# ---------- 5. frames arriving are not counted as life: only pongs are ----------

def test_a_node_that_keeps_sending_frames_is_not_declared_dead_for_late_pongs(world, monkeypatch):
    hub, host, registry, clock, mono, state = world
    monkeypatch.setattr(nodelink, "PING_SECS", 0.01)
    node = paired(hub)

    async def go():
        fake = FakeNode(hub, node)
        welcome = await fake.connect()
        assert welcome["t"] == "welcome"
        await fake.send_sessions(entry())
        line = json.dumps({"n": 1}) + "\n"
        offset = 0
        for _ in range(6):  # a backlog streaming over a slow uplink: data arrives, the pongs wait behind it
            mono.now += 2.5
            await fake.send("transcript", id="s1", gen=0, offset=offset, next_offset=offset + len(line), entries=[line])
            offset += len(line)
            await asyncio.sleep(0.03)
        await settle()
        assert fake.pipe.closed is None, f"closed {fake.pipe.closed} while its frames were arriving"
        await fake.drop()

    run(go())
