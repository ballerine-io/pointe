"""An OpenClaw agent's conversation key (pointe/harnesses/openclaw.py OpenClaw.key, docs/design/agents.md): a new agent
gets agent:<id or main>:pointe-<first 12 hex of the person id>, the id this Mac's Pointe makes once and keeps in
config.json (agents.person_id), so two people who give an agent the same name no longer share one conversation while
one person's devices can; an agent added before keeps agent:<id or main>:pointe-<its name>, and its history."""

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_fakes import TOKEN, FakeOpenClaw, serve  # noqa: E402
from pointe import agent_routes  # noqa: E402
from pointe import agents  # noqa: E402
from pointe.harnesses import agent as base  # noqa: E402
from pointe.harnesses.base import HOST  # noqa: E402
from pointe.harnesses.openclaw import OpenClaw  # noqa: E402
from pointe.harnesses.openclaw_device import new_key  # noqa: E402
from pointe.sessions import Session  # noqa: E402


def _session(agent) -> Session:
    return Session(id=agent.session_id, name=agent.name, cwd="/nonexistent", pid=0, harness="openclaw",
                   transcript=str(base.AgentHarness.mirror_path(agent.session_id)), harness_data={"agent": agent.name})


def _hub(state: Path) -> agent_routes.Agents:
    async def join(body):
        return None

    host = SimpleNamespace(state_dir=state, registry=SimpleNamespace(sessions={}), join=join, people=None,
                           vendors=lambda: [])
    hub = agent_routes.Agents(host)
    hub.harness = lambda agent: OpenClaw()
    return hub


def test_two_people_who_name_an_agent_alike_get_their_own_conversation(tmp_path, monkeypatch):
    monkeypatch.setattr(HOST, "state_dir", tmp_path)
    monkeypatch.setattr(HOST, "save_sessions", lambda: None, raising=False)
    keychain: dict = {}
    now = {"agent": None}
    monkeypatch.setattr(base, "DEVICE", lambda agent: keychain.setdefault(agent.device_item, new_key()))
    monkeypatch.setattr(base, "SECRET", lambda agent: TOKEN)
    monkeypatch.setattr(base, "CONFIG", lambda sid: now["agent"])
    monkeypatch.setattr(agents, "save_secret", lambda agent, secret: None)
    monkeypatch.setattr(agents, "delete_secret", lambda agent: keychain.clear())
    fake = FakeOpenClaw()

    async def add(state: Path) -> agents.Agent:
        hub = _hub(state)
        status, entry = await hub.add({"kind": "openclaw", "name": "mika", "url": url, "secret": TOKEN})
        assert status == 200, entry
        now["agent"] = agent = agents.Store(state).get("mika")  # as saved in agents.json
        session, harness = _session(agent), OpenClaw()
        try:
            assert await harness.send(session, "book a table")
            await asyncio.sleep(0.2)
        finally:
            await harness.leave(session)
        return agent

    async def scenario():
        nonlocal url
        runner, url = await serve(fake.app())
        try:
            for person in ("first", "second"):
                await add(tmp_path / person)
            await _hub(tmp_path / "first").remove("mika")  # a new device key, the same person
            await add(tmp_path / "first")
        finally:
            await runner.cleanup()

    url = ""
    asyncio.run(scenario())
    people = [json.loads((tmp_path / p / "config.json").read_text())["person"] for p in ("first", "second")]
    keys = [sent["sessionKey"] for sent in fake.sent]
    assert keys == [f"agent:main:pointe-{people[0][:12]}", f"agent:main:pointe-{people[1][:12]}",
                    f"agent:main:pointe-{people[0][:12]}"], keys
    assert people[0] != people[1]


def test_the_person_id_is_made_once_kept_in_the_config_and_survives_other_settings(tmp_path):
    (tmp_path / "config.json").write_text(json.dumps({"brain": "gemini"}))
    person = agents.person_id(tmp_path)
    assert len(person) == 32 and int(person, 16) >= 0
    assert agents.person_id(tmp_path) == person
    agents.save_owner(tmp_path, "The Owner")
    saved = json.loads((tmp_path / "config.json").read_text())
    assert saved == {"brain": "gemini", "person": person, "owner": "The Owner"}
    (tmp_path / "config.json").write_text(json.dumps({"person": "not hex"}))
    assert agents.person_id(tmp_path) != "not hex", "a damaged one is made again"


def test_an_agent_added_before_keeps_its_key_and_the_list_keeps_its_shape(tmp_path):
    (tmp_path / "agents.json").write_text(json.dumps({"agents": [
        {"name": "mika", "kind": "openclaw", "url": "http://127.0.0.1:1", "agent": "ops", "added": 1.0},
        {"name": "Kitchen Bot", "kind": "openclaw", "url": "http://127.0.0.1:2", "added": 2.0,
         "conversation": "pointe-0123456789ab"}]}))
    store = agents.Store(tmp_path)
    old, new = store.get("mika"), store.get("kitchen bot")
    assert OpenClaw.key(_session(old), old) == "agent:ops:pointe-mika"
    assert OpenClaw.key(_session(new), new) == "agent:main:pointe-0123456789ab"
    store.save()
    saved = {a["name"]: a for a in json.loads((tmp_path / "agents.json").read_text())["agents"]}
    assert "conversation" not in saved["mika"], "an agent from before has nothing new written for it"
    assert saved["Kitchen Bot"]["conversation"] == "pointe-0123456789ab"


def test_a_new_agent_without_a_device_key_still_gets_the_person_key(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "DEVICE", lambda agent: None)
    agent = agents.Agent(name="mika", kind="openclaw", url="http://127.0.0.1:1",
                         conversation=OpenClaw.own_conversation("0123456789abcdef0123456789abcdef"))
    assert OpenClaw.key(_session(agent), agent) == "agent:main:pointe-0123456789ab"


def _world(tmp_path, monkeypatch) -> dict:
    """One install: its Keychain (a dict) with every agent item, and the agent the harness reads."""
    monkeypatch.setattr(HOST, "state_dir", tmp_path)
    monkeypatch.setattr(HOST, "save_sessions", lambda: None, raising=False)
    box: dict = {"keychain": {}, "agent": None}
    chain = box["keychain"]
    monkeypatch.setattr(base, "DEVICE", lambda agent: chain.setdefault(agent.device_item, new_key()))
    monkeypatch.setattr(base, "SECRET", lambda agent: chain.get(agent.item))
    monkeypatch.setattr(base, "CONFIG", lambda sid: box["agent"])
    monkeypatch.setattr(agents, "save_secret", lambda agent, secret: chain.__setitem__(agent.item, secret))
    monkeypatch.setattr(agents, "delete_secret", lambda agent: [chain.pop(i, None) for i in (
        agent.item, agent.device_item, agent.token_item)])
    return box


def _body(url, secret=TOKEN, **more) -> dict:
    return {"kind": "openclaw", "name": "mika", "url": url, "secret": secret, **more}


def test_entering_the_token_again_replaces_only_the_token_and_connects_at_once(tmp_path, monkeypatch):
    box, fake = _world(tmp_path, monkeypatch), FakeOpenClaw()

    async def scenario():
        runner, url = await serve(fake.app())
        hub, harness = _hub(tmp_path), OpenClaw()
        hub.harness = lambda agent: harness
        try:
            assert (await hub.add(_body(url, agent="ops")))[0] == 200
            box["agent"] = agent = hub.store.get("mika")
            agent.profile = {"length": "brief"}
            hub.store.put(agent)
            before = (tmp_path / "agents.json").read_text()
            key = box["keychain"][agent.device_item]
            hub.host.registry.sessions[agent.session_id] = session = _session(agent)
            assert await harness.health(session, agent) == ""
            fake.change_token("a-new-made-up-token")
            for ws in list(fake.sockets):
                await ws.close()
            while not harness.links[session.id].halted:
                await asyncio.sleep(0.02)

            status, said = await hub.add(_body(url, "still-wrong-token", agent="ops"))
            assert status == 409 and said == "Not changed: The gateway refused that token or password."
            assert box["keychain"][agent.item] == TOKEN, "a refused one replaces nothing"
            for other in (_body("http://127.0.0.1:1", "a-new-made-up-token"), _body(url, "a-new-made-up-token", agent="else")):
                status, said = await hub.add(other)
                assert status == 409 and said.startswith("An agent is already called mika."), said
                assert "same address" in said, "it says how to give it a new token"

            status, said = await hub.add(_body(url + "/", "a-new-made-up-token"))  # the agent id may be left out
            assert status == 200 and said["token_replaced"] is True and said["name"] == "mika", said
            assert box["keychain"][agent.item] == "a-new-made-up-token"
            assert box["keychain"][agent.device_item] == key, "the same device: its approval stands"
            assert (tmp_path / "agents.json").read_text() == before, "its conversation, profile and id stay"
            await asyncio.wait_for(harness.links[session.id].ready.wait(), 2)
        finally:
            await harness.leave(_session(hub.store.get("mika")))
            await runner.cleanup()

    asyncio.run(scenario())


def test_an_agent_removed_and_added_again_keeps_its_conversation(tmp_path, monkeypatch):
    _world(tmp_path, monkeypatch)
    fake, other = FakeOpenClaw(), FakeOpenClaw()

    async def scenario():
        runner, url = await serve(fake.app())
        runner2, url2 = await serve(other.app())
        (tmp_path / "agents.json").write_text(json.dumps({"agents": [
            {"name": "mika", "kind": "openclaw", "url": url, "added": 1.0},
            {"name": "juniper", "kind": "openclaw", "url": url, "added": 2.0, "conversation": "pointe-0123456789ab"}]}))
        try:
            for name, kept in (("mika", "agent:main:pointe-mika"), ("juniper", "agent:main:pointe-0123456789ab")):
                await _hub(tmp_path).remove(name)
                hub = _hub(tmp_path)  # read again from the file: a restart between the two
                assert hub.store.get(name) is None
                assert (await hub.add({**_body(url + "/"), "name": name.capitalize()}))[0] == 200
                agent = agents.Store(tmp_path).get(name)
                assert OpenClaw.key(_session(agent), agent) == kept
            await _hub(tmp_path).remove("mika")
            assert (await _hub(tmp_path).add(_body(url2)))[0] == 200
            moved = agents.Store(tmp_path).get("mika")
            assert moved.conversation == f"pointe-{agents.person_id(tmp_path)[:12]}", "another address is another agent"
        finally:
            await runner.cleanup()
            await runner2.cleanup()

    asyncio.run(scenario())
