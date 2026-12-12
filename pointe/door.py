"""The door: the hub's listener for a route a third party carries (the Pointe relay; later Tailscale Funnel's raw TCP).

It listens on loopback only (DOOR_PORT), and whatever carries a client to it passes bytes: the client's TLS ends here,
pinned by the fingerprint its join code holds. So it differs from the private listener (remote.py) in what a stranger
who reaches it can learn and do:
- its own certificate, EC P-256, named `pointe` and nothing else: no Wi-Fi address, no Tailscale name;
- TLS 1.3 only;
- the phone app's routes (its key), the node link, and the two pairing posts. Everything else is 404: no page, no
  browser pairing link, nothing for a cookie.
- a phone or machine that pairs through it waits for Allow on the hub (`waiting`, phone_pairing.py and hub_nodes.py).

Files: door/cert.pem and door/key.pem (made once by `pointe link on`, kept by `link off` so a pin outlives it), and
link.json, which says which carrier is on. relay_client.py dials the relay and joins each client to this listener.
"""

import asyncio
import contextlib
import json
import ssl
from pathlib import Path

from loguru import logger

from pointe import relay_server
from pointe.nodelink import decode_routes, encode_routes  # noqa: F401  (the join code's `r`: pair.py, node_cli.py)
from pointe import remote
from pointe.remote import DOOR_PORT, _bind_on

LOOPBACK = "127.0.0.1"
CERT_NAME = "pointe"
# (host, port) of the relay link's own end of its connection to this listener -> the client's address, as the relay
# named it on the hub's authenticated control link (relay_client.RelayLink.peers). Never read from anything the client
# sends; a connection from another loopback address (127.0.0.2, bound by a local program) never matches.
PEERS: dict[tuple, str] = {}

# What a stranger may reach through the door. The phone's own routes are guards.phone_path's, opened by its key.
DOOR_PATHS = {"/voice/node", "/voice/node/pair", "/voice/phone/pair", "/voice/connector", "/voice/enroll"}


def cert_paths(state_dir: Path) -> tuple[Path, Path]:
    return state_dir / "door" / "cert.pem", state_dir / "door" / "key.pem"


def ensure_certificate(state_dir: Path) -> str:
    """The door's certificate, made once; its fingerprint."""
    cert, key = cert_paths(state_dir)
    if not (cert.exists() and key.exists()):
        relay_server.make_certificate(cert, key, CERT_NAME)
    return relay_server.cert_fingerprint(cert)


def fingerprint(state_dir: Path) -> str | None:
    cert, _ = cert_paths(state_dir)
    try:
        return relay_server.cert_fingerprint(cert)
    except (OSError, ValueError):
        return None


def config(state_dir: Path) -> dict:
    try:
        got = json.loads((state_dir / "link.json").read_text())
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def routes(state_dir: Path) -> list[dict]:
    """The routes through the door, for a join code and a paired client: each with the door's own fingerprint, since a
    client pins per route. Empty while no carrier is on."""
    fp, relay = fingerprint(state_dir), config(state_dir).get("relay")
    if not fp or not isinstance(relay, dict) or not isinstance(relay.get("host"), str):
        return []
    found = [{"kind": "relay", "host": relay["host"], "port": int(relay.get("port") or 443), "fp": fp}]
    try:  # one the codes could not carry is left out: a code that every client refuses would break direct pairing too
        return decode_routes(encode_routes(found))
    except (ValueError, TypeError):
        return []


def on_door(scope) -> bool:
    """By the port that accepted the connection, as remote.Remote.on_tls_listener: a header is the caller's to forge."""
    return (scope.get("server") or (None, 0))[1] == remote.DOOR_PORT


def client_of(scope) -> str:
    """Whose request this is, for limits and the owner's lines: off the door, the socket's address as before; through
    the relay, the client's own address the relay named, else the relay as one client."""
    client = (scope.get("client") or ("", 0))
    if not on_door(scope):
        return str(client[0] or "")
    from pointe.hub_nodes import DOOR

    return PEERS.get((client[0], client[1]), DOOR)


def door_path(path: str) -> bool:
    from pointe.guards import phone_path

    return path in DOOR_PATHS or phone_path(path)


class DoorGuard:
    """Outside every other guard: on the door, a path that is not the phone's, a node's or a pairing post is 404."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket") and on_door(scope) and not door_path(scope["path"]):
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            body = b"not found"
            await send({"type": "http.response.start", "status": 404,
                        "headers": [(b"content-type", b"text/plain"), (b"content-length", str(len(body)).encode())]})
            return await send({"type": "http.response.body", "body": body})
        await self.app(scope, receive, send)


class Door:
    """The listener, served by the daemon's own app for as long as a carrier is on (link.json) and the certificate is
    there. A change to either restarts it at the next liveness round."""

    def __init__(self, state_dir: Path):
        self.state_dir = state_dir
        self.problem: str | None = None
        self._app = None
        self._server = None
        self._task: asyncio.Task | None = None
        self._seen = self._on_disk()

    def _on_disk(self) -> list:
        found = []
        for path in (self.state_dir / "link.json", *cert_paths(self.state_dir), self.state_dir / "door" / "relay_admit"):
            try:
                st = path.stat()
                found.append((st.st_ino, st.st_mtime_ns, st.st_size))
            except OSError:
                found.append(None)
        return found

    def changed(self) -> bool:
        return self._on_disk() != self._seen

    @property
    def enabled(self) -> bool:
        cert, key = cert_paths(self.state_dir)
        return bool(config(self.state_dir)) and cert.exists() and key.exists()

    @property
    def listening(self) -> bool:
        return bool(self._server is not None and self._server.started)

    def status(self) -> dict:
        return {"on": self.enabled, "listening": self.listening, "port": DOOR_PORT, "problem": self.problem,
                "fingerprint": fingerprint(self.state_dir)}

    def start(self, app) -> None:
        self._app = app
        self._seen = self._on_disk()
        if not self.enabled:
            return
        import uvicorn

        class Quiet(uvicorn.Server):
            def capture_signals(self):  # the main server owns Ctrl-C and SIGTERM
                return contextlib.nullcontext()

        from pointe import nodelink
        from pointe.listener import ClosedOnce

        cert, key = cert_paths(self.state_dir)
        settings = uvicorn.Config(app, host=LOOPBACK, port=DOOR_PORT, log_level="warning", lifespan="off",
                                  ws=ClosedOnce, proxy_headers=False, access_log=False, ssl_certfile=str(cert), ssl_keyfile=str(key),
                                  ws_max_size=nodelink.MAX_FRAME_BYTES)
        try:
            settings.load()
            settings.ssl.minimum_version = ssl.TLSVersion.TLSv1_3
            sock = _bind_on(LOOPBACK, DOOR_PORT)
        except (OSError, ssl.SSLError) as e:
            self.problem = f"could not listen on {LOOPBACK} port {DOOR_PORT}: {getattr(e, 'strerror', None) or e}"
            logger.warning(f"door: {self.problem}")
            return
        self.problem = None
        self._server = Quiet(settings)
        self._task = asyncio.create_task(self._run(self._server, sock))

    async def _run(self, server, sock) -> None:
        try:
            await server.serve(sockets=[sock])
        except (Exception, SystemExit) as e:  # noqa: BLE001  the door ending never ends the daemon
            self.problem = f"the door listener stopped ({type(e).__name__})"
            logger.warning(f"door: {self.problem}")
        finally:
            sock.close()

    async def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._task is not None:
            _, pending = await asyncio.wait([self._task], timeout=5)
            for task in pending:
                task.cancel()
        self._server, self._task = None, None

    async def restart(self) -> None:
        await self.stop()
        if self._app is not None:
            self.start(self._app)


def install(door: Door, link, app) -> None:
    """The door and the relay link run for the life of the main server. In daemon.py, after the lifespan is set."""
    from contextlib import asynccontextmanager

    previous = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(_app):
        door.start(app)
        link.start()
        try:
            async with previous(_app):
                yield
        finally:
            await link.stop()
            await door.stop()

    app.router.lifespan_context = lifespan


def install_routes(app, door: Door, link, phones, hub, fleets=None) -> None:
    """The owner's routes for the door: what it and the relay link are doing, and Allow or Deny for a phone or machine
    that paired through it. On this machine only (the page, the Mac app, `pointe link`): never over a TLS listener,
    where a stranger could be the one asking."""
    from fastapi import Request
    from fastapi.responses import PlainTextResponse

    from pointe.remote import Remote

    refused = PlainTextResponse("forbidden", status_code=403)

    def owner(request: Request) -> bool:
        return not Remote.on_tls_listener(request.scope)

    def waiting() -> list[dict]:  # fleets: the connectors of a fleet that allows each instance (agent_fleet.py)
        return sorted([*phones.waiting(), *hub.waiting(), *(fleets.waiting() if fleets else [])], key=lambda w: w["since"])

    def decide(kind: str, which: str, allow: bool):
        if kind == "connector" and fleets is not None:
            return fleets.allow(which) if allow else fleets.deny(which)
        return None

    async def chosen(request: Request) -> tuple[str, str]:
        try:
            body = await request.json()
        except ValueError:
            body = {}
        body = body if isinstance(body, dict) else {}
        return str(body.get("kind") or ""), str(body.get("id") or "")

    @app.get("/voice/link")
    async def link_status(request: Request):
        if not owner(request):
            return refused
        return {"door": door.status(), "relay": link.status(), "routes": routes(door.state_dir), "waiting": waiting()}

    @app.post("/voice/link/allow")
    async def link_allow(request: Request):
        if not owner(request):
            return refused
        kind, which = await chosen(request)
        done = phones.allow(which) if kind == "phone" else hub.allow(which) if kind == "node" else bool(decide(kind, which, True))
        if not done:
            return PlainTextResponse("nothing with that id waits for Allow", status_code=404)
        logger.info(f"door: {kind} {which} allowed")
        return {"ok": True, "waiting": waiting()}

    @app.post("/voice/link/deny")
    async def link_deny(request: Request):
        if not owner(request):
            return refused
        kind, which = await chosen(request)
        waits = any(w["kind"] == kind and w["id"] == which for w in waiting())
        done = waits and (phones.unpair(which) if kind == "phone" else await hub.deny(which) if kind == "node"
                          else bool(decide(kind, which, False)))
        if not done:
            return PlainTextResponse("nothing with that id waits for Allow", status_code=404)
        logger.info(f"door: {kind} {which} denied, and its key deleted")
        return {"ok": True, "waiting": waiting()}


async def follow(door: Door, link) -> None:
    """Each liveness round: `pointe link on` or `off` changed the files, so the door and the relay link follow."""
    if door.changed():
        await door.restart()
        await link.restart()
        logger.info(f"door follows the link settings on disk: {'on' if door.enabled else 'off'}")
