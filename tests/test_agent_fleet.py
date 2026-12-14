"""Agent fleets (pointe/agent_fleet.py) and their connector (pointe/connector.py), with a fake cluster: agent Services are
TCP servers on loopback, the hub is agent_fleet.py's routes on a TLS listener of this test's own, and the connector is the
real one. The manifest `pointe add fleet` writes is checked against a schema of the Kubernetes fields it uses."""

import asyncio
import json
import os
import socket
import ssl
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT), str(ROOT / "tests")]
from pointe import connector as connector_module  # noqa: E402
from pointe import agent_fleet as fleet  # noqa: E402
from pointe import nodelink  # noqa: E402
from pointe import relay_server  # noqa: E402

TARGETS = ["ace=openclaw-ace.agents.svc.cluster.local:18789", "hermes=hermes.agents.svc.cluster.local:8642"]


@pytest.fixture(autouse=True)
def alive_file(tmp_path, monkeypatch):
    """Each test's connector keeps its liveness file in the test's own folder, never /tmp's shared one."""
    monkeypatch.setattr(connector_module, "ALIVE", tmp_path / "alive")


class Clock:
    def __init__(self, now=1_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


# ---------- the registry and enrolment ----------

def test_a_fleet_keeps_only_its_tokens_hash_and_a_loopback_port_per_target(tmp_path):
    fleets = fleet.Fleets(tmp_path)
    token = fleets.add("prod", fleet.parse_targets(TARGETS))
    text = (tmp_path / "fleets.json").read_text()
    assert token not in text and oct((tmp_path / "fleets.json").stat().st_mode)[-3:] == "600"
    ports = [t["local"] for t in fleets.fleets["prod"]["targets"].values()]
    assert len(set(ports)) == 2 and all(1024 < p < 65536 for p in ports)
    with pytest.raises(ValueError, match="exists"):
        fleets.add("prod", fleet.parse_targets(TARGETS))
    for bad in ("Prod", "-x", "a" * 40, ""):
        with pytest.raises(ValueError):
            fleets.add(bad, fleet.parse_targets(TARGETS))


@pytest.mark.parametrize("bad", [["ace"], ["ace=host"], ["ace=host:0"], ["ace=host:99999"], ["Ace=host:1"],
                                 ["ace=h:1", "ace=h:2"], [], ["a=b c:1"]])
def test_a_target_list_is_refused_whole_when_one_is_wrong(bad):
    with pytest.raises(ValueError):
        fleet.parse_targets(bad)


def test_each_pod_enrols_with_the_shared_token_and_gets_a_key_of_its_own_up_to_the_limit(tmp_path):
    clock = Clock()
    fleets = fleet.Fleets(tmp_path, clock)
    token = fleets.add("prod", fleet.parse_targets(TARGETS))
    keys = []
    for n in range(fleet.MAX_INSTANCES):
        status, got = fleets.enroll({"token": token, "name": f"pod-{n}"}, "10.0.3.7", live=set())
        assert status == 200 and got["fleet"] == "prod"
        keys.append(got["key"])
    assert len(set(keys)) == fleet.MAX_INSTANCES
    linked = set(fleets.instances)
    status, why = fleets.enroll({"token": token, "name": "pod-extra"}, "10.0.3.7", live=linked)
    assert status == 429 and "linked" in why, "with every instance linked, a fifth waits: not refused as revoked"
    clock.now += 1
    fleets.seen(sorted(linked)[1])
    status, got = fleets.enroll({"token": token, "name": "pod-replacement"}, "10.0.3.7", live=set())
    assert status == 200 and len([i for i in fleets.instances.values() if i["fleet"] == "prod"]) == fleet.MAX_INSTANCES
    assert sorted(linked)[1] in fleets.instances, "the unlinked one seen longest ago made room, not this one"
    assert "prod: a new connector joined, pod-0, from 10.0.3.7" in fleets.notices
    assert fleets.enroll({"token": "ab" * 32, "name": "x"}, "", set())[0] == 403
    assert fleets.enroll({"token": "not hex", "name": "x"}, "", set())[0] == 403


def test_a_name_in_use_by_a_live_instance_is_refused_and_no_instance_is_ever_replaced_by_its_name(tmp_path):
    fleets = fleet.Fleets(tmp_path)
    token = fleets.add("prod", fleet.parse_targets(TARGETS))
    _, first = fleets.enroll({"token": token, "name": "pod-a"}, "", set())
    assert fleets.enroll({"token": token, "name": "pod-a"}, "", live={first["id"]})[0] == 409
    status, again = fleets.enroll({"token": token, "name": "pod-a"}, "", live=set())
    assert status == 200 and {first["id"], again["id"]} <= set(fleets.instances), "the first keeps its key: it ages out"


def test_rotate_ends_the_old_token_and_every_instance_and_dead_instances_go_after_a_day(tmp_path):
    clock = Clock()
    fleets = fleet.Fleets(tmp_path, clock)
    token = fleets.add("prod", fleet.parse_targets(TARGETS))
    _, one = fleets.enroll({"token": token, "name": "pod-a"}, "", set())
    clock.now += fleet.UNSEEN_SECS + 1
    _, two = fleets.enroll({"token": token, "name": "pod-b"}, "", set())
    assert fleets.prune(live=set()) == [one["id"]] and two["id"] in fleets.instances
    new = fleets.rotate("prod")
    assert fleets.instances == {} and fleets.enroll({"token": token, "name": "x"}, "", set())[0] == 403
    assert fleets.enroll({"token": new, "name": "x"}, "", set())[0] == 200


def test_a_fleet_address_resolves_to_its_targets_loopback_port_and_an_unknown_one_is_refused(tmp_path):
    fleets = fleet.Fleets(tmp_path)
    fleets.add("prod", fleet.parse_targets(TARGETS))
    port = fleets.target_port("prod", "ace")
    assert fleet.resolve("fleet://prod/ace", tmp_path) == f"http://127.0.0.1:{port}"
    assert fleet.resolve("fleet://prod/ace/v1/chat", tmp_path) == f"http://127.0.0.1:{port}/v1/chat"
    assert fleet.resolve("https://agent.example.com", tmp_path) == "https://agent.example.com"
    with pytest.raises(ValueError):
        fleet.resolve("fleet://prod/nope", tmp_path)


def test_a_fleet_line_round_trips_and_a_damaged_one_is_refused():
    line = nodelink.fleet_line("hub.example.net", 443, "ab" * 32, "cd" * 32,
                               [{"kind": "relay", "host": "relay.example.net", "port": 443, "fp": "ef" * 32}])
    got = nodelink.parse_fleet_line(line)
    assert got["token"] == "cd" * 32 and got["routes"][0]["kind"] == "relay"
    for bad in (line.replace("t=", "t=zz"), line.replace("pointe://fleet", "pointe://hub"), "pointe://fleet?v=1"):
        with pytest.raises(ValueError):
            nodelink.parse_fleet_line(bad)


# ---------- the manifest, against a schema ----------

S = {"type": "string"}
LABELS = {"type": "object", "required": ["app"]}
META = {"type": "object", "required": ["name", "namespace", "labels"], "properties": {"name": S, "namespace": S, "labels": LABELS}}
SECURE = {"type": "object", "required": ["allowPrivilegeEscalation", "readOnlyRootFilesystem", "capabilities"],
          "properties": {"allowPrivilegeEscalation": {"const": False}, "readOnlyRootFilesystem": {"const": True},
                         "capabilities": {"type": "object", "required": ["drop"], "properties": {"drop": {"const": ["ALL"]}}}}}
CONTAINER = {"type": "object", "required": ["name", "image", "securityContext", "volumeMounts", "livenessProbe", "envFrom"],
             "forbid": ["ports"], "properties": {"name": S, "image": S, "securityContext": SECURE}}
POD = {"type": "object", "required": ["automountServiceAccountToken", "securityContext", "containers", "volumes"],
       "forbid": ["hostNetwork", "hostPID", "serviceAccountName"],
       "properties": {"automountServiceAccountToken": {"const": False},
                      "securityContext": {"type": "object", "required": ["runAsNonRoot", "seccompProfile"],
                                          "properties": {"runAsNonRoot": {"const": True}}},
                      "containers": {"type": "array", "items": CONTAINER, "minItems": 1, "maxItems": 1}}}
SCHEMAS = {
    ("v1", "Secret"): {"type": "object", "required": ["metadata", "stringData"], "forbid": ["data"],
                       "properties": {"metadata": META, "stringData": {"type": "object", "required": ["POINTE_JOIN"]}}},
    ("v1", "ConfigMap"): {"type": "object", "required": ["metadata", "data"],
                          "properties": {"metadata": META, "data": {"type": "object", "required": ["targets"]}}},
    ("apps/v1", "Deployment"): {"type": "object", "required": ["metadata", "spec"], "properties": {
        "metadata": META, "spec": {"type": "object", "required": ["replicas", "selector", "template"], "properties": {
            "replicas": {"const": 1}, "selector": {"type": "object", "required": ["matchLabels"]},
            "template": {"type": "object", "required": ["metadata", "spec"], "properties": {"spec": POD}}}}}},
    ("networking.k8s.io/v1", "NetworkPolicy"): {"type": "object", "required": ["metadata", "spec"], "properties": {
        "metadata": META, "spec": {"type": "object", "required": ["podSelector", "policyTypes", "ingress", "egress"],
                                   "properties": {"policyTypes": {"const": ["Ingress", "Egress"]}, "ingress": {"const": []},
                                                  "egress": {"type": "array", "minItems": 1}}}}},
}


def check(value, schema, where="$") -> list[str]:
    """The JSON Schema keywords these schemas use (type, required, properties, items, const, min/maxItems), and forbid:
    keys that must not be there."""
    out = []
    kind = schema.get("type")
    py = {"object": dict, "array": list, "string": str}.get(kind)
    if py and not isinstance(value, py):
        return [f"{where}: not a {kind}"]
    if "const" in schema and value != schema["const"]:
        out.append(f"{where}: {value!r} is not {schema['const']!r}")
    if isinstance(value, dict):
        out += [f"{where}.{k}: missing" for k in schema.get("required", []) if k not in value]
        out += [f"{where}.{k}: must not be set" for k in schema.get("forbid", []) if k in value]
        for k, sub in schema.get("properties", {}).items():
            if k in value:
                out += check(value[k], sub, f"{where}.{k}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", 1 << 30):
            out.append(f"{where}: {len(value)} items")
        if "items" in schema:
            for i, item in enumerate(value):
                out += check(item, schema["items"], f"{where}[{i}]")
    return out


def test_check_finds_what_it_is_asked_to():  # the schema check itself goes red where it should
    assert check({"spec": {"hostNetwork": True}}, {"type": "object", "properties": {"spec": {"forbid": ["hostNetwork"]}}})
    assert check({"a": 1}, {"required": ["b"]}) and check([1, 2], {"type": "array", "maxItems": 1})


def manifest_docs(proxy="", namespace="agents"):
    targets = fleet.parse_targets(TARGETS)
    line = nodelink.fleet_line("hub.example.net", 443, "ab" * 32, "cd" * 32, [])
    text = fleet.manifest("prod", line, targets, namespace=namespace, image="registry.example/pointe-connector:1", proxy=proxy)
    return text, list(yaml.safe_load_all(text))


def test_with_no_image_given_the_manifest_names_this_releases_tag_never_a_moving_one():
    from pointe import skew

    line = nodelink.fleet_line("hub.example.net", 443, "ab" * 32, "cd" * 32, [])
    deployment = list(yaml.safe_load_all(fleet.manifest("prod", line, fleet.parse_targets(TARGETS))))[2]
    image = deployment["spec"]["template"]["spec"]["containers"][0]["image"]
    assert image == f"pointe-connector:{skew.version()}" and not image.endswith(":latest")


@pytest.mark.parametrize("proxy", ["", "http://proxy.example.com:3128"])
def test_the_manifest_is_one_connector_deployment_outbound_only_and_passes_the_schema(proxy):
    text, docs = manifest_docs(proxy)
    assert [(d["apiVersion"], d["kind"]) for d in docs] == list(SCHEMAS)
    for doc in docs:
        assert check(doc, SCHEMAS[(doc["apiVersion"], doc["kind"])]) == [], doc["kind"]
    secret, config, deployment, policy = docs
    assert nodelink.parse_fleet_line(secret["stringData"]["POINTE_JOIN"])["token"] == "cd" * 32
    assert fleet.parse_targets(config["data"]["targets"].splitlines()) == fleet.parse_targets(TARGETS)
    pod = deployment["spec"]["template"]
    assert deployment["spec"]["selector"]["matchLabels"] == pod["metadata"]["labels"] == policy["spec"]["podSelector"]["matchLabels"]
    env = {e["name"]: e["value"] for e in pod["spec"]["containers"][0]["env"]}
    assert env.get("HTTPS_PROXY") == (proxy or None)
    ports = {p["port"] for rule in policy["spec"]["egress"] for p in rule["ports"]}
    assert {18789, 8642, 53} <= ports and (3128 in ports if proxy else 443 in ports)
    assert "Ingress" in policy["spec"]["policyTypes"] and policy["spec"]["ingress"] == []
    assert "kind: Service\n" not in text and "Ingress\n" not in text.replace('"Ingress"', ""), "nothing listens"


# ---------- a connector against a hub ----------

def run(coro, secs=40):
    return asyncio.run(asyncio.wait_for(coro, secs))


async def until(what, probe, timeout=10.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        if probe():
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"timed out: {what}")


class Agent:
    """An agent's Service in the fake cluster: echoes with a prefix of its name, and counts its connections."""

    def __init__(self, name):
        self.name, self.connections, self.port = name, 0, 0  # connections that sent something: not health checks

    async def start(self):
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def _serve(self, reader, writer):
        counted = False
        try:
            while data := await reader.read(65536):
                if not counted:
                    self.connections, counted = self.connections + 1, True
                writer.write(self.name.encode() + b":" + data)
                await writer.drain()
        except ConnectionError:
            pass
        finally:
            writer.close()


class Hub:
    """agent_fleet.py's routes on a TLS listener of their own: the hub, for the connector."""

    def __init__(self, state: Path):
        self.state = state
        cert, key = state / "cert.pem", state / "key.pem"
        relay_server.make_certificate(cert, key, "pointe")
        self.fp, self.cert, self.key = relay_server.cert_fingerprint(cert), cert, key
        self.fleets = fleet.FleetHub(state, lambda: "1" * 16)

    async def start(self):
        import uvicorn
        from fastapi import FastAPI

        from pointe.listener import ClosedOnce

        app = FastAPI()
        fleet.install(app, self.fleets)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="warning", ws=ClosedOnce,
                                                    ssl_certfile=str(self.cert), ssl_keyfile=str(self.key)))
        self.task = asyncio.create_task(self.server.serve())
        await until("the hub listens", lambda: self.server.started)
        return self

    async def stop(self):
        self.server.should_exit = True
        await asyncio.wait_for(self.task, 10)

    def line(self, token):
        return nodelink.fleet_line("127.0.0.1", self.port, self.fp, token, [])


async def cluster(tmp_path, *names, connectors=1, targets=None):
    agents = {n: await Agent(n).start() for n in names}
    hub = await Hub(tmp_path).start()
    listed = targets or {n: ("127.0.0.1", a.port) for n, a in agents.items()}
    token = hub.fleets.fleets.add("prod", fleet.parse_targets([f"{n}=127.0.0.1:{a.port}" for n, a in agents.items()]))
    await hub.fleets.listen()
    conns = []
    for i in range(connectors):
        c = connector_module.Connector(hub.line(token), dict(listed), f"pod-{i}", backoff=lambda a: 0.05)
        c.task = asyncio.create_task(c.run())
        conns.append(c)
        await asyncio.wait_for(c.linked.wait(), 10)
    return hub, agents, conns, token


async def teardown(hub, conns):
    for c in conns:
        c.task.cancel()
    await asyncio.gather(*[c.task for c in conns], return_exceptions=True)
    await hub.stop()


async def through(hub, target, data=b"hello") -> bytes:
    port = hub.fleets.fleets.target_port("prod", target)
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(data)
    got = await asyncio.wait_for(reader.read(1024), 10)
    writer.close()
    return got


def test_the_hub_reaches_each_listed_agent_through_the_connector(tmp_path):
    async def go():
        hub, agents, conns, _ = await cluster(tmp_path, "ace", "hermes")
        try:
            assert await through(hub, "ace") == b"ace:hello"
            assert await through(hub, "hermes", b"run") == b"hermes:run"
            await until("the connector says which targets it reached",
                        lambda: all(t["up"] for f in hub.fleets.status() for t in f["targets"]))
            [status] = hub.fleets.status()
            assert status["instances"][0]["online"] and status["targets"][0]["address"] == "fleet://prod/ace"
        finally:
            await teardown(hub, conns)

    run(go())


def test_the_connector_refuses_a_target_not_on_its_own_list_whatever_the_hub_says(tmp_path):
    async def go():
        hub, agents, conns, _ = await cluster(tmp_path, "ace")
        try:
            link = next(iter(hub.fleets.links.values()))
            stream = link.streams[99] = fleet.Stream(99)
            await fleet._send(link.ws, {"t": "open", "sid": 99, "target": "kube-apiserver"})
            with pytest.raises(ConnectionError, match="not a listed target"):
                await asyncio.wait_for(stream.opened, 5)
            assert agents["ace"].connections == 0
        finally:
            await teardown(hub, conns)

    run(go())


def test_only_the_hubs_own_process_may_use_a_targets_loopback_port(tmp_path):
    async def go():
        hub, agents, conns, _ = await cluster(tmp_path, "ace")
        port = hub.fleets.fleets.target_port("prod", "ace")
        try:
            other = await asyncio.create_subprocess_exec(
                sys.executable, "-c", "import socket,sys; s=socket.create_connection(('127.0.0.1', int(sys.argv[1])));"
                " s.sendall(b'x'); s.settimeout(5); print(repr(s.recv(100)))", str(port),
                stdout=asyncio.subprocess.PIPE)
            out, _ = await asyncio.wait_for(other.communicate(), 15)
            assert b"ace:" not in out, "another program on this machine is closed on (or reset), and reaches no agent"
            assert agents["ace"].connections == 0
            assert await through(hub, "ace") == b"ace:hello", "this process still reaches it"
        finally:
            await teardown(hub, conns)

    run(go())


def test_past_its_stream_limit_the_connector_refuses_more(tmp_path, monkeypatch):
    monkeypatch.setattr(connector_module, "MAX_STREAMS", 2)

    async def go():
        hub, agents, conns, _ = await cluster(tmp_path, "ace")
        port = hub.fleets.fleets.target_port("prod", "ace")
        try:
            held = []
            for _ in range(2):
                r, w = await asyncio.open_connection("127.0.0.1", port)
                w.write(b"x")
                assert await asyncio.wait_for(r.read(10), 10) == b"ace:x"
                held.append(w)
            r, w = await asyncio.open_connection("127.0.0.1", port)
            assert await asyncio.wait_for(r.read(10), 15) == b"", "the third is closed"
            for w in held:
                w.close()
        finally:
            await teardown(hub, conns)

    run(go())


def test_when_one_instance_dies_the_next_connection_goes_through_the_other(tmp_path):
    async def go():
        hub, agents, conns, _ = await cluster(tmp_path, "ace", connectors=2)
        try:
            oldest = min(hub.fleets.links.values(), key=lambda l: l.since)
            assert await through(hub, "ace") == b"ace:hello"
            dying = next(c for c in conns if c.identity["id"] == oldest.instance)
            dying.task.cancel()
            await asyncio.gather(dying.task, return_exceptions=True)
            await until("the hub sees it go", lambda: oldest.instance not in hub.fleets.links)
            assert await through(hub, "ace", b"again") == b"ace:again"
        finally:
            await teardown(hub, conns)

    run(go())


def test_a_rotated_token_unlinks_the_connector_and_it_cannot_enrol_again(tmp_path):
    async def go():
        hub, agents, conns, token = await cluster(tmp_path, "ace")
        try:
            hub.fleets.fleets.rotate("prod")
            for link in list(hub.fleets.links.values()):
                await fleet._close(link.ws, fleet.CLOSE_UNAUTHORIZED)
            with pytest.raises(connector_module.Revoked):
                await asyncio.wait_for(conns[0].task, 15)
        finally:
            await teardown(hub, conns)

    run(go())


def test_a_stream_whose_reader_does_not_read_is_closed_past_a_megabyte():
    async def go():
        closed = []

        class Writer:
            transport = type("T", (), {"get_write_buffer_size": staticmethod(lambda: fleet.MAX_BUFFER + 1)})()

            def write(self, data):
                pass

            def close(self):
                closed.append(True)

        class Ws:
            async def send_text(self, text):
                closed.append(json.loads(text))

        hub = fleet.FleetHub(Path("/nonexistent"), lambda: "1" * 16)
        link = fleet.Link("i", "prod", Ws(), 0.0)
        link.streams[5] = fleet.Stream(5, Writer())
        hub._data(link, (5).to_bytes(4, "big") + b"x")
        await asyncio.sleep(0)
        assert 5 not in link.streams and True in closed and {"t": "close", "sid": 5} in closed

    run(go())


class ConnectProxy:
    """A forward proxy that only does CONNECT, as a cluster's egress proxy: it records where each tunnel went."""

    def __init__(self):
        self.tunnels = []

    async def start(self):
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def _serve(self, reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        method, target, _ = head.split(b"\r\n")[0].decode().split(" ")
        if method != "CONNECT":
            writer.write(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n")
            return writer.close()
        self.tunnels.append(target)
        host, port = target.rsplit(":", 1)
        up_r, up_w = await asyncio.open_connection(host, int(port))
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")

        async def pump(r, w):
            try:
                while data := await r.read(65536):
                    w.write(data)
                    await w.drain()
            except ConnectionError:
                pass
            finally:
                w.close()

        await asyncio.gather(pump(reader, up_w), pump(up_r, writer))


def test_through_a_connect_proxy_the_connector_enrols_links_and_pins_the_hub(tmp_path, monkeypatch):
    async def go():
        proxy = await ConnectProxy().start()
        monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{proxy.port}")
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)
        hub, agents, conns, token = await cluster(tmp_path, "ace")
        try:
            assert len(proxy.tunnels) >= 2 and all(t == f"127.0.0.1:{hub.port}" for t in proxy.tunnels), \
                "the enrolment and the link both go through the proxy"
            assert await through(hub, "ace") == b"ace:hello"
            wrong = connector_module.Connector(nodelink.fleet_line("127.0.0.1", hub.port, "0" * 64, token, []),
                                               {"ace": ("127.0.0.1", agents["ace"].port)}, "pod-wrong")
            with pytest.raises(ConnectionError, match="another certificate"):
                await wrong.enroll()
        finally:
            await teardown(hub, conns)

    run(go())


# ---------- no test reaches a real cluster ----------

def test_no_test_can_reach_a_cluster_through_this_machines_configuration(no_cluster_tools):
    for name in ("KUBECONFIG", "AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE"):
        assert os.environ[name] == os.devnull, name
    import shutil

    assert Path(shutil.which("kubectl")).parent == no_cluster_tools.parent, "kubectl here is the stand-in"
    got = subprocess.run(["kubectl", "version"], capture_output=True, text=True)
    assert got.returncode == 97 and no_cluster_tools.read_text() == "kubectl version\n"
    no_cluster_tools.unlink()  # this test ran it on purpose; any other test that does fails at its teardown


def test_no_fleet_source_or_test_starts_a_cluster_tool():
    import re

    sources = [ROOT / "pointe" / n for n in ("agent_fleet.py", "connector.py", "add_cli.py")] + \
        [ROOT / "tests" / n for n in ("test_agent_fleet_proof.py", "test_add.py", "test_connector_image.py")]
    pattern = re.compile(r"""\[\s*["'](kubectl|helm|aws|gcloud|eksctl)["']""")
    assert not [str(p) for p in sources if pattern.search(p.read_text())]



def test_an_https_proxy_is_refused_rather_than_dialled_around(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "https://proxy.example.com:3128")
    monkeypatch.delenv("NO_PROXY", raising=False)
    with pytest.raises(ValueError, match="only an http:// proxy"):
        connector_module.Connector.proxy("hub.example.net")


def test_a_dial_that_lands_after_its_link_went_is_never_wired_into_the_new_link(tmp_path, monkeypatch):
    async def go():
        line = nodelink.fleet_line("127.0.0.1", 1, "ab" * 32, "cd" * 32, [])
        c = connector_module.Connector(line, {"ace": ("127.0.0.1", 9)}, "pod-a")
        closed, sent = [], []

        class Ws:
            async def send_str(self, text):
                sent.append(text)

        old, new = Ws(), Ws()

        class Writer:
            def close(self):
                closed.append(True)

        async def dial(host, port):
            c.ws = new  # the link was replaced while this dial was on its way
            return object(), Writer()

        monkeypatch.setattr(connector_module.asyncio, "open_connection", dial)
        c.ws = old
        await c._open(7, "ace")
        assert closed == [True] and 7 not in c.streams and sent == []

    run(go())


def test_the_liveness_file_is_kept_while_the_hub_cannot_be_reached(tmp_path, monkeypatch):
    alive = tmp_path / "alive"
    monkeypatch.setattr(connector_module, "ALIVE", alive)

    async def go():
        line = nodelink.fleet_line("127.0.0.1", 1, "ab" * 32, "cd" * 32, [])  # nothing listens on port 1
        c = connector_module.Connector(line, {"ace": ("127.0.0.1", 9)}, "pod-a", backoff=lambda a: 0.05)
        task = asyncio.create_task(c.run())
        await until("the alive file is written", alive.exists, 5)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    run(go())
    assert connector_module.main(["alive"]) == 0


def test_a_full_fleet_is_waited_for_and_only_a_refused_token_ends_the_connector(tmp_path):
    async def go():
        hub, agents, conns, token = await cluster(tmp_path, "ace", connectors=fleet.MAX_INSTANCES)
        try:
            await until("every instance is linked", lambda: len(hub.fleets.links) == fleet.MAX_INSTANCES)
            extra = connector_module.Connector(hub.line(token), {"ace": ("127.0.0.1", agents["ace"].port)}, "pod-extra")
            with pytest.raises(connector_module.Refused, match="linked"):
                await extra.enroll()  # 429: tried again later, not Revoked
        finally:
            await teardown(hub, conns)

    run(go())


def test_a_fleet_address_is_dialled_only_while_this_process_serves_its_port(monkeypatch):
    from pointe.harnesses.agent import dial_url

    monkeypatch.setattr(fleet, "SERVING", {})
    with pytest.raises(ConnectionRefusedError):
        dial_url("fleet://prod/ace")
    monkeypatch.setitem(fleet.SERVING, "prod/ace", 41234)
    assert dial_url("fleet://prod/ace/v1") == "http://127.0.0.1:41234/v1"
    assert dial_url("https://agent.example.com") == "https://agent.example.com"


def test_the_policy_opens_every_port_the_line_dials_and_an_empty_dir_is_an_empty_map():
    targets = fleet.parse_targets(TARGETS)
    line = nodelink.fleet_line("hub.example.net", 7443, "ab" * 32, "cd" * 32,
                               [{"kind": "relay", "host": "relay.example.com", "port": 8443, "fp": "ef" * 32}])
    docs = list(yaml.safe_load_all(fleet.manifest("prod", line, targets)))
    ports = {p["port"] for rule in docs[3]["spec"]["egress"] for p in rule["ports"]}
    assert {7443, 8443} <= ports and 443 not in ports
    volumes = {v["name"]: v for v in docs[2]["spec"]["template"]["spec"]["volumes"]}
    assert volumes["tmp"]["emptyDir"] == {}


def test_an_agent_of_a_removed_fleet_stays_listed_offline_not_dropped_unseen(tmp_path, monkeypatch):
    from pointe import agents

    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    assert agents.url_problem("fleet://gone/ace") is not None, "not added for a fleet this hub does not have"
    assert agents.url_problem("fleet://gone/ace", fleets=False) is None, "but kept when loaded"


def test_a_close_is_remembered_only_for_a_dial_on_its_way():
    async def go():
        c = connector_module.Connector(nodelink.fleet_line("127.0.0.1", 1, "ab" * 32, "cd" * 32, []), {}, "pod-a")
        await c._control({"t": "close", "sid": 5})
        assert c.closing == set()
        c.dialing.add(6)
        await c._control({"t": "close", "sid": 6})
        assert c.closing == {6}

    run(go())


def test_a_removed_instance_carries_nothing_though_its_link_does_not_close(tmp_path, monkeypatch):
    monkeypatch.setattr(fleet, "TELL_SECS", 0.05, raising=False)

    async def never(*_a, **_k):
        await asyncio.Event().wait()

    async def go():
        hub, agents, conns, token = await cluster(tmp_path, "ace")
        try:
            port = hub.fleets.fleets.target_port("prod", "ace")
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(b"hello")
            assert await asyncio.wait_for(reader.read(64), 5) == b"ace:hello"
            [link] = hub.fleets.links.values()
            [stream] = link.streams.values()
            real, sent, seen = link.ws.send_bytes, [], []
            link.ws.send_bytes = lambda data: sent.append(data) or real(data)
            link.ws.close = never
            hub.fleets.fleets.rotate("prod")
            hub.fleets.fleets.seen = seen.append
            await asyncio.wait_for(hub.fleets.close_removed(), 2)
            assert not hub.fleets.links and not link.streams and stream.writer.is_closing()
            writer.write(b"more")  # the open connection carries no more
            assert await asyncio.wait_for(reader.read(64), 5) == b""
            await conns[0].ws.send_str('{"t": "targets", "targets": []}')
            await asyncio.sleep(0.2)
            assert sent == [] and seen == []
            assert await through(hub, "ace") == b"" and agents["ace"].connections == 1
        finally:
            await teardown(hub, conns)

    run(go())


# ---------- a fleet that allows each instance on the hub (--allow-each-instance) ----------

def test_in_a_strict_fleet_a_new_instance_waits_for_allow_and_carries_nothing_until_then(tmp_path):
    async def go():
        hub, agents, conns, token = await cluster(tmp_path, "ace")
        try:
            hub.fleets.fleets.set_strict("prod", True)
            assert hub.fleets.fleets.fleets["prod"]["strict"] is True
            assert await through(hub, "ace") == b"ace:hello", "an instance from before strict stays allowed"
            for c in conns:  # the first pod goes; a new one enrols
                c.task.cancel()
            await asyncio.gather(*[c.task for c in conns], return_exceptions=True)
            await until("the hub sees it go", lambda: not hub.fleets.links)
            new = connector_module.Connector(hub.line(token), {"ace": ("127.0.0.1", agents["ace"].port)}, "pod-new",
                                             backoff=lambda a: 0.05)
            new.task = asyncio.create_task(new.run())
            await asyncio.wait_for(new.linked.wait(), 10)
            [waits] = hub.fleets.fleets.waiting()
            assert waits["kind"] == "connector" and waits["name"] == "prod/pod-new"
            assert waits["words"] == nodelink.words(new.identity["key"])
            assert await through(hub, "ace") == b"", "no agent connection, and so no agent token, goes to it"
            assert agents["ace"].connections == 1
            assert hub.fleets.fleets.allow(waits["id"]) and hub.fleets.fleets.waiting() == []
            assert await through(hub, "ace") == b"ace:hello"
            conns.append(new)
        finally:
            await teardown(hub, conns)

    run(go())


def test_the_connector_logs_the_words_the_hubs_allow_shows_for_it(tmp_path, capsys):
    """With --allow-each-instance the owner allows an instance by its four words: the hub lists them, and the connector
    says them in its own log (kubectl logs), so a stolen token's instance is told apart from the real pod's."""
    async def go():
        hub, agents, conns, token = await cluster(tmp_path, "ace")
        try:
            words = nodelink.words(hub.fleets.fleets.instances[conns[0].identity["id"]]["key"])
            assert f"its words on the hub: {words}" in capsys.readouterr().err
        finally:
            await teardown(hub, conns)

    run(go())


def test_deny_removes_the_waiting_instance_and_turning_strict_off_allows_those_waiting(tmp_path):
    clock = Clock()
    fleets = fleet.Fleets(tmp_path, clock)
    token = fleets.add("prod", fleet.parse_targets(TARGETS), strict=True)
    _, one = fleets.enroll({"token": token, "name": "pod-a"}, "10.0.3.7", set())
    _, two = fleets.enroll({"token": token, "name": "pod-b"}, "10.0.3.8", set())
    assert {w["id"] for w in fleets.waiting()} == {one["id"], two["id"]}
    assert "waits for Allow" in fleets.notices[-1]
    assert fleets.deny(one["id"]) and one["id"] not in fleets.instances
    fleets.set_strict("prod", False)
    assert fleets.waiting() == [] and "waiting" not in fleets.instances[two["id"]]
    assert not fleets.deny(two["id"]), "deny is for one that waits"


def test_in_a_strict_fleet_instances_waiting_for_allow_never_lock_out_a_new_pod(tmp_path):
    """A token holder that links MAX_INSTANCES connectors nobody allowed holds no place: the one waiting longest makes
    room. An allowed linked instance is never the one removed."""
    clock = Clock()
    fleets = fleet.Fleets(tmp_path, clock)
    token = fleets.add("prod", fleet.parse_targets(TARGETS), strict=True)
    _, real = fleets.enroll({"token": token, "name": "pod-real"}, "10.0.3.7", set())
    assert fleets.allow(real["id"])
    waiting = []
    for n in range(fleet.MAX_INSTANCES - 1):
        clock.now += 1
        waiting.append(fleets.enroll({"token": token, "name": f"stranger-{n}"}, "203.0.113.9", set())[1]["id"])
    linked = set(fleets.instances)
    clock.now += 1
    status, new = fleets.enroll({"token": token, "name": "pod-new"}, "10.0.3.7", linked)
    assert status == 200, f"a new pod was locked out by instances nobody allowed: {new}"
    assert waiting[0] not in fleets.instances and real["id"] in fleets.instances and new["id"] in fleets.instances
    fleets.allow(new["id"])
    for n in range(2):
        clock.now += 1
        fleets.enroll({"token": token, "name": f"again-{n}"}, "203.0.113.9", set(fleets.instances))
    assert {real["id"], new["id"]} <= set(fleets.instances), "an allowed linked instance never makes room"


def test_an_allowed_instance_that_is_reconnecting_keeps_its_place_over_instances_nobody_allowed(tmp_path):
    clock = Clock()
    fleets = fleet.Fleets(tmp_path, clock)
    token = fleets.add("prod", fleet.parse_targets(TARGETS), strict=True)
    _, real = fleets.enroll({"token": token, "name": "pod-real"}, "10.0.3.7", set())
    fleets.allow(real["id"])
    strangers = [fleets.enroll({"token": token, "name": f"stranger-{n}"}, "203.0.113.9", set())[1]["id"] for n in range(3)]
    clock.now += 1
    assert fleets.enroll({"token": token, "name": "stranger-3"}, "203.0.113.9", set(strangers))[0] == 200
    assert real["id"] in fleets.instances, "the allowed pod, unlinked for a moment, lost its place to a stranger"


def test_after_a_rollout_the_pods_gone_make_room_before_a_new_pod_that_waits_for_allow(tmp_path):
    """Two new pods of a strict fleet do not take each other's place while replaced ones still hold theirs."""
    clock = Clock()
    fleets = fleet.Fleets(tmp_path, clock)
    token = fleets.add("prod", fleet.parse_targets(TARGETS), strict=True)
    gone = []
    for n in range(fleet.MAX_INSTANCES - 1):
        _, old = fleets.enroll({"token": token, "name": f"old-{n}"}, "10.0.3.7", set())
        fleets.allow(old["id"])
        gone.append(old["id"])
    clock.now += 3600
    _, a = fleets.enroll({"token": token, "name": "new-a"}, "10.0.3.7", set())
    status, b = fleets.enroll({"token": token, "name": "new-b"}, "10.0.3.7", {a["id"]})
    assert status == 200 and a["id"] in fleets.instances, "a new pod took the other's place"
    assert len([g for g in gone if g in fleets.instances]) == len(gone) - 1, "one replaced pod made room"


def test_a_connector_whose_place_went_to_a_new_pod_is_closed_at_once_not_at_the_next_minute(tmp_path):
    async def go():
        hub, agents, conns, token = await cluster(tmp_path, "ace")
        try:
            hub.fleets.fleets.set_strict("prod", True)
            for n in range(fleet.MAX_INSTANCES - 1):  # linked, waiting for Allow; slow to come back once closed
                c = connector_module.Connector(hub.line(token), {"ace": ("127.0.0.1", agents["ace"].port)},
                                               f"stranger-{n}", backoff=lambda a: 30)
                c.task = asyncio.create_task(c.run())
                await asyncio.wait_for(c.linked.wait(), 10)
                conns.append(c)
            first = conns[1].identity["id"]
            new = connector_module.Connector(hub.line(token), {"ace": ("127.0.0.1", agents["ace"].port)}, "pod-new",
                                             backoff=lambda a: 30)
            new.task = asyncio.create_task(new.run())
            conns.append(new)
            await asyncio.wait_for(new.linked.wait(), 10)
            assert first not in hub.fleets.fleets.instances
            await until("the removed connector's link is closed", lambda: first not in hub.fleets.links, timeout=5)
            assert await through(hub, "ace") == b"ace:hello", "the allowed pod carries on"
        finally:
            await teardown(hub, conns)

    run(go())


def test_the_notices_keep_only_what_the_owner_is_shown(tmp_path):
    fleets = fleet.Fleets(tmp_path)
    token = fleets.add("prod", fleet.parse_targets(TARGETS))
    for n in range(fleet.NOTICES + 5):
        fleets.enroll({"token": token, "name": f"pod-{n}"}, "", set())
    assert len(fleets.notices) == fleet.NOTICES and fleets.notices[-1].endswith(f"pod-{fleet.NOTICES + 4}, from an unknown address")


def test_a_waiting_instance_not_allowed_in_ten_minutes_is_removed(tmp_path):
    clock = Clock()
    fleets = fleet.Fleets(tmp_path, clock)
    token = fleets.add("prod", fleet.parse_targets(TARGETS), strict=True)
    _, one = fleets.enroll({"token": token, "name": "pod-a"}, "", set())
    clock.now += nodelink.WAIT_SECS + 1
    assert fleets.expire() == ["prod/pod-a"] and one["id"] not in fleets.instances


def test_the_hubs_allow_routes_list_and_allow_a_waiting_connector(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from pointe import door

    hub = fleet.FleetHub(tmp_path, lambda: "1" * 16)
    token = hub.fleets.add("prod", fleet.parse_targets(TARGETS), strict=True)
    _, one = hub.fleets.enroll({"token": token, "name": "pod-a"}, "", set())

    class Nobody:
        def waiting(self):
            return []

    app = FastAPI()
    door.install_routes(app, door.Door(tmp_path), type("L", (), {"status": lambda self: {}})(), Nobody(), Nobody(),
                        fleets=hub.fleets)
    client = TestClient(app)
    [waits] = client.get("/voice/link").json()["waiting"]
    assert waits["kind"] == "connector" and waits["what"] == "connector"
    assert client.post("/voice/link/allow", json={"kind": "connector", "id": one["id"]}).json()["ok"]
    assert hub.fleets.waiting() == []


def test_rotate_on_suspicion_ends_the_token_and_every_instance_allowed_or_not(tmp_path):
    fleets = fleet.Fleets(tmp_path)
    token = fleets.add("prod", fleet.parse_targets(TARGETS), strict=True)
    fleets.enroll({"token": token, "name": "pod-a"}, "", set())
    fleets.set_strict("prod", False)
    fleets.enroll({"token": token, "name": "pod-b"}, "", set())
    new = fleets.rotate("prod")
    assert fleets.instances == {} and fleets.fleets["prod"]["strict"] is False
    assert fleets.enroll({"token": token, "name": "x"}, "", set())[0] == 403
    assert fleets.enroll({"token": new, "name": "x"}, "", set())[0] == 200
