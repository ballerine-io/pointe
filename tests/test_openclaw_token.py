"""OpenClaw device tokens on the Mac side (pointe/harnesses/openclaw.py, docs/design/agents.md): the token a gateway
issues in hello-ok is kept with its role, scopes, address and device id, and later connects send it alone; each failure
of the token has its own answer. The store is a dict here, never a Keychain."""

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import aiohttp
import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_fakes import TOKEN, FakeOpenClaw, serve  # noqa: E402
from pointe import agents  # noqa: E402
from pointe.harnesses import agent as base  # noqa: E402
from pointe.harnesses import openclaw  # noqa: E402
from pointe.harnesses.base import HOST  # noqa: E402
from pointe.harnesses.openclaw import MACHINE, OpenClaw  # noqa: E402
from pointe.harnesses.openclaw_device import Identity, new_key  # noqa: E402
from pointe.sessions import Session  # noqa: E402


@pytest.fixture
def world(tmp_path, monkeypatch):
    """One OpenClaw agent. `keychain` stands for the Keychain: the device key by its item, the device token record by
    its item; `writes` counts device token saves and deletions."""
    monkeypatch.setattr(HOST, "state_dir", tmp_path)
    monkeypatch.setattr(HOST, "hold_permission", None)
    monkeypatch.setattr(HOST, "save_sessions", lambda: None, raising=False)
    monkeypatch.setattr(HOST, "refresh_notes", None, raising=False)
    monkeypatch.setattr(openclaw.Link, "BACKOFF", (0.05, 0.2))
    monkeypatch.setattr(openclaw, "_refused", set())
    box = {"agent": None, "keychain": {}, "writes": [], "secret": TOKEN}

    def device(agent):
        return box["keychain"].setdefault(agent.device_item, new_key())

    def keep(agent, record):
        box["writes"].append(record)
        if record is None:
            box["keychain"].pop(agent.token_item, None)
        else:
            box["keychain"][agent.token_item] = json.dumps(record)
        return None

    monkeypatch.setattr(base, "CONFIG", lambda sid: box["agent"] if box["agent"] and box["agent"].session_id == sid else None)
    monkeypatch.setattr(base, "SECRET", lambda agent: box["secret"])
    monkeypatch.setattr(base, "DEVICE", device)
    monkeypatch.setattr(base, "DEVICE_TOKEN", lambda agent: json.loads(box["keychain"].get(agent.token_item, "null")))
    monkeypatch.setattr(base, "KEEP_DEVICE_TOKEN", keep)
    return box


def _session(agent) -> Session:
    return Session(id=agent.session_id, name=agent.name, cwd="/nonexistent", pid=0, harness="openclaw",
                   transcript=str(base.AgentHarness.mirror_path(agent.session_id)), harness_data={"agent": agent.name})


async def _until(probe, secs=5.0):
    end = asyncio.get_running_loop().time() + secs
    while asyncio.get_running_loop().time() < end:
        if probe():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("timed out")


async def _checked(harness, session):
    harness._health.pop(session.id, None)
    await harness.probe(session)
    return harness.state(session)


async def _dropped(fake: FakeOpenClaw, harness, session) -> None:
    """The gateway closes the socket; the link connects again."""
    link, before = harness.links[session.id], len(fake.connects)
    for ws in list(fake.sockets):
        await ws.close()
    fake.sockets.clear()
    await _until(lambda: len(fake.connects) > before and (link.ready.is_set() or bool(link.why)))


def _sends_shared(connect: dict) -> bool:
    return TOKEN in json.dumps(connect.get("auth"))


def _record(world, agent) -> dict | None:
    saved = world["keychain"].get(agent.token_item)
    return json.loads(saved) if saved else None


def _paired_world(world, fake, url) -> tuple:
    """An agent whose device the gateway approved before Pointe's link starts: (agent, session, harness, device id)."""
    world["agent"] = agent = agents.Agent(name="mika", kind="openclaw", url=url)
    device = Identity(world["keychain"].setdefault(agent.device_item, new_key())).device_id
    fake.pending[device] = {"requestId": "req-1", "scopes": openclaw.SCOPES}
    fake.approve("req-1")
    return agent, _session(agent), OpenClaw(), device


def _run(scenario, remote=True):
    fake = FakeOpenClaw(remote=remote)

    async def main():
        runner, url = await serve(fake.app())
        try:
            await scenario(fake, url)
        finally:
            await runner.cleanup()

    asyncio.run(main())
    return fake


def test_the_device_token_is_kept_and_later_connects_send_it_alone(world):
    async def scenario(fake, url):
        agent, session, harness, device = _paired_world(world, fake, url)
        try:
            assert await _checked(harness, session) == ("online", "")
            record = _record(world, agent)
            assert record == {"token": fake.device_tokens[device]["token"], "role": "operator",
                              "scopes": openclaw.SCOPES, "url": url, "device": device}
            await _dropped(fake, harness, session)
            await _dropped(fake, harness, session)
            assert await _checked(harness, session) == ("online", "")
            assert await harness.send(session, "book a table")
            await _until(lambda: fake.sent)
        finally:
            await harness.leave(session)
        assert [_sends_shared(c) for c in fake.connects] == [True, False, False], "the shared token once"
        for later in fake.connects[1:]:
            assert later["auth"] == {"token": record["token"], "deviceToken": record["token"]}, "no password copy"
            assert later["device"]["id"] == device
        assert world["writes"] == [record], "kept once: the same token again is not saved again"
        assert world["keychain"].get(agent.item) is None and world["secret"] == TOKEN, "the shared token stays saved"

        harness = OpenClaw()  # a restart: the first connect already uses the saved token
        try:
            assert await _checked(harness, session) == ("online", "")
        finally:
            await harness.leave(session)
        assert not _sends_shared(fake.connects[-1])

    _run(scenario)


@pytest.mark.parametrize("wrong", [{"url": "http://10.0.0.9:18789"}, {"device": "another-device-id"}, {"role": "node"}],
                         ids=lambda wrong: next(iter(wrong)))
def test_a_token_kept_for_another_address_device_or_role_is_not_sent(world, wrong):
    async def scenario(fake, url):
        agent, session, harness, device = _paired_world(world, fake, url)
        stale = {"token": "device-token-elsewhere", "role": "operator", "scopes": openclaw.SCOPES,
                 "url": url, "device": device, **wrong}
        world["keychain"][agent.token_item] = json.dumps(stale)
        try:
            assert await _checked(harness, session) == ("online", "")
        finally:
            await harness.leave(session)
        assert _sends_shared(fake.connects[0]) and "device-token-elsewhere" not in json.dumps(fake.connects)
        kept = _record(world, agent)
        assert (kept["url"], kept["device"], kept["role"]) == (url, device, "operator"), "replaced by the one it issued"

    _run(scenario)


def test_a_refused_device_token_is_deleted_and_the_shared_token_asks_once(world):
    async def scenario(fake, url):
        agent, session, harness, device = _paired_world(world, fake, url)
        try:
            assert await _checked(harness, session) == ("online", "")
            old = _record(world, agent)["token"]
            new = fake.rotate(device)
            await _dropped(fake, harness, session)
            await _until(lambda: (_record(world, agent) or {}).get("token") == new)
            assert await _checked(harness, session) == ("online", "")
        finally:
            await harness.leave(session)
        tried = [json.dumps(c["auth"]) for c in fake.connects]
        assert sum(old in t for t in tried) == 1, "sent once, refused once: no retry loop"
        after = tried[[i for i, t in enumerate(tried) if old in t][-1] + 1]
        assert TOKEN in after, "straight to the saved shared token"
        assert None in world["writes"], "the refused token deleted"

    _run(scenario)


@pytest.mark.parametrize("code, details", [("INVALID_REQUEST", {"code": "AUTH_DEVICE_TOKEN_MISMATCH"}),
                                           ("INVALID_REQUEST", {"code": "AUTH_TOKEN_MISMATCH"}),
                                           ("NOT_PAIRED", {"code": "PAIRING_REQUIRED", "requestId": "req-9"}),
                                           ("NOT_PAIRED", {})],
                         ids=["device token", "token", "pairing", "no details"])
def test_every_way_a_gateway_refuses_a_device_token_goes_back_to_the_shared_one(world, code, details):
    async def scenario(fake, url):
        agent, session, harness, device = _paired_world(world, fake, url)
        admit = fake._admit

        def refuses(params, nonce, ts):
            if params["auth"].get("deviceToken"):
                return None, {"code": code, "message": "unauthorized", "details": details}, None
            return admit(params, nonce, ts)

        try:
            assert await _checked(harness, session) == ("online", "")
            old = _record(world, agent)["token"]
            fake._admit, new = refuses, fake.rotate(device)
            before = len(fake.connects)
            await _dropped(fake, harness, session)
            await _until(lambda: (_record(world, agent) or {}).get("token") == new)
            assert await _checked(harness, session) == ("online", "")
            assert [_sends_shared(c) for c in fake.connects[before:]] == [False, True]
            assert old in json.dumps(fake.connects[before]["auth"]) and None in world["writes"]
        finally:
            await harness.leave(session)

    _run(scenario)


def test_trying_a_shared_token_neither_sends_nor_keeps_a_device_token(world, monkeypatch):
    """check() asks whether the token the person just entered works: the device token would answer for it."""
    async def scenario(fake, url):
        agent, session, harness, device = _paired_world(world, fake, url)
        reads = []
        monkeypatch.setattr(base, "DEVICE_TOKEN", lambda agent: reads.append(agent))
        assert await harness.check(agent, TOKEN) is None
        with pytest.raises(base.AgentError, match="refused that token"):
            await harness.check(agent, "a-wrong-made-up-token")
        assert reads == [] and world["writes"] == [], "the store is not touched"
        assert len(fake.device_tokens) == 1, "the gateway did issue one"
        assert not any("deviceToken" in c["auth"] for c in fake.connects)

    _run(scenario)


@pytest.mark.parametrize("stuck", ["not deleted", "not deleted, and no other one saved", "the deletion raises"])
def test_a_refused_device_token_is_never_sent_again_whatever_the_keychain_does(world, monkeypatch, stuck):
    """The refused token stays in the Keychain: it is remembered for this run, and each retry waits."""
    monkeypatch.setattr(openclaw.Link, "BACKOFF", (0.2, 0.2))
    keep = base.KEEP_DEVICE_TOKEN

    async def scenario(fake, url):
        agent, session, harness, device = _paired_world(world, fake, url)
        seen, admit = [], fake._admit

        def timed(params, nonce, ts):
            seen.append((asyncio.get_running_loop().time(), params["auth"]["token"]))
            return admit(params, nonce, ts)

        fake._admit = timed
        try:
            assert await _checked(harness, session) == ("online", "")
            old = _record(world, agent)["token"]

            def broken(agent, record):
                if record is None and stuck == "the deletion raises":
                    raise OSError("no keychain tool")
                return "not saved" if record is None or "no other" in stuck else keep(agent, record)

            monkeypatch.setattr(base, "KEEP_DEVICE_TOKEN", broken)
            fake.rotate(device)
            seen.clear()
            for _ in range(2):  # the second drop: still not the refused one
                await _dropped(fake, harness, session)
                await _until(harness.links[session.id].ready.is_set)
            assert await _checked(harness, session) == ("online", "")
        finally:
            await harness.leave(session)
        assert [token == old for _, token in seen].count(True) == 1, "sent once, refused once"
        assert len(seen) <= 4, "no loop"
        assert seen[1][0] - seen[0][0] >= 0.19, "the retry after a refusal waits"

    _run(scenario)


def test_a_removed_device_waits_for_approval_again_with_the_same_key(world):
    async def scenario(fake, url):
        agent, session, harness, device = _paired_world(world, fake, url)
        key = world["keychain"][agent.device_item]
        try:
            assert await _checked(harness, session) == ("online", "")
            fake.remove(device)
            await _dropped(fake, harness, session)
            await _until(lambda: fake.pending)
            await _until(lambda: harness.links[session.id].refusal is not None)
            state, why = await _checked(harness, session)
            request = fake.pending[device]["requestId"]
            assert state == "blocked" and f"openclaw devices approve {request}" in why, (state, why)
            assert _record(world, agent) is None, "the device token is deleted"
            assert world["keychain"][agent.device_item] == key, "the device key is kept"
            fake.approve(request)
            await _until(lambda: _record(world, agent) is not None)
            assert await _checked(harness, session) == ("online", "")
        finally:
            await harness.leave(session)

    _run(scenario)


def test_a_changed_shared_token_leaves_a_paired_device_online(world):
    async def scenario(fake, url):
        agent, session, harness, device = _paired_world(world, fake, url)
        try:
            assert await _checked(harness, session) == ("online", "")
            fake.change_token("a-new-made-up-token")
            await _dropped(fake, harness, session)
            assert await _checked(harness, session) == ("online", "")
        finally:
            await harness.leave(session)

    _run(scenario)


def test_a_changed_shared_token_stops_the_retries_and_asks_once(world):
    """An agent on the gateway's own machine has no device token: the shared token is all it has."""
    async def scenario(fake, url):
        world["agent"] = agent = agents.Agent(name="juniper", kind="openclaw", url=url)
        session, harness = _session(agent), OpenClaw()
        try:
            assert await _checked(harness, session) == ("online", "")
            assert _record(world, agent) is None, "loopback: no device token"
            fake.change_token("a-new-made-up-token")
            await _dropped(fake, harness, session)
            await _until(lambda: harness.links[session.id].why)
            refused = len(fake.connects)
            for _ in range(3):
                state, why = await _checked(harness, session)
                await asyncio.sleep(0.25)  # several backoffs
            assert state == "offline" and why == "juniper refused Pointe's credential: connect it again with a current one"
            assert len(fake.connects) == refused, "no retry loop against a changed token"
            assert await harness.send(session, "hello") is False
        finally:
            await harness.leave(session)

    _run(scenario, remote=False)


def test_a_refused_shared_token_is_tried_again_slowly_without_a_restart(world, monkeypatch):
    assert openclaw.Link.REFUSED_SECS >= 120, "minutes: a gateway locks out an address after ten refusals in one"
    monkeypatch.setattr(openclaw.Link, "REFUSED_SECS", 0.6)

    async def scenario(fake, url):
        world["agent"] = agent = agents.Agent(name="juniper", kind="openclaw", url=url)
        session, harness = _session(agent), OpenClaw()
        fake.change_token("a-new-made-up-token")
        try:
            assert (await _checked(harness, session))[0] == "offline"
            await asyncio.sleep(0.3)
            assert len(fake.connects) == 1, "not at the pace of an ordinary reconnect"
            fake.change_token(TOKEN)  # the owner puts the old one back
            await _until(harness.links[session.id].ready.is_set)
            assert await _checked(harness, session) == ("online", "")
            assert len(fake.connects) == 2
        finally:
            await harness.leave(session)

    _run(scenario, remote=False)


def test_a_new_shared_token_connects_at_once(world):
    async def scenario(fake, url):
        world["agent"] = agent = agents.Agent(name="juniper", kind="openclaw", url=url)
        session, harness = _session(agent), OpenClaw()
        fake.change_token("a-new-made-up-token")
        try:
            assert (await _checked(harness, session))[0] == "offline"
            world["secret"] = "a-new-made-up-token"
            harness.credential_changed(session)
            assert harness.state(session)[0] == "unknown", "checked again, not the answer from before"
            await _until(harness.links[session.id].ready.is_set, secs=2)
            assert await _checked(harness, session) == ("online", "")
        finally:
            await harness.leave(session)

    _run(scenario, remote=False)


@pytest.mark.parametrize("unread", ["device token", "device key"])
def test_a_keychain_that_does_not_answer_is_asked_again_and_the_shared_token_is_not_sent(world, monkeypatch, unread):
    async def scenario(fake, url):
        agent, session, harness, device = _paired_world(world, fake, url)
        try:
            assert await _checked(harness, session) == ("online", "")
            before, tries = len(fake.connects), []
            hook = "DEVICE_TOKEN" if unread == "device token" else "DEVICE"
            reads = getattr(base, hook)

            def silent(agent):
                tries.append(1)
                if len(tries) > 2:
                    return reads(agent)
                if hook == "DEVICE":
                    return None  # agents.device_key: "it can be neither read nor saved"
                raise TimeoutError("no answer in time")

            monkeypatch.setattr(base, hook, silent)
            for ws in list(fake.sockets):
                await ws.close()
            link = harness.links[session.id]
            await _until(lambda: "Keychain" in link.why)
            await _until(lambda: len(fake.connects) > before and link.ready.is_set())
            assert len(tries) >= 3 and [_sends_shared(c) for c in fake.connects[before:]] == [False]
            assert world["writes"] == [_record(world, agent)], "still kept, not replaced"
        finally:
            await harness.leave(session)

    _run(scenario)


def test_an_unreadable_device_token_is_not_an_absent_one(monkeypatch):
    from pointe import vendors

    agent = agents.Agent(name="mika", kind="openclaw", url="http://10.0.0.2:18789")

    def locked(item, timeout=5):
        raise vendors.KeyUnreadable(item, "the Keychain answered 36")

    monkeypatch.setattr(vendors, "from_store", locked)
    with pytest.raises(vendors.KeyUnreadable):
        agents.device_token(agent)
    for nothing in (None, "not json", '{"role": "operator"}'):
        monkeypatch.setattr(vendors, "from_store", lambda item, timeout=5: nothing)
        assert agents.device_token(agent) is None


def test_fewer_scopes_says_permissions_changed_never_a_bad_token(world):
    async def scenario(fake, url):
        agent, session, harness, device = _paired_world(world, fake, url)
        try:
            assert await _checked(harness, session) == ("online", "")
            narrow = fake.rotate(device, scopes=["operator.read", "operator.write"])
            world["keychain"][agent.token_item] = json.dumps({**_record(world, agent), "token": narrow})
            async with aiohttp.ClientSession() as http:
                async with http.ws_connect(url.replace("http", "ws", 1)) as ws:
                    with pytest.raises(base.NotAllowed) as refused:
                        await openclaw.hello(ws, agent, TOKEN, [], "not a gateway", keep=True)
            assert str(refused.value) == f"mika's permissions for {MACHINE} changed: ask for approval again."
            assert device in refused.value.fix and "openclaw devices" in refused.value.fix
            assert "credential" not in refused.value.fix and "token" not in str(refused.value)
            assert _record(world, agent)["token"] == narrow, "kept: the token itself is good"
        finally:
            await harness.leave(session)

    _run(scenario)


def test_after_a_scope_mismatch_every_connect_sends_the_shared_token_until_one_is_accepted(world):
    async def scenario(fake, url):
        agent, session, harness, device = _paired_world(world, fake, url)
        try:
            assert await _checked(harness, session) == ("online", "")
            narrow = fake.rotate(device, scopes=["operator.read"])
            world["keychain"][agent.token_item] = json.dumps({**_record(world, agent), "token": narrow})
            fake.paired.pop(device)  # the gateway wants a new approval for the scopes
            admit = fake._admit

            def mismatch(params, nonce, ts):
                if params["auth"]["token"] == narrow:
                    return None, {"code": "INVALID_REQUEST", "details": {"code": "AUTH_SCOPE_MISMATCH"}}, None
                return admit(params, nonce, ts)

            fake._admit = mismatch
            before = len(fake.connects)
            await _dropped(fake, harness, session)
            await _until(lambda: len(fake.connects) >= before + 4)
            assert [_sends_shared(c) for c in fake.connects[before:before + 4]] == [False, True, True, True]
            fake.approve(fake.pending[device]["requestId"])
            await _until(harness.links[session.id].ready.is_set)
            assert await _checked(harness, session) == ("online", "")
        finally:
            await harness.leave(session)

    _run(scenario)


def test_a_turn_running_when_the_shared_token_is_refused_ends_with_why(world):
    async def scenario(fake, url):
        world["agent"] = agent = agents.Agent(name="juniper", kind="openclaw", url=url)
        session, harness = _session(agent), OpenClaw()
        fake.change_token("a-new-made-up-token")
        try:
            await _checked(harness, session)
            with pytest.raises(base.AgentError, match="refused Pointe's credential"):
                await asyncio.wait_for(harness.wait(session, agent, TOKEN, {"run": "run-1"}), 2)
            assert "run-1" not in harness.waiting
        finally:
            await harness.leave(session)

    _run(scenario, remote=False)


@pytest.mark.keychain  # it calls keep_device_token and delete_secret, with every store and child process faked
def test_the_saved_record_lives_in_its_own_keychain_item(monkeypatch):
    """agents.py: pointe.agent.<name>.token, JSON; a damaged one reads as none; removing the agent deletes it too."""
    agent = agents.Agent(name="mika", kind="openclaw", url="http://10.0.0.2:18789")
    assert agent.token_item == agent.item + ".token"
    store: dict[str, str] = {}
    from pointe import keys
    from pointe import vendors

    monkeypatch.setattr(keys, "save", lambda item, value, keychain=None: store.__setitem__(item, value))
    monkeypatch.setattr(vendors, "from_store", lambda item, timeout=5: store.get(item))
    ran: list = []
    answers = {"returncode": 0}
    monkeypatch.setattr(subprocess, "run", lambda argv, *a, **k: ran.append(argv) or SimpleNamespace(**answers))
    record = {"token": "t", "role": "operator", "scopes": ["operator.read"], "url": agent.url, "device": "ab" * 32}
    assert agents.keep_device_token(agent, record) is None
    assert agents.device_token(agent) == record
    store[agent.token_item] = "not json"
    assert agents.device_token(agent) is None
    store[agent.token_item] = json.dumps({"role": "operator"})
    assert agents.device_token(agent) is None, "no token in it"
    assert agents.keep_device_token(agent, None) is None
    answers["returncode"] = 36  # a locked Keychain
    assert agents.keep_device_token(agent, None) == "the Keychain did not delete it"
    assert any(agent.token_item in argv for argv in ran)
    ran.clear()
    agents.delete_secret(agent)
    assert {argv[-1] for argv in ran} >= {agent.item, agent.device_item, agent.token_item}
