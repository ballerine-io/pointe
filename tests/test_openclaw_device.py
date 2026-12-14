"""OpenClaw device identity (pointe/harnesses/openclaw_device.py): the signature against a vector made by OpenClaw's own
shipped code, and the harness against a fake gateway that enforces OpenClaw's rule for a connection that is not direct
loopback: no identity, no scopes; an identity not yet approved, NOT_PAIRED with a request id; approved, its scopes."""

import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe import agents  # noqa: E402
from pointe.harnesses import openclaw as openclaw  # noqa: E402
from agent_fakes import TOKEN, FakeOpenClaw, serve, verify_device  # noqa: E402
from pointe.harnesses import agent as base  # noqa: E402
from pointe.harnesses.base import HOST  # noqa: E402
from pointe.harnesses.openclaw import MACHINE, OpenClaw  # noqa: E402
from pointe.harnesses.openclaw_device import Identity, new_key, payload  # noqa: E402
from pointe.sessions import Session  # noqa: E402

# Made with OpenClaw 2026.11.10's shipped functions (ghcr.io/openclaw/openclaw@sha256:230afbdd…, dist/device-auth,
# ed25519-signature, device-identity: buildDeviceAuthPayloadV3, signEd25519Payload, deriveDeviceIdFromPublicKey,
# verifyDeviceSignature -> true) from RFC 8032's first test key, with this file's made-up token and nonce. 2026.9.36
# ships the same functions. Ed25519 signatures are deterministic, so the signature must match byte for byte.
VECTOR = {
    "seed": "nWGxne_9WmC6hEr0kuwsxERJxWl7MmkZcDusAxyuf2A",  # 9d61b19d…7f60, RFC 8032 7.1 TEST 1
    "publicKey": "11qYAYKxCrfVS_7TyWQHOg7hcvPapiMlrwIaaPcHURo",
    "deviceId": "21fe31dfa154a261626bf854046fd2271b7bed4b6abe45aa58877ef47f9721b9",
    "payload": "v3|21fe31dfa154a261626bf854046fd2271b7bed4b6abe45aa58877ef47f9721b9|gateway-client|backend|operator|"
               "operator.admin,operator.approvals,operator.read,operator.write|1795734223229|made-up-agent-token|"
               "made-up-nonce|pointe|",
    "signature": "d1g1qCdawmAIYJKqOQdaMaGEWPBlkObnZKKeJbe7QqiVoSAFbdj7WXEt45D1vJhPIMun_knZjN2zzTvX3F1HBA",
}


def test_the_signature_is_the_one_openclaws_own_code_makes():
    me = Identity(VECTOR["seed"])
    assert (me.public_key, me.device_id) == (VECTOR["publicKey"], VECTOR["deviceId"])
    client = {**openclaw.CLIENT, "platform": "Pointe"}  # the gateway lowercases platform before it checks
    signed = payload(device_id=me.device_id, client=client, role="operator", scopes=openclaw.SCOPES,
                     token="made-up-agent-token", nonce="made-up-nonce", signed_at=1795734223229)
    assert signed == VECTOR["payload"]
    assert me.sign(signed) == VECTOR["signature"]


def test_the_fake_gateway_checks_the_signature_as_openclaw_does():
    me = Identity(new_key())
    params = {"client": openclaw.CLIENT, "role": "operator", "scopes": openclaw.SCOPES, "auth": {"token": TOKEN}}
    device = me.block(client=openclaw.CLIENT, role="operator", scopes=openclaw.SCOPES, token=TOKEN, nonce="n1",
                      signed_at=7)
    assert verify_device(device, params, "n1", 7)
    assert not verify_device(device, params, "n2", 7), "another challenge's nonce"
    assert not verify_device(device, {**params, "scopes": ["operator.read"]}, "n1", 7), "scopes are signed"
    assert not verify_device(device, {**params, "auth": {"token": "other"}}, "n1", 7), "the token is signed"
    assert not verify_device({**device, "id": "0" * 64}, params, "n1", 7), "the id is the key's fingerprint"
    with pytest.raises(ValueError):
        Identity("c2hvcnQ")


@pytest.fixture
def world(tmp_path, monkeypatch):
    """One OpenClaw agent; its device key in a dict standing for the Keychain (`made` counts keys made)."""
    monkeypatch.setattr(HOST, "state_dir", tmp_path)
    monkeypatch.setattr(HOST, "hold_permission", None)
    monkeypatch.setattr(HOST, "save_sessions", lambda: None, raising=False)
    monkeypatch.setattr(HOST, "refresh_notes", None, raising=False)
    monkeypatch.setattr(openclaw.Link, "BACKOFF", (0.05, 0.2))
    box = {"agent": None, "keychain": {}, "made": 0, "device": True}

    def device(agent):
        if not box["device"]:
            return None
        if agent.device_item not in box["keychain"]:
            box["made"] += 1
            box["keychain"][agent.device_item] = new_key()
        return box["keychain"][agent.device_item]

    monkeypatch.setattr(base, "CONFIG", lambda sid: box["agent"] if box["agent"] and box["agent"].session_id == sid else None)
    monkeypatch.setattr(base, "SECRET", lambda agent: TOKEN)
    monkeypatch.setattr(base, "DEVICE", device)
    return box


def _session(agent) -> Session:
    return Session(id=agent.session_id, name=agent.name, cwd="/nonexistent", pid=0, harness="openclaw",
                   transcript=str(base.AgentHarness.mirror_path(agent.session_id)), harness_data={"agent": agent.name})


def _replies(session) -> list[str]:
    path = base.AgentHarness.mirror_path(session.id)
    lines = path.read_text().splitlines() if path.exists() else []
    return [base._final_text(line) for line in lines if json.loads(line).get("pointeAgentReply")]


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


def test_off_loopback_without_a_device_identity_is_blocked_and_sends_nothing(world):
    """What mika did before: the gateway took the token and granted []; `pointe agents` said "online" and every send
    came back FORBIDDEN. Now: "blocked" with why, and the voice's one line without a FORBIDDEN round trip."""
    fake = FakeOpenClaw(remote=True)
    world["device"] = False

    async def scenario():
        runner, url = await serve(fake.app())
        world["agent"] = agent = agents.Agent(name="mika", kind="openclaw", url=url)
        session, harness = _session(agent), OpenClaw()
        try:
            state, why = await _checked(harness, session)
            assert state == "blocked" and "Keychain" in why, (state, why)
            assert await harness.send(session, "reply with one word") is False
            assert session.turned_down["line"] == "Not sent. mika's gateway gives Pointe no permission to send."
            assert harness.state(session)[0] == "blocked"
        finally:
            await harness.leave(session)
            await runner.cleanup()
        assert fake.sent == [], "never sent into a FORBIDDEN"
        assert "device" not in fake.connects[0]

    asyncio.run(scenario())


def test_a_new_device_waits_for_approval_then_sends(world):
    fake = FakeOpenClaw(remote=True)

    async def scenario():
        runner, url = await serve(fake.app())
        world["agent"] = agent = agents.Agent(name="mika", kind="openclaw", url=url)
        session, harness = _session(agent), OpenClaw()
        try:
            state, why = await _checked(harness, session)
            (device, request), = [(d, r["requestId"]) for d, r in fake.pending.items()]
            assert state == "blocked", (state, why)
            assert f"openclaw devices approve {request}" in why and device in why, why
            assert why.startswith(f"mika's gateway has not approved {MACHINE} yet.")
            assert await harness.send(session, "reply with one word") is False
            assert session.turned_down["line"] == f"Not sent. mika needs {MACHINE} approved on its server."
            await asyncio.sleep(0.3)  # it keeps asking while it waits: one request, not one per connect
            assert [r["requestId"] for r in fake.pending.values()] == [request]
            assert fake.pending[device]["scopes"] == openclaw.SCOPES

            fake.approve(request)
            await _until(lambda: harness.links[session.id].ready.is_set())
            assert await _checked(harness, session) == ("online", "")
            assert await harness.send(session, "reply with one word")
            await _until(lambda: _replies(session))
        finally:
            await harness.leave(session)
            await runner.cleanup()
        assert _replies(session) == [fake.answer]
        assert world["made"] == 1 and {c["device"]["id"] for c in fake.connects} == {device}, "one key, made once"
        assert all("deviceToken" not in json.dumps(c) for c in fake.connects)

    asyncio.run(scenario())


def test_on_the_gateways_own_loopback_the_device_changes_nothing(world):
    fake = FakeOpenClaw()

    async def scenario():
        runner, url = await serve(fake.app())
        world["agent"] = agent = agents.Agent(name="juniper", kind="openclaw", url=url)
        session, harness = _session(agent), OpenClaw()
        try:
            assert await _checked(harness, session) == ("online", "")
            assert await harness.send(session, "book a table")
            await _until(lambda: _replies(session))
        finally:
            await harness.leave(session)
            await runner.cleanup()
        assert fake.connects[0]["device"]["id"] == Identity(world["keychain"][agent.device_item]).device_id

    asyncio.run(scenario())


def test_adding_says_what_to_approve_and_a_wrong_token_is_still_refused(world):
    fake = FakeOpenClaw(remote=True)

    async def scenario():
        runner, url = await serve(fake.app())
        agent = agents.Agent(name="mika", kind="openclaw", url=url)
        try:
            needs = await OpenClaw().check(agent, TOKEN)
            (request,) = [r["requestId"] for r in fake.pending.values()]
            assert f"openclaw devices approve {request}" in needs
            with pytest.raises(base.AgentError, match="refused that token"):
                await OpenClaw().check(agent, "wrong-token")
            fake.approve(request)
            assert await OpenClaw().check(agent, TOKEN) is None
        finally:
            await runner.cleanup()

    asyncio.run(scenario())


def test_the_device_key_is_made_once_and_never_replaced_while_the_keychain_is_unsure(monkeypatch):
    from pointe import keys
    from pointe import vendors

    store: dict[str, str] = {}
    answers = {"absent": True}
    monkeypatch.setattr(vendors, "from_store", lambda item, **_: store.get(item))
    monkeypatch.setattr(agents, "_absent", lambda item: answers["absent"])
    monkeypatch.setattr(keys, "save", lambda item, value: store.__setitem__(item, value))
    agent = agents.Agent(name="mika", kind="openclaw", url="http://127.0.0.1:28789")

    answers["absent"] = False  # locked, timed out: maybe there
    assert agents.device_key(agent) is None and store == {}
    answers["absent"] = True
    made = agents.device_key(agent)
    assert store == {agent.device_item: made} and Identity(made).device_id
    assert agents.device_key(agent) == made, "read back, not made again"


def test_pointe_agents_says_connected_not_allowed_to_send(monkeypatch, capsys):
    from pointe import hub_nodes

    listed = {"enabled": True, "agents": [{"name": "mika", "title": "OpenClaw", "url": "http://127.0.0.1:28789",
                                           "state": "blocked", "why": "On the server mika runs on, run: openclaw devices approve r1"}]}
    monkeypatch.setattr(hub_nodes, "_daemon", lambda *a, **k: listed)
    agents.main(["list"])
    out = capsys.readouterr().out
    assert "mika  OpenClaw  http://127.0.0.1:28789  connected, not allowed to send: " in out
    assert "openclaw devices approve r1" in out and "online" not in out
