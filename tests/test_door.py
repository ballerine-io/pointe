"""The door (pointe/door.py) and Allow, without a real daemon: the routes a join code carries, a phone and a machine
that pair through the door waiting for Allow (and its four words), what the door lets through, the owner's routes, and
`pointe link on` refusing a line it cannot use. The whole path through a real relay is tests/test_door_proof.py."""

import asyncio
import json
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path[0:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[1] / "tests")]
from pointe import door  # noqa: E402
from pointe import hub_nodes  # noqa: E402
from pointe import link_cli  # noqa: E402
from pointe import node as node_module  # noqa: E402
from pointe import nodelink  # noqa: E402
from pointe import phone_pairing  # noqa: E402
from pointe import relay_server  # noqa: E402
from pointe import remote  # noqa: E402
from test_hub_nodes import FakeNode, paired, run, world  # noqa: E402,F401  (world is a fixture)

FP = "ab" * 32


def relay_on(state: Path, host: str = "relay.example.net", port: int = 443) -> str:
    """The files `pointe link on --relay` leaves, without dialling a relay. The door's fingerprint."""
    (state / "link.json").write_text(json.dumps({"relay": {"host": host, "port": port, "fp": FP}}))
    return door.ensure_certificate(state)


# ---------- routes in a join code ----------

def test_a_route_list_round_trips_and_one_bad_route_refuses_the_whole_list():
    routes = [{"kind": "relay", "host": f"r{i}.example.net", "port": 443 + i, "fp": FP} for i in range(6)]
    assert nodelink.decode_routes(nodelink.encode_routes(routes)) == routes
    for bad in (routes + routes[:1],  # seven
                [],
                [*routes[:2], {**routes[0], "fp": "zz" * 32}],
                [*routes[:2], {**routes[0], "kind": "ssh"}],
                [*routes[:2], {**routes[0], "port": 0}],
                [*routes[:2], {**routes[0], "port": True}],
                [*routes[:2], {**routes[0], "host": "evil host"}],
                [*routes[:2], "not a route"]):
        with pytest.raises(ValueError):
            nodelink.decode_routes(nodelink.encode_routes(bad))
    with pytest.raises(ValueError):
        nodelink.decode_routes("!!not base64 json")


def test_codes_carry_the_relay_route_only_while_the_relay_is_on_and_an_old_invite_still_reads(tmp_path, monkeypatch):
    from pointe import pair

    monkeypatch.setattr(pair, "STATE", tmp_path)
    pair.setup("studio.example.internal", "127.0.0.1")
    assert "r=" not in pair.invite_link("K7PQ-2MXD") and "r=" not in pair.invite_pairing_link("K7PQ-2MXD")
    assert nodelink.parse_invite(pair.invite_link("K7PQ-2MXD"))["routes"] == []
    door_fp = relay_on(tmp_path)
    assert door_fp != pair.fingerprint(), "the door has a certificate of its own"
    expected = [{"kind": "relay", "host": "relay.example.net", "port": 443, "fp": door_fp}]
    invite = nodelink.parse_invite(pair.invite_link("K7PQ-2MXD"))
    assert invite["host"] == "studio.example.internal" and invite["fp"] == pair.fingerprint(), "the direct route first"
    assert invite["routes"] == expected
    phone = dict(parse_qsl(urlsplit(pair.invite_pairing_link("K7PQ-2MXD")).query))
    assert nodelink.decode_routes(phone["r"]) == expected and phone["host"] == "studio.example.internal"
    assert "key=" not in pair.invite_pairing_link("K7PQ-2MXD"), "a code, never a lasting key, goes through the door"
    damaged = pair.invite_link("K7PQ-2MXD").replace("r=", "r=x")
    with pytest.raises(ValueError):
        nodelink.parse_invite(damaged)


def test_the_door_certificate_names_nothing_but_pointe_and_is_made_once(tmp_path):
    from cryptography import x509

    first = door.ensure_certificate(tmp_path)
    cert = x509.load_pem_x509_certificate(door.cert_paths(tmp_path)[0].read_bytes())
    names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert names.get_values_for_type(x509.DNSName) == ["pointe"] and not names.get_values_for_type(x509.IPAddress)
    assert cert.subject.rfc4514_string() == "CN=pointe"
    assert door.ensure_certificate(tmp_path) == first


def test_a_node_tries_its_hub_directly_first_then_the_door_routes_and_drops_a_bad_one():
    config = {"hub": {"id": "1" * 16, "name": "studio", "host": "studio.example.internal", "port": 7443, "fp": FP},
              "routes": [{"kind": "relay", "host": "relay.example.net", "port": 443, "fp": "cd" * 32}]}
    assert [r["kind"] for r in node_module.hub_routes(config)] == ["direct", "relay"]
    config["routes"].append({"kind": "relay", "host": "bad host", "port": 443, "fp": FP})
    assert [r["kind"] for r in node_module.hub_routes(config)] == ["direct"], "a damaged list is not half used"


# ---------- a phone through the door waits for Allow ----------

class Clock:
    def __init__(self, now: float = 1000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


def bearer(key: str) -> str:
    return f"Bearer {key}"


def test_a_phone_paired_through_the_door_waits_for_allow_with_its_four_words(tmp_path):
    clock = Clock()
    phones = phone_pairing.Phones(tmp_path, clock=clock)
    link = phone_pairing.PhoneLink(tmp_path, phones)
    code = link.invites.make()
    status, answer = link.redeem({"code": code, "device": "Dana's iPhone", "id": "dev-9"}, "127.0.0.1", door=True)
    assert status == 200 and answer["waiting"] is True and answer["words"] == nodelink.words(answer["key"])
    assert len(answer["words"].split()) == 4
    assert phones.allowed(bearer(answer["key"])) is None, "a waiting key opens nothing"
    waits = phones.waiting_for(bearer(answer["key"]))
    assert waits["name"] == "Dana's iPhone" and waits["words"] == answer["words"]
    [listed] = phones.waiting()
    assert listed["kind"] == "phone" and listed["words"] == answer["words"] and listed["since"] == 1000.0
    assert phones.status()["paired"][0]["waiting"] is True
    assert phones.allow(listed["id"]) and phones.allowed(bearer(answer["key"])) == listed["id"]
    assert phones.waiting() == [] and phones.waiting_for(bearer(answer["key"])) is None
    assert not phones.allow(listed["id"]), "allowed once"
    assert "waiting" not in json.loads((tmp_path / "phones.json").read_text())["paired"][0], "it lasts"


def test_a_phone_paired_directly_needs_no_allow(tmp_path):
    phones = phone_pairing.Phones(tmp_path, clock=Clock())
    link = phone_pairing.PhoneLink(tmp_path, phones)
    status, answer = link.redeem({"code": link.invites.make(), "device": "iPhone"}, "192.168.1.30")
    assert status == 200 and "waiting" not in answer and "words" not in answer
    assert phones.allowed(bearer(answer["key"])) and phones.waiting() == []


def test_a_waiting_phone_is_deleted_after_ten_minutes(tmp_path):
    clock = Clock()
    phones = phone_pairing.Phones(tmp_path, clock=clock)
    link = phone_pairing.PhoneLink(tmp_path, phones)
    _, answer = link.redeem({"code": link.invites.make(), "device": "Lost iPhone"}, "127.0.0.1", door=True)
    clock.now += nodelink.WAIT_SECS - 1
    assert phones.expire() == [] and phones.waiting()
    clock.now += 2
    assert phones.expire() == ["Lost iPhone"] and phones.waiting() == [] and phones.status()["paired"] == []
    assert phones.waiting_for(bearer(answer["key"])) is None


def test_the_phone_routes_answer_a_waiting_key_with_the_words_and_refuse_its_call(tmp_path):
    from pointe.guards import LocalAuth

    phones = phone_pairing.Phones(tmp_path, clock=Clock())
    link = phone_pairing.PhoneLink(tmp_path, phones)
    _, answer = link.redeem({"code": link.invites.make(), "device": "iPhone"}, "127.0.0.1", door=True)
    app = FastAPI()

    @app.get("/voice/status")
    async def status():
        return {"ok": True}

    app.add_middleware(LocalAuth, token="t", page_key="p", phone=phones.allowed, phone_waiting=phones.waiting_for)
    client = TestClient(app, base_url="http://localhost")
    refused = client.get("/voice/status", headers={"Authorization": bearer(answer["key"])})
    assert refused.status_code == 403 and refused.json()["waiting"] and refused.json()["words"] == answer["words"]
    assert "pointe link allow" in refused.json()["detail"]
    phones.allow(phones.waiting()[0]["id"])
    assert client.get("/voice/status", headers={"Authorization": bearer(answer["key"])}).json() == {"ok": True}


# ---------- a machine through the door waits for Allow ----------

def test_a_machine_paired_through_the_door_is_closed_as_waiting_until_allowed(world):
    hub, host, registry, clock, mono, state = world

    async def scenario():
        status, body = hub.pair({"code": hub.invites.make(), "name": "devbox", "os": "linux"}, "127.0.0.1", door=True)
        assert status == 200 and body["waiting"] is True and body["words"] == nodelink.words(body["node_key"])
        [waits] = hub.waiting()
        assert waits["kind"] == "node" and waits["name"] == "devbox" and waits["words"] == body["words"]
        entry = hub.nodes.get(body["node_id"])
        fake = FakeNode(hub, entry)
        assert await fake.connect() is None and fake.pipe.closed[0] == nodelink.CLOSE_WAITING
        assert hub.nodes.get(body["node_id"])["key"] == entry["key"], "the key stays while it waits"
        assert hub.allow(body["node_id"]) and hub.waiting() == []
        again = FakeNode(hub, hub.nodes.get(body["node_id"]))
        assert (await again.connect())["t"] == "welcome"
        await again.drop()

    run(scenario())


def test_a_machine_denied_or_left_waiting_too_long_is_removed(world):
    hub, host, registry, clock, mono, state = world

    async def scenario():
        _, first = hub.pair({"code": hub.invites.make(), "name": "denied", "os": "linux"}, "127.0.0.1", door=True)
        assert await hub.deny(first["node_id"]) and hub.nodes.get(first["node_id"]) is None
        _, second = hub.pair({"code": hub.invites.make(), "name": "slow", "os": "linux"}, "127.0.0.1", door=True)
        hub.nodes.nodes[second["node_id"]]["waiting"] -= nodelink.WAIT_SECS + 1
        assert await hub.expire() == ["slow"] and hub.nodes.get(second["node_id"]) is None
        allowed = paired(hub, "direct")
        assert not await hub.deny(allowed["id"]), "deny is for a machine that waits, not a way to revoke"

    run(scenario())


def test_a_node_told_it_waits_keeps_its_key_and_says_the_words(tmp_path):
    key = "12" * 32
    (tmp_path / "node_keys").mkdir()
    (tmp_path / "node_keys" / ("1" * 16)).write_text(key)
    (tmp_path / "node.json").write_text(json.dumps({"id": "n1", "name": "devbox", "hub": {
        "id": "1" * 16, "name": "studio", "host": "127.0.0.1", "port": 7443, "fp": FP}}))
    node = node_module.Node(state=tmp_path, port=0)
    node._closed(type("Ws", (), {"close_code": nodelink.CLOSE_WAITING})(), "studio")
    assert node.waiting and "waiting for Allow on studio" in node.link_error and nodelink.words(key) in node.link_error
    assert (tmp_path / "node_keys" / ("1" * 16)).exists() and not node.finished.is_set()


# ---------- what the door lets through ----------

def door_scope(path: str, kind: str = "http") -> dict:
    return {"type": kind, "path": path, "server": ("127.0.0.1", remote.DOOR_PORT), "headers": [], "query_string": b""}


@pytest.mark.parametrize("path", ["/voice", "/voice/link", "/voice/link/allow", "/voice/phone/invite", "/voice/hub/whatever", "/", "/voice/phone/unpair", "/voice/host"])
def test_on_the_door_anything_but_the_phone_and_node_routes_is_404(path):
    sent, reached = [], []

    async def app(scope, receive, send):
        reached.append(scope["path"])

    async def send(message):
        sent.append(message)

    asyncio.run(door.DoorGuard(app)(door_scope(path), None, send))
    assert reached == [] and sent[0]["status"] == 404, path


@pytest.mark.parametrize("path,kind", [("/voice/phone", "websocket"), ("/voice/status", "http"), ("/voice/approve", "http"),
                                       ("/voice/phone/pair", "http"), ("/voice/node", "websocket"),
                                       ("/voice/node/pair", "http")])
def test_on_the_door_the_phone_and_node_routes_pass_to_their_own_checks(path, kind):
    reached = []

    async def app(scope, receive, send):
        reached.append(scope["path"])

    asyncio.run(door.DoorGuard(app)(door_scope(path, kind), None, None))
    assert reached == [path]


def test_off_the_door_the_guard_changes_nothing():
    reached = []

    async def app(scope, receive, send):
        reached.append(scope["path"])

    asyncio.run(door.DoorGuard(app)({**door_scope("/voice"), "server": ("127.0.0.1", 7860)}, None, None))
    assert reached == ["/voice"]


def test_the_door_counts_as_a_tls_listener_for_every_check_that_keeps_a_remote_caller_out():
    assert remote.Remote.on_tls_listener(door_scope("/voice")) and door.on_door(door_scope("/voice"))


# ---------- the owner's routes ----------

class Phones:
    def __init__(self):
        self.allowed, self.unpaired = [], []

    def waiting(self):
        return [{"kind": "phone", "id": "p1", "name": "iPhone", "what": "phone", "words": "a b c d", "since": 1.0}]

    def allow(self, which):
        self.allowed.append(which)
        return which == "p1"

    def unpair(self, which):
        self.unpaired.append(which)
        return True


class Hub:
    def waiting(self):
        return [{"kind": "node", "id": "n1", "name": "devbox", "what": "machine", "words": "e f g h", "since": 2.0}]

    def allow(self, which):
        return which == "n1"

    async def deny(self, which):
        return which == "n1"


class Link:
    def status(self):
        return {"state": "online"}


def owner_app(tmp_path, phones=None):
    app = FastAPI()
    door.install_routes(app, door.Door(tmp_path), Link(), phones or Phones(), Hub())
    return TestClient(app)


def test_the_owner_lists_who_waits_and_allows_or_denies_each(tmp_path):
    phones = Phones()
    client = owner_app(tmp_path, phones)
    got = client.get("/voice/link").json()
    assert [w["id"] for w in got["waiting"]] == ["p1", "n1"] and got["relay"] == {"state": "online"}
    assert client.post("/voice/link/allow", json={"kind": "phone", "id": "p1"}).json()["ok"]
    assert client.post("/voice/link/allow", json={"kind": "node", "id": "n1"}).json()["ok"]
    assert client.post("/voice/link/allow", json={"kind": "phone", "id": "nope"}).status_code == 404
    assert client.post("/voice/link/allow", json={"kind": "other", "id": "p1"}).status_code == 404
    assert client.post("/voice/link/deny", json={"kind": "phone", "id": "p1"}).json()["ok"] and phones.unpaired == ["p1"]
    assert client.post("/voice/link/deny", json={"kind": "phone", "id": "paired-long-ago"}).status_code == 404
    assert phones.unpaired == ["p1"], "deny is only for one that waits: never a way to unpair a phone"


def test_the_owner_routes_refuse_a_caller_on_a_tls_listener_or_the_door(tmp_path, monkeypatch):
    client = owner_app(tmp_path)
    monkeypatch.setattr(remote, "DOOR_PORT", 80)  # the test client's port: every request here comes "through the door"
    assert client.get("/voice/link").status_code == 403
    assert client.post("/voice/link/allow", json={"kind": "phone", "id": "p1"}).status_code == 403
    assert client.post("/voice/link/deny", json={"kind": "node", "id": "n1"}).status_code == 403


# ---------- pointe link on ----------

def test_link_on_refuses_a_line_it_cannot_use_and_changes_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(link_cli, "STATE", tmp_path)
    identity = relay_server.Identity(tmp_path / "relay")
    for line, said in ((identity.line(None, 443), "names no address"), ("pointe://hub?v=1", "not a Pointe relay line"),
                       (identity.line("127.0.0.1", 1), "does not answer")):
        with pytest.raises(SystemExit) as stop:
            link_cli.main(["on", "--relay", line])
        assert said in str(stop.value) and "Nothing was changed" in str(stop.value)
    assert not (tmp_path / "link.json").exists() and not (tmp_path / "door" / "relay_admit").exists()


def test_link_off_removes_the_relay_and_keeps_the_door_certificate(tmp_path, monkeypatch):
    monkeypatch.setattr(link_cli, "STATE", tmp_path)
    fp = relay_on(tmp_path)
    (tmp_path / "door" / "relay_admit").write_text("00" * 32)
    link_cli.main(["off"])
    assert not (tmp_path / "link.json").exists() and not (tmp_path / "door" / "relay_admit").exists()
    assert door.fingerprint(tmp_path) == fp and door.routes(tmp_path) == []


# ---------- review: nothing but a phone's own key opens a phone route through the door ----------

def test_through_the_door_the_browser_pairing_cookie_opens_no_phone_route(tmp_path, monkeypatch):
    """The `pointe pair link` cookie works on the private listener only: through a relay it would let anyone who saw
    that link approve and speak from the internet, with no Allow."""
    from pointe.guards import LocalAuth

    from pointe import pair

    monkeypatch.setattr(pair, "STATE", tmp_path)
    pair.setup("127.0.0.1", "127.0.0.1")
    listener = remote.Remote(tmp_path)
    phones = phone_pairing.Phones(tmp_path, clock=Clock())
    app = FastAPI()

    @app.get("/voice/status")
    async def status():
        return {"ok": True}

    @app.post("/voice/approve")
    async def approve():
        return {"ok": True}

    app.middleware("http")(listener.guard)
    app.add_middleware(LocalAuth, token="t", page_key="p", remote=listener, phone=phones.allowed,
                       phone_waiting=phones.waiting_for)
    app.add_middleware(door.DoorGuard)
    cookie = {"Cookie": f"{remote.COOKIE}={listener.token}", "Host": "127.0.0.1"}
    client = TestClient(app, base_url="https://127.0.0.1")
    monkeypatch.setattr(remote, "TLS_PORT", 443)  # the test client's port: the private listener
    assert client.get("/voice/status", headers=cookie).status_code == 200, "on the private listener, as before"
    monkeypatch.setattr(remote, "TLS_PORT", 7443)
    monkeypatch.setattr(remote, "DOOR_PORT", 443)  # now the same requests come through the door
    assert client.get("/voice/status", headers=cookie).status_code == 403
    assert client.post("/voice/approve", headers=cookie, json={}).status_code == 403


def test_through_the_door_the_node_challenge_names_nothing_and_has_its_own_allowance(world, monkeypatch):
    hub, host, registry, clock, mono, state = world
    monkeypatch.setattr(remote, "DOOR_PORT", 7999)

    async def scenario():
        entry = paired(hub, "devbox")
        fake = FakeNode(hub, entry)
        fake.pipe.scope = {"server": ("127.0.0.1", 7999)}  # it came through the door
        fake.task = asyncio.create_task(hub.serve(fake.pipe))
        challenge = await fake.recv("challenge")
        assert challenge["hub"]["name"] == "" and "version" not in challenge, "a stranger learns no name or version"
        await fake.pipe.close()
        hub._waiting[hub_nodes.DOOR] = hub_nodes.MAX_WAITING_PER_ADDRESS  # eight silent sockets through the relay
        loopback = FakeNode(hub, entry)
        assert (await loopback.connect())["t"] == "welcome", "a connector on loopback is not held up by them"
        await loopback.drop()

    run(scenario())


def test_wrong_codes_through_the_door_are_counted_as_the_relays_not_loopbacks(tmp_path, monkeypatch):
    phones = phone_pairing.Phones(tmp_path, clock=Clock())
    link = phone_pairing.PhoneLink(tmp_path, phones)
    app = FastAPI()
    phone_pairing.install(app, link, page_key="p", listener=None)
    monkeypatch.setattr(remote, "DOOR_PORT", 80)
    link.invites.make()
    client = TestClient(app)
    assert client.post("/voice/phone/pair", json={"code": "AAAA-AAAA"}).status_code == 403
    assert link.invites.guessers == {hub_nodes.DOOR: 1}


def test_link_on_refuses_a_relay_address_no_code_could_carry_and_changes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(link_cli, "STATE", tmp_path)
    identity = relay_server.Identity(tmp_path / "relay")
    for host in ("2001:db8::1", "relay_example.net", "-relay.example.net"):
        with pytest.raises(SystemExit) as stop:
            link_cli.main(["on", "--relay", identity.line(None, 443), "--host", host])
        assert "not a name or an IPv4 address" in str(stop.value) and "Nothing was changed" in str(stop.value)
    assert not (tmp_path / "link.json").exists()


def test_a_route_the_codes_could_not_carry_is_left_out_rather_than_breaking_every_code(tmp_path, monkeypatch):
    from pointe import pair

    monkeypatch.setattr(pair, "STATE", tmp_path)
    pair.setup("studio.example.internal", "127.0.0.1")
    relay_on(tmp_path, host="relay.example.net.")  # written by hand or by an older link on
    assert door.routes(tmp_path) == []
    assert nodelink.parse_invite(pair.invite_link("K7PQ-2MXD"))["routes"] == [], "the direct route still pairs"


def test_link_on_takes_a_trailing_dot_off_the_host(tmp_path, monkeypatch):
    seen = {}

    async def check(relay):
        seen.update(relay)
        return "c" * 26

    monkeypatch.setattr(link_cli, "STATE", tmp_path)
    monkeypatch.setattr(link_cli, "_check", check)
    link_cli.main(["on", "--relay", relay_server.Identity(tmp_path / "relay").line("relay.example.net.", 443)])
    assert seen["host"] == "relay.example.net" and door.routes(tmp_path)[0]["host"] == "relay.example.net"


def test_link_allow_shows_the_words_and_asks_before_it_allows(monkeypatch, capsys):
    waiting = [{"kind": "phone", "id": "p1", "name": "Dana's iPhone", "what": "phone", "words": "plum grape beach puffin",
                "since": 0}]
    posted = []

    def daemon(method, path, body=None):
        if method == "POST":
            posted.append((path, body))
            return {"ok": True}
        return {"waiting": waiting}

    monkeypatch.setattr(link_cli, "_daemon", daemon)
    monkeypatch.setattr(link_cli.sys.stdin, "isatty", lambda: False)
    with pytest.raises(SystemExit) as stop:
        link_cli.main(["allow"])
    assert "--yes" in str(stop.value) and posted == [], "with nobody at a terminal to confirm, nothing is allowed"
    assert "plum grape beach puffin" in capsys.readouterr().out
    link_cli.main(["allow", "1", "--yes"])
    assert posted == [("/voice/link/allow", {"kind": "phone", "id": "p1"})]
    monkeypatch.setattr(link_cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    link_cli.main(["deny", "1"])
    assert len(posted) == 1, "a no at the prompt sends nothing"


from test_orchestrator import d  # noqa: E402,F401  (a fixture: the daemon)


def test_the_status_routes_name_the_certificate_each_pins(d, tmp_path, monkeypatch):
    """An app that is on the relay's route pins the door: a direct route it learns from the status must carry the
    listener's own certificate, or the app would pin the door's on it."""
    from pointe import pair

    monkeypatch.setattr(pair, "STATE", tmp_path)
    monkeypatch.setattr(d, "STATE_DIR", tmp_path)
    pair.setup("studio.example.internal", "127.0.0.1")
    assert d._routes() == [{"kind": "host", "host": "studio.example.internal", "port": remote.TLS_PORT,
                            "fp": pair.fingerprint()}]


def test_who_waits_for_allow_is_shown_on_this_machine_only(d, monkeypatch):
    waiting = [{"kind": "phone", "id": "p1", "name": "iPhone", "what": "phone", "words": "a b c d", "since": 1.0}]
    monkeypatch.setattr(d.PHONES, "waiting", lambda: waiting)
    key = d.phone.phone_key(d.STATE_DIR)
    client = TestClient(d.app, base_url="http://127.0.0.1:7860")
    headers = {"authorization": f"Bearer {key}"}
    assert client.get("/voice/status", headers=headers).json()["link_waiting"] == waiting, "the Mac's own app and page"
    monkeypatch.setattr(remote, "TLS_PORT", 7860)  # the same request, now from a phone over the TLS listener
    assert client.get("/voice/status", headers=headers).json()["link_waiting"] == []


def test_relay_clients_can_hold_at_most_half_the_machines_waiting_room():
    assert hub_nodes.MAX_WAITING_THROUGH_DOOR * 2 <= hub_nodes.MAX_WAITING


# ---------- through the relay, each client is counted by its own address ----------

def test_the_door_names_a_client_by_the_address_the_relay_said_and_else_as_the_relay(monkeypatch):
    monkeypatch.setitem(door.PEERS, ("127.0.0.1", 51234), "203.0.113.9")
    scope = {**door_scope("/voice/phone/pair"), "client": ("127.0.0.1", 51234)}
    assert door.client_of(scope) == "203.0.113.9"
    assert door.client_of({**scope, "client": ("127.0.0.1", 40000)}) == hub_nodes.DOOR, "unknown: the relay as one"
    assert door.client_of({**scope, "client": ("127.0.0.2", 51234)}) == hub_nodes.DOOR, "another loopback address: never"
    assert door.client_of({**scope, "server": ("127.0.0.1", 7860)}) == "127.0.0.1", "off the door, as before"


def test_wrong_codes_through_the_relay_are_counted_per_client(tmp_path, monkeypatch):
    phones = phone_pairing.Phones(tmp_path, clock=Clock())
    link = phone_pairing.PhoneLink(tmp_path, phones)
    app = FastAPI()
    phone_pairing.install(app, link, page_key="p", listener=None)
    monkeypatch.setattr(remote, "DOOR_PORT", 80)
    link.invites.make()
    for port, address in ((50001, "203.0.113.9"), (50002, "198.51.100.4")):
        monkeypatch.setitem(door.PEERS, ("127.0.0.1", port), address)
        client = TestClient(app, client=("127.0.0.1", port))
        assert client.post("/voice/phone/pair", json={"code": "AAAA-AAAA"}).status_code == 403
    assert link.invites.guessers == {"203.0.113.9": 1, "198.51.100.4": 1}



def test_one_code_carries_every_route_the_direct_ones_first_then_the_relays(tmp_path, monkeypatch):
    from pointe import pair

    monkeypatch.setattr(pair, "STATE", tmp_path)
    pair.setup("192.168.1.20", "192.168.1.20", kind="wifi")
    pair.setup("studio.tail1234.ts.net", "100.64.0.9", kind="tailscale", add=True)
    door_fp = relay_on(tmp_path)
    expected = [{"kind": "tailscale", "host": "studio.tail1234.ts.net", "port": remote.TLS_PORT, "fp": pair.fingerprint()},
                {"kind": "relay", "host": "relay.example.net", "port": 443, "fp": door_fp}]
    phone = dict(parse_qsl(urlsplit(pair.invite_pairing_link("K7PQ-2MXD")).query))
    assert phone["host"] == "192.168.1.20" and nodelink.both_routes(phone) == expected
    assert nodelink.decode_routes(phone["r"]) == expected[1:], "r holds the relay's only: what every client reads there"
    invite = nodelink.parse_invite(pair.invite_link("K7PQ-2MXD"))
    assert invite["host"] == "192.168.1.20" and invite["routes"] == expected
    config = {"hub": {"id": "1" * 16, "name": "studio", "host": invite["host"], "port": invite["port"], "fp": invite["fp"]},
              "routes": invite["routes"]}
    assert [r["kind"] for r in node_module.hub_routes(config)] == ["direct", "tailscale", "relay"]



def test_strangers_through_the_relay_from_many_addresses_can_delay_an_invite_never_cancel_it(tmp_path, monkeypatch):
    phones = phone_pairing.Phones(tmp_path, clock=Clock())
    link = phone_pairing.PhoneLink(tmp_path, phones)
    app = FastAPI()
    phone_pairing.install(app, link, page_key="p", listener=None)
    monkeypatch.setattr(remote, "DOOR_PORT", 80)
    code = link.invites.make()
    answers = []
    for n in range(12):  # twelve addresses, five guesses each: sixty wrong codes, were each to count
        monkeypatch.setitem(door.PEERS, ("127.0.0.1", 50000 + n), f"203.0.113.{n}")
        client = TestClient(app, client=("127.0.0.1", 50000 + n))
        answers += [client.post("/voice/phone/pair", json={"code": "AAAA-AAAA"}).status_code for _ in range(5)]
    assert 429 in answers and link.invites.outstanding, "delayed, and the invite still stands"
    assert link.invites.wrong < hub_nodes.PAIR_WRONG_PER_INVITE
    monkeypatch.setattr(remote, "DOOR_PORT", 7442)  # the owner's own phone, on the Wi-Fi: not through the relay
    assert TestClient(app, client=("192.168.1.30", 1)).post("/voice/phone/pair", json={"code": code}).status_code == 200


def test_wrong_codes_through_the_relay_stop_at_half_and_a_relay_that_names_no_client_counts_once():
    clock = Clock()
    invites = hub_nodes.Invites(clock, secs=600)
    invites.make()
    for n in range(hub_nodes.PAIR_WRONG_PER_INVITE // 2):  # a new address each time; the shared bucket refills
        assert invites.check("AAAA-AAAA", f"203.0.113.{n}", hub_nodes.DOOR) == (403, "wrong code")
        clock.now += 45
    assert invites.through_relay == hub_nodes.PAIR_WRONG_PER_INVITE // 2 and invites.outstanding
    clock.now += 45
    assert invites.check("AAAA-AAAA", "203.0.113.99", hub_nodes.DOOR) == (403, "wrong code")
    assert invites.wrong == hub_nodes.PAIR_WRONG_PER_INVITE // 2, "past half, a relay guess no longer counts"
    clock.now += 45
    assert invites.check(invites.code, "203.0.113.98", hub_nodes.DOOR) is None, "and the right code still pairs"
    invites.make()
    assert invites.check("AAAA-AAAA", "192.168.1.30") == (403, "wrong code"), "on the Wi-Fi it is still tried"
    fresh = hub_nodes.Invites(Clock(), secs=300)
    fresh.make()
    answers = [fresh.check("AAAA-AAAA", hub_nodes.DOOR, hub_nodes.DOOR)[0] for _ in range(hub_nodes.PAIR_BURST)]
    assert 429 not in answers, "one bucket, taken once per try"
    assert fresh.through_relay == hub_nodes.PAIR_BURST, "and counted as the relay's, toward its half"
