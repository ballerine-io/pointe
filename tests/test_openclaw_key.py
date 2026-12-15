"""An OpenClaw agent's conversation key (pointe/harnesses/openclaw.py OpenClaw.key, docs/design/agents.md): a new agent
gets agent:<id or main>:pointe-<first 12 hex of its device id>, so two installs that give an agent the same name no
longer share one conversation; an agent added before keeps agent:<id or main>:pointe-<its name>, and its history."""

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
from pointe.harnesses.openclaw_device import Identity, new_key  # noqa: E402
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


def test_two_installs_that_name_an_agent_alike_get_their_own_conversation(tmp_path, monkeypatch):
    monkeypatch.setattr(HOST, "state_dir", tmp_path)
    monkeypatch.setattr(HOST, "save_sessions", lambda: None, raising=False)
    keychains: list[dict] = [{}, {}]  # each install's own Keychain
    now = {"install": 0, "agent": None}
    monkeypatch.setattr(base, "DEVICE", lambda agent: keychains[now["install"]].setdefault(agent.device_item, new_key()))
    monkeypatch.setattr(base, "SECRET", lambda agent: TOKEN)
    monkeypatch.setattr(base, "CONFIG", lambda sid: now["agent"])
    monkeypatch.setattr(agents, "save_secret", lambda agent, secret: None)
    fake = FakeOpenClaw()

    async def scenario():
        runner, url = await serve(fake.app())
        try:
            for install in (0, 1):
                now["install"] = install
                state = tmp_path / f"install-{install}"
                status, entry = await _hub(state).add({"kind": "openclaw", "name": "mika", "url": url, "secret": TOKEN})
                assert status == 200, entry
                now["agent"] = agent = agents.Store(state).get("mika")  # as saved in agents.json
                device = Identity(keychains[install][agent.device_item]).device_id
                assert agent.conversation == f"pointe-{device[:12]}"
                session, harness = _session(agent), OpenClaw()
                try:
                    assert await harness.send(session, "book a table")
                    await asyncio.sleep(0.2)
                finally:
                    await harness.leave(session)
        finally:
            await runner.cleanup()
        keys = [sent["sessionKey"] for sent in fake.sent]
        devices = [Identity(next(iter(k.values()))).device_id for k in keychains]
        assert keys == [f"agent:main:pointe-{d[:12]}" for d in devices] and keys[0] != keys[1], keys

    asyncio.run(scenario())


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


def test_without_a_device_key_a_new_agent_keeps_the_name_key(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "DEVICE", lambda agent: None)
    agent = agents.Agent(name="mika", kind="openclaw", url="http://127.0.0.1:1")
    assert OpenClaw.own_conversation(agent) == ""
    assert OpenClaw.key(_session(agent), agent) == "agent:main:pointe-mika"
