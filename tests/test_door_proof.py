"""A public route passes bytes only: the pinned TLS session runs from the client to the hub through it, and a middle box
that ends TLS is refused before a byte is sent (docs/design/multi-machine-clients.md, 1.2).

The hub is the real daemon (tests/join_hub.py) with its listener as `pointe pair host 127.0.0.1` sets it up. Between it
and its clients sits a stand-in from tests/door_rig.py:

- a byte pipe, which is what Tailscale Funnel in raw TCP mode and the Pointe relay are to a client. The phone (the app's
  routes and pin, in Python) pairs, reads the status and holds a call through it, and a real node joins and links
  through it. The pipe's copy of the bytes never holds the pairing code or a route's name in plain text.
- a TLS-terminating proxy with its own certificate. The phone sends nothing to it, `pointe node join` refuses it with
  the invite unspent, and a linked node refuses it too: the proxy's copy of the plain text stays empty.

Then the real thing: a Pointe relay (pointe/relay_server.py) in its own process, the hub turned to it with
`pointe link on --relay`, and a phone and a node that reach the hub only through it. Each waits for Allow on the hub
with the same four words on both sides, then works; the door answers nothing but the phone's and the node's routes, and
no TLS before 1.3; and after the relay restarts the node is linked again.
"""

import asyncio
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from door_rig import BytePipe, TlsTerminator  # noqa: E402
from page_rig import free_port  # noqa: E402
from test_integration_join import MACHINE, Box, Phone, local, until  # noqa: E402

sys.path.insert(0, str(ROOT))
from pointe import nodelink  # noqa: E402

pytestmark = pytest.mark.slow  # a real daemon and a real node


class DoorBox(Box):
    """The two machines of tests/test_integration_join.py, with the hub's door on a port of this test's own."""

    def __init__(self, root: Path):
        super().__init__(root)
        self.door_port, self.relay_port = free_port(), free_port()
        self.relay_state = root / "relay"

    def env(self, state: Path, port: int) -> dict:
        return {**super().env(state, port), "CLAUDE_VOICE_DOOR_PORT": str(self.door_port)}


def with_port(line: str, port: int) -> str:
    """The same invite or pairing line, dialled at another port: the client reaches the hub through the stand-in."""
    url = urllib.parse.urlsplit(line)
    query = dict(urllib.parse.parse_qsl(url.query))
    query["port"] = str(port)
    return urllib.parse.urlunsplit((url.scheme, url.netloc, url.path, urllib.parse.urlencode(query), ""))


def phone_invite(box: Box) -> str:
    """Settings → Phone's code, asked the way the page asks it: its cookie, on this machine."""
    page_key = (box.hub / "page_key").read_text().strip()
    request = urllib.request.Request(f"http://127.0.0.1:{box.hub_port}/voice/phone/invite", method="POST",
                                     data=json.dumps({"kind": "host", "host": "127.0.0.1"}).encode(),
                                     headers={"content-type": "application/json", "Cookie": f"pointe_local={page_key}"})
    with urllib.request.urlopen(request, timeout=30) as reply:
        return json.loads(reply.read())["link"]


def page_get(box: Box, path: str) -> dict:
    """A GET the page makes, with its cookie, on this machine."""
    page_key = (box.hub / "page_key").read_text().strip()
    request = urllib.request.Request(f"http://127.0.0.1:{box.hub_port}{path}", headers={"Cookie": f"pointe_local={page_key}"})
    with urllib.request.urlopen(request, timeout=30) as reply:
        return json.loads(reply.read())


def node_join(box: Box, invite: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / "pointe" / "node_cli.py"), "join", invite, "--name", MACHINE,
                           "--no-start"], env=box.env(box.node, box.node_port), capture_output=True, text=True, timeout=60)


async def start_hub(box: Box) -> str:
    token = secrets.token_hex(24)
    (box.hub / "token").write_text(token)
    (box.hub / "first-hello").write_text("")
    made = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from pointe import pair; "
                           "pair.setup('127.0.0.1', '127.0.0.1')", str(ROOT)],
                          env=box.env(box.hub, box.hub_port), capture_output=True, text=True, timeout=60)
    assert made.returncode == 0, made.stderr[-2000:]
    hub = box.start([sys.executable, "-I", str(ROOT / "tests" / "join_hub.py"), str(box.hub_port)], box.hub, box.hub_port,
                    "hub.log")
    await until("the hub answers", lambda: hub.poll() is None and local(box.hub_port, "/voice/health", token), 120)
    return token


def test_the_pin_holds_through_a_byte_pipe_and_a_proxy_that_ends_tls_is_refused():
    box = DoorBox(Path(tempfile.mkdtemp(prefix="pointe-door-")))
    try:
        asyncio.run(proof(box))
    except BaseException:
        print("---- hub.log\n" + box.log("hub.log") + "\n---- node.log\n" + box.log("node.log"))
        raise
    finally:
        box.stop()
        shutil.rmtree(box.root, ignore_errors=True)


async def proof(box: Box) -> None:
    token = await start_hub(box)
    pipe, proxy = BytePipe(("127.0.0.1", box.tls_port)).start(), TlsTerminator(("127.0.0.1", box.tls_port)).start()
    stop_call = asyncio.Event()
    try:
        await through(box, token, pipe, proxy, stop_call)
    finally:
        stop_call.set()
        pipe.stop()
        proxy.stop()


async def through(box: Box, token: str, pipe: BytePipe, proxy: TlsTerminator, stop_call: asyncio.Event) -> None:
    link = await asyncio.to_thread(phone_invite, box)

    # ---- the phone, through the proxy that ends TLS: it sees another certificate and sends nothing
    misled = Phone(with_port(link, proxy.port))
    assert misled.offered() != misled.fp, "the proxy shows its own certificate"
    assert await asyncio.to_thread(misled.ask, "/voice/phone/pair", {"code": misled.code}) == (
        0, "the certificate is not the paired one: nothing sent")
    assert proxy.connections >= 1 and proxy.seen == b"", "not a byte of the request reached the proxy"

    # ---- the phone, through the byte pipe: the hub's own certificate, end to end; it pairs and holds a call
    phone = Phone(with_port(link, pipe.port))
    assert phone.offered() == phone.fp, "the pipe passes the hub's own TLS: the pin matches"
    assert await asyncio.to_thread(phone.pair)
    assert (await asyncio.to_thread(phone.status))["connected"] is False
    ready = asyncio.Event()
    call = asyncio.create_task(phone.call(ready, stop_call))
    await asyncio.wait_for(ready.wait(), 20)
    await until("the hub has the call that came through the pipe",
                lambda: local(box.hub_port, "/voice/status", token).get("connected"), 20)

    # ---- a node: `pointe node join` refuses the proxy, the invite unspent; through the pipe it joins and links
    invite = local(box.hub_port, "/voice/hub/invite", token, {"name": MACHINE})["link"]
    refused = await asyncio.to_thread(node_join, box, with_port(invite, proxy.port))
    assert refused.returncode != 0 and "certificate" in (refused.stdout + refused.stderr), refused.stdout + refused.stderr
    assert proxy.seen == b"" and not (box.node / "node.json").exists()
    joined = await asyncio.to_thread(node_join, box, with_port(invite, pipe.port))
    assert joined.returncode == 0, joined.stdout + joined.stderr
    node_token = secrets.token_hex(24)
    (box.node / "token").write_text(node_token)
    node = box.start([sys.executable, str(ROOT / "pointe" / "node.py"), "serve", "--port", str(box.node_port)],
                     box.node, box.node_port, "node.log")
    (box.node / "daemon.pid").write_text(str(node.pid))
    await until("the node is linked to the hub through the pipe",
                lambda: any(n.get("online") for n in local(box.hub_port, "/voice/hub/nodes", token)["nodes"]), 60)
    await until("the node hears the call is up",
                lambda: local(box.node_port, "/voice/status", node_token).get("connected"), 20)

    # ---- the same paired node, sent through the proxy: refused by the pin, and it says why
    node.terminate()
    node.wait(10)
    config = json.loads((box.node / "node.json").read_text())
    config["hub"]["port"] = proxy.port
    (box.node / "node.json").write_text(json.dumps(config))
    node = box.start([sys.executable, str(ROOT / "pointe" / "node.py"), "serve", "--port", str(box.node_port)],
                     box.node, box.node_port, "node-proxy.log")
    (box.node / "daemon.pid").write_text(str(node.pid))
    said = await until("the node refuses the proxy's certificate",
                       lambda: "not the one paired" in str(local(box.node_port, "/voice/status", node_token).get("link_error")), 30)
    assert said and proxy.seen == b"", "the node sent the proxy nothing"
    assert (box.node / "node_keys").exists() and any((box.node / "node_keys").iterdir()), "a refusal keeps the key"

    # ---- what the pipe carried: TLS records only, never the code or a request in plain text
    carried = bytes(pipe.seen)
    assert carried[:1] == b"\x16", "the first byte is a TLS handshake record"
    assert phone.code.encode() not in carried and b"/voice/" not in carried and b"Bearer" not in carried
    assert phone.key.encode() not in carried
    stop_call.set()
    await asyncio.wait_for(call, 5)


def start_relay(box: DoorBox) -> subprocess.Popen:
    return box.start([sys.executable, "-I", str(ROOT / "pointe" / "relay_server.py"), "serve", "--port",
                      str(box.relay_port), "--state", str(box.relay_state)], box.relay_state, 0, "relay.log")


def test_a_phone_and_a_node_reach_the_hub_only_through_a_relay_and_each_waits_for_allow():
    box = DoorBox(Path(tempfile.mkdtemp(prefix="pointe-relay-")))
    try:
        asyncio.run(relayed(box))
    except BaseException:
        print("---- hub.log\n" + box.log("hub.log") + "\n---- node.log\n" + box.log("node.log")
              + "\n---- relay.log\n" + box.log("relay.log"))
        raise
    finally:
        box.stop()
        shutil.rmtree(box.root, ignore_errors=True)


def link_state(box: DoorBox, token: str) -> dict:
    return local(box.hub_port, "/voice/link", token)


async def relayed(box: DoorBox) -> None:
    box.relay_state.mkdir(mode=0o700)
    relay = start_relay(box)
    await until("the relay answers its health check",
                lambda: subprocess.run([sys.executable, "-I", str(ROOT / "pointe" / "relay_server.py"), "health", "--port",
                                        str(box.relay_port)], capture_output=True, timeout=10).returncode == 0, 30)
    line = subprocess.run([sys.executable, "-I", str(ROOT / "pointe" / "relay_server.py"), "line", "--host", "127.0.0.1",
                           "--port", str(box.relay_port), "--state", str(box.relay_state)],
                          capture_output=True, text=True, timeout=30).stdout.strip()
    assert line.startswith("pointe://relay?") and "admit=" in line
    assert "admit=" not in box.log("relay.log"), "the admission secret is never logged"
    token = await start_hub(box)

    # ---- `pointe link on --relay`: the running hub follows it, and dials the relay
    turned = subprocess.run([sys.executable, "-I", str(ROOT / "pointe" / "link_cli.py"), "on", "--relay", line],
                            env=box.env(box.hub, box.hub_port), capture_output=True, text=True, timeout=60)
    assert turned.returncode == 0 and "Linked through the relay" in turned.stdout, turned.stdout + turned.stderr
    await until("the hub is online on the relay", lambda: link_state(box, token)["relay"]["state"] == "online", 30)
    door_fp = link_state(box, token)["door"]["fingerprint"]

    # ---- the phone: its code carries the relay's route with the door's own fingerprint
    link = await asyncio.to_thread(phone_invite, box)
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(link).query))
    [route] = nodelink.decode_routes(query["r"])
    assert route == {"kind": "relay", "host": "127.0.0.1", "port": box.relay_port, "fp": door_fp} and door_fp != query["fp"]
    phone = Phone(link)
    phone.port, phone.fp = route["port"], route["fp"]  # away from home: only the relay reaches the hub
    assert phone.offered() == door_fp, "through the relay, the TLS is the hub door's own"
    status, paired = await asyncio.to_thread(phone.ask, "/voice/phone/pair", {"code": phone.code, "device": "Test iPhone"})
    assert status == 200 and paired["waiting"] is True and paired["words"] == nodelink.words(paired["key"]), paired
    phone.key = paired["key"]
    seen = await asyncio.to_thread(page_get, box, "/voice/phone/invite")
    assert seen["paired"]["address"] == "127.0.0.1", "counted by the address the relay saw, not as the relay"

    # ---- waiting: the key opens nothing yet, and the hub shows the same words
    status, said = await asyncio.to_thread(phone.ask, "/voice/status")
    assert status == 403 and said["waiting"] and said["words"] == paired["words"], (status, said)
    import websockets.exceptions

    with pytest.raises(websockets.exceptions.ConnectionClosed) as closed:
        await phone.call(asyncio.Event(), asyncio.Event())
    assert closed.value.rcvd.code == 4403 and closed.value.rcvd.reason == paired["words"], "the call says why: the words"
    [waits] = link_state(box, token)["waiting"]
    assert waits["kind"] == "phone" and waits["words"] == paired["words"] and waits["name"] == "Test iPhone"
    assert local(box.hub_port, "/voice/status", token)["link_waiting"][0]["words"] == paired["words"]

    # ---- the door answers only the phone's and the node's routes, and only TLS 1.3
    assert (await asyncio.to_thread(phone.ask, "/voice"))[0] == 404, "no page through the door"
    assert (await asyncio.to_thread(phone.ask, "/voice/link"))[0] == 404, "no owner route through the door"
    import socket
    import ssl

    old = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    old.check_hostname, old.verify_mode, old.maximum_version = False, ssl.CERT_NONE, ssl.TLSVersion.TLSv1_2
    with pytest.raises((ssl.SSLError, ConnectionError)):
        with socket.create_connection(("127.0.0.1", box.relay_port), timeout=5) as raw, old.wrap_socket(raw):
            pass

    # ---- Allow, on the hub: the phone's key works, and its call comes through the relay
    assert local(box.hub_port, "/voice/link/allow", token, {"kind": "phone", "id": waits["id"]})["ok"]
    assert (await asyncio.to_thread(phone.status))["connected"] is False
    stop_call, ready = asyncio.Event(), asyncio.Event()
    call = asyncio.create_task(phone.call(ready, stop_call))
    await asyncio.wait_for(ready.wait(), 20)
    await until("the hub has the call that came through the relay",
                lambda: local(box.hub_port, "/voice/status", token).get("connected"), 20)
    stop_call.set()
    await asyncio.wait_for(call, 5)

    # ---- a node whose direct route does not answer: it joins through the relay, waits, is allowed, links
    invite = local(box.hub_port, "/voice/hub/invite", token, {"name": MACHINE})["link"]
    joined = await asyncio.to_thread(node_join, box, with_port(invite, free_port()))  # nothing listens there
    assert joined.returncode == 0 and "Allow this machine" in joined.stdout, joined.stdout + joined.stderr
    node_key = next((box.node / "node_keys").iterdir()).read_text().strip()
    assert nodelink.words(node_key) in joined.stdout
    node_token = secrets.token_hex(24)
    (box.node / "token").write_text(node_token)
    node = box.start([sys.executable, str(ROOT / "pointe" / "node.py"), "serve", "--port", str(box.node_port)],
                     box.node, box.node_port, "node.log")
    (box.node / "daemon.pid").write_text(str(node.pid))
    await until("the node says it waits for Allow",
                lambda: "waiting for Allow" in str(local(box.node_port, "/voice/status", node_token).get("link_error")), 30)
    [waits] = link_state(box, token)["waiting"]
    assert waits["kind"] == "node" and waits["words"] == nodelink.words(node_key)
    assert local(box.hub_port, "/voice/link/allow", token, {"kind": "node", "id": waits["id"]})["ok"]
    await until("the node links through the relay once allowed",
                lambda: local(box.node_port, "/voice/status", node_token).get("route") == "relay", 30)
    assert any(n.get("online") for n in local(box.hub_port, "/voice/hub/nodes", token)["nodes"])

    # ---- the relay restarts: the hub dials it again, and the node is linked again within 45 s
    relay.terminate()
    relay.wait(10)
    await until("the hub sees the relay go", lambda: link_state(box, token)["relay"]["state"] != "online", 30)
    relay = start_relay(box)
    await until("the node is linked again after the relay restarts",
                lambda: local(box.node_port, "/voice/status", node_token).get("route") == "relay"
                and link_state(box, token)["relay"]["state"] == "online", 45)
    assert link_state(box, token)["door"]["fingerprint"] == door_fp


if __name__ == "__main__":  # pragma: no cover
    sys.exit(pytest.main([__file__, "--runslow", "-q", *sys.argv[1:]]))
