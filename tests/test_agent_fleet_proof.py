"""An agent in a cluster, reached by the real daemon through a real connector (pointe/connector.py) that only dialled out:
the hub is tests/join_hub.py, the agent an OpenAI-style stand-in (tests/agent_fakes.py) on an address only the connector
is told, and the agent is added to the voice as fleet://prod/ace, as `pointe add fleet` says to.

Adding an agent checks it (a real request) before it saves the credential, and this hub has no keychain: so "the
credential could not be saved" is the proof that the daemon's own adapter reached the agent through the connector,
and an offline answer the proof that it did not.
"""

import asyncio
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from aiohttp import web

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "tests"), str(ROOT)]
import agent_fakes  # noqa: E402
from pointe import nodelink  # noqa: E402
from pointe import relay_server  # noqa: E402
from test_door_proof import DoorBox, start_hub  # noqa: E402
from test_integration_join import local, until  # noqa: E402

pytestmark = pytest.mark.slow  # a real daemon and a real connector


class CountedOpenAI(agent_fakes.FakeOpenAI):
    def __init__(self):
        super().__init__()
        self.model_reads = 0

    async def models(self, request):
        self.model_reads += 1
        return await super().models(request)


def add_agent(box, token) -> tuple[int, str]:
    import urllib.error
    import urllib.request

    request = urllib.request.Request(f"http://127.0.0.1:{box.hub_port}/voice/agents", method="POST",
                                     data=json.dumps({"kind": "openai", "name": "ace", "url": "fleet://prod/ace",
                                                      "secret": agent_fakes.TOKEN}).encode(),
                                     headers={"Authorization": f"Bearer {token}", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as reply:
            return reply.status, reply.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_the_daemon_reaches_an_agent_in_a_cluster_only_through_its_connector():
    box = DoorBox(Path(tempfile.mkdtemp(prefix="pointe-fleet-")))
    try:
        asyncio.run(proof(box))
    except BaseException:
        print("---- hub.log\n" + box.log("hub.log") + "\n---- connector.log\n" + box.log("connector.log"))
        raise
    finally:
        box.stop()
        shutil.rmtree(box.root, ignore_errors=True)


async def proof(box: DoorBox) -> None:
    (box.hub).mkdir(exist_ok=True)
    (box.hub / "prefs.json").write_text(json.dumps({"agents.on": True}))
    agent = CountedOpenAI()
    runner, url = await agent_fakes.serve(agent.app())
    try:
        token = await start_hub(box)
        made = await asyncio.to_thread(local, box.hub_port, "/voice/fleets", token,
                                       {"add": "prod", "targets": [f"ace={url.removeprefix('http://')}"]})
        fp = relay_server.cert_fingerprint(box.hub / "tls" / "cert.pem")
        targets = box.root / "targets"
        targets.write_text(f"ace={url.removeprefix('http://')}\n")
        env = {**box.env(box.root / "c", 0), "POINTE_JOIN": nodelink.fleet_line("127.0.0.1", box.tls_port, fp, made["token"], []),
               "POINTE_TARGETS": str(targets), "POINTE_NAME": "pod-a", "POINTE_ALIVE_FILE": str(box.root / "alive")}
        connector = subprocess.Popen([sys.executable, "-I", str(ROOT / "pointe" / "connector.py"), "serve"], env=env,
                                     stdin=subprocess.DEVNULL, stdout=(box.root / "connector.log").open("w"),
                                     stderr=subprocess.STDOUT)
        box.procs.append(connector)
        await until("the connector is linked", lambda: any(
            i["online"] for f in local(box.hub_port, "/voice/fleets", token)["fleets"] for i in f["instances"]), 60)
        alive = subprocess.run([sys.executable, "-I", str(ROOT / "pointe" / "connector.py"), "alive"], env=env, timeout=30)
        assert alive.returncode == 0, "its liveness probe passes while it is linked"
        assert "prod: a new connector joined, pod-a" in json.dumps(local(box.hub_port, "/voice/fleets", token)["notices"])

        status, said = await asyncio.to_thread(add_agent, box, token)
        assert status == 409 and "credential could not be saved" in said, said
        assert agent.model_reads >= 1, "the daemon's check reached the agent, through the connector"

        connector.terminate()
        connector.wait(10)
        await until("the hub sees the connector go", lambda: not any(
            i["online"] for f in local(box.hub_port, "/voice/fleets", token)["fleets"] for i in f["instances"]), 30)
        reads = agent.model_reads
        status, said = await asyncio.to_thread(add_agent, box, token)
        assert status == 409 and "credential could not be saved" not in said, said
        assert agent.model_reads == reads, "with no connector, nothing reaches the cluster"
    finally:
        await runner.cleanup()
