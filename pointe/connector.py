"""The Pointe connector: runs where agents live (a Kubernetes cluster, a VM), dials out to a Pointe hub, and carries the
hub's connections to the agent addresses its owner lists, and to nothing else (agent_fleet.py, docs/fleets.md). Usage:

  pointe-connector serve    run: enrol, link, carry streams, until stopped
  pointe-connector alive    exit 0 while the process runs its loop, linked or not (a liveness probe)

Configured by its environment:
  POINTE_JOIN         the fleet line `pointe add fleet` wrote into the Secret (pointe://fleet?...), a lasting secret
  POINTE_TARGETS      a file of name=host:port lines (the ConfigMap): the only places it ever dials (/etc/pointe/targets)
  POINTE_NAME         this instance's name on the hub (default: the host name, the pod's name in Kubernetes)
  HTTPS_PROXY         a forward proxy to reach the hub through (CONNECT); the hub's certificate is pinned inside it

It holds no agent token and no vendor key, keeps its key in memory only (a restarted pod enrols again), and logs names
and sizes, never what passes.
"""

import asyncio
import contextlib
import json
import os
import socket
import sys
import time
from pathlib import Path

import urllib.request

import aiohttp

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pointe import nodelink  # noqa: E402

ALIVE = Path(os.environ.get("POINTE_ALIVE_FILE") or "/tmp/pointe-connector-alive")
CHECK_SECS = 30.0
MAX_STREAMS = 64
MAX_BUFFER = 1 << 20
CHUNK = 64 << 10


def log(line: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {line}", file=sys.stderr, flush=True)


def read_targets(path: Path) -> dict[str, tuple[str, int]]:
    from pointe.agent_fleet import parse_targets  # the one parser the hub and `pointe add fleet` use

    lines = [l for l in path.read_text().splitlines() if l.strip() and not l.lstrip().startswith("#")]
    return {name: (t["host"], t["port"]) for name, t in parse_targets(lines).items()}


class Refused(Exception):
    """The hub answered and said no for now (a full fleet, a name in use): tried again later, not as unreachable."""


class Revoked(Exception):
    """The hub refused the fleet's token: it was rotated, or the fleet removed. A new manifest is needed."""


class Connector:
    def __init__(self, join: str, targets: dict[str, tuple[str, int]], name: str, backoff=nodelink.backoff):
        self.join, self.targets, self.name, self.backoff = nodelink.parse_fleet_line(join), targets, name, backoff
        self.identity: dict | None = None  # {id, key, hub}: in memory only
        self.ws = None
        self.streams: dict[int, asyncio.StreamWriter] = {}
        self.up: dict[str, bool] = {}
        self.linked = asyncio.Event()
        self.route = 0  # which of routes() the link dials: the next one after a failed link
        self.closing: set[int] = set()  # streams the hub closed while their dial was still on its way
        self.dialing: set[int] = set()

    def routes(self) -> list[dict]:
        j = self.join
        return [{"kind": "direct", "host": j["host"], "port": j["port"], "fp": j["fp"]}, *j["routes"]]

    def _session(self) -> aiohttp.ClientSession:
        return aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=10))

    @staticmethod
    def proxy(host: str) -> str | None:
        """The forward proxy for the hub at `host`, from HTTPS_PROXY and NO_PROXY as the cluster sets them, given to the
        enrolment and to the link alike (aiohttp would look up none for a wss:// address). An https:// proxy is not
        supported: the connector says so instead of dialling around it."""
        found = urllib.request.getproxies().get("https")
        if not found or urllib.request.proxy_bypass(host):
            return None
        if not found.startswith("http://"):
            raise ValueError(f"HTTPS_PROXY {found.split('@')[-1]}: only an http:// proxy is supported (CONNECT)")
        return found

    async def enroll(self) -> None:
        body = {"token": self.join["token"], "name": self.name, "meta": {"targets": sorted(self.targets)}}
        last = None
        for route in self.routes():
            try:
                async with self._session() as http, http.post(
                        f"https://{_netloc(route['host'], route['port'])}/voice/enroll", json=body,
                        proxy=self.proxy(route["host"]),
                        ssl=aiohttp.Fingerprint(bytes.fromhex(route["fp"])), timeout=aiohttp.ClientTimeout(total=20)) as r:
                    text = await r.text()
                    if r.status == 403:  # the token itself is refused; a full fleet (429) is tried again later
                        raise Revoked(text.strip())
                    if r.status != 200:
                        raise Refused(f"the hub refused: {text.strip()[:200]}")
                    got = json.loads(text)
                    self.identity = {"id": got["id"], "key": got["key"], "hub": got["hub"]}
                    self.route = self.routes().index(route)
                    # A strict fleet's Allow lists these words for each waiting instance: the owner compares them
                    log(f"enrolled in {got['fleet']} as {self.name}; its words on the hub: {nodelink.words(got['key'])}")
                    return
            except aiohttp.ServerFingerprintMismatch:
                raise ConnectionError(f"the hub at {route['host']} shows another certificate than the line: nothing sent")
            except (aiohttp.ClientError, OSError, asyncio.TimeoutError) as e:
                last = e
        raise ConnectionError(f"cannot reach the hub ({type(last).__name__})")

    async def run(self) -> None:
        keeper = asyncio.create_task(self._keep_alive())
        try:
            await self._run()
        finally:
            keeper.cancel()

    async def _keep_alive(self) -> None:
        """The liveness file says the process runs its loop, linked or not: a hub that sleeps is not a reason for the
        cluster to kill and replace the pod (each replacement is a new instance, and a notice on the hub)."""
        while True:
            _alive()
            await asyncio.sleep(10)

    async def _run(self) -> None:
        attempt = 0
        while True:
            try:
                if self.identity is None:
                    await self.enroll()
                welcomed = await self._link()
            except Revoked as e:
                log(f"the hub refused this fleet's token ({e}): a new manifest from pointe add fleet is needed")
                raise
            except (Refused, ConnectionError, OSError, aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError, TypeError) as e:
                log(f"{e or type(e).__name__}; trying again")
                welcomed = False
                self.route = (self.route + 1) % len(self.routes())  # the next route, the next time
            attempt = 0 if welcomed else attempt + 1
            await asyncio.sleep(self.backoff(attempt))

    async def _link(self) -> bool:
        ident = self.identity
        route = self.routes()[self.route % len(self.routes())]
        async with self._session() as http, http.ws_connect(
                f"wss://{_netloc(route['host'], route['port'])}/voice/connector", proxy=self.proxy(route["host"]),
                ssl=aiohttp.Fingerprint(bytes.fromhex(route["fp"])), max_msg_size=CHUNK + 1024, heartbeat=20) as ws:
            first = await ws.receive(timeout=10)
            if first.type != aiohttp.WSMsgType.TEXT:
                raise ConnectionError(f"the hub closed the link before its challenge ({ws.close_code})")
            challenge = json.loads(first.data)
            if challenge.get("hub") != ident["hub"]:
                raise ConnectionError("another hub answers at that address")
            await ws.send_str(json.dumps({"t": "hello", "id": ident["id"],
                                          "auth": nodelink.answer(ident["key"], challenge["nonce"], ident["hub"])}))
            welcome = await ws.receive(timeout=10)
            if welcome.type != aiohttp.WSMsgType.TEXT:
                if ws.close_code == 4401:
                    self.identity = None  # removed on the hub (a day unseen, or the token rotated): enrol again
                raise ConnectionError(f"the hub closed the link ({ws.close_code})")
            self.ws = ws
            self.linked.set()
            log("linked")
            checker = asyncio.create_task(self._check_targets())
            try:
                async for msg in ws:
                    _alive()
                    if msg.type == aiohttp.WSMsgType.TEXT:
                        await self._control(json.loads(msg.data))
                    elif msg.type == aiohttp.WSMsgType.BINARY and len(msg.data) >= 4:
                        self._data(int.from_bytes(msg.data[:4], "big"), msg.data[4:])
            finally:
                checker.cancel()
                self.ws = None
                self.closing = set()
                self.linked.clear()
                for writer in self.streams.values():
                    writer.close()
                self.streams = {}
            if ws.close_code == 4401:
                self.identity = None
            log(f"unlinked ({ws.close_code})")
            return True

    async def _check_targets(self) -> None:
        """Each listed target, reached or not, told to the hub at the link and every CHECK_SECS; all at once, so many
        targets that do not answer take 5 seconds, not 5 each."""
        async def reach(name: str, host: str, port: int) -> None:
            try:
                _, w = await asyncio.wait_for(asyncio.open_connection(host, port), 5)
                w.close()
                self.up[name] = True
            except (OSError, asyncio.TimeoutError):
                self.up[name] = False

        while True:
            await asyncio.gather(*(reach(n, h, p) for n, (h, p) in self.targets.items()))
            if self.ws is not None:
                await self.ws.send_str(json.dumps({"t": "targets", "targets": [{"name": n, "up": u} for n, u in self.up.items()]}))
            await asyncio.sleep(CHECK_SECS)

    async def _control(self, frame: dict) -> None:
        t, sid = frame.get("t"), frame.get("sid")
        if t == "open" and isinstance(sid, int):
            asyncio.create_task(self._open(sid, str(frame.get("target"))))
        elif t == "close" and sid in self.streams:
            self.streams.pop(sid).close()
        elif t == "close" and sid in self.dialing:
            self.closing.add(sid)  # its dial is still on its way: it is dropped when it lands

    async def _open(self, sid: int, target: str) -> None:
        ws = self.ws
        if target not in self.targets:  # whatever the hub says: only what this cluster's owner listed
            log(f"refused a stream to {target!r}: not a listed target")
            return await ws.send_str(json.dumps({"t": "failed", "sid": sid, "why": "not a listed target"}))
        if len(self.streams) >= MAX_STREAMS:
            return await ws.send_str(json.dumps({"t": "failed", "sid": sid, "why": "too many streams"}))
        host, port = self.targets[target]
        self.dialing.add(sid)
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 10)
        except (OSError, asyncio.TimeoutError) as e:
            self.dialing.discard(sid)
            self.closing.discard(sid)
            with contextlib.suppress(Exception):
                await ws.send_str(json.dumps({"t": "failed", "sid": sid, "why": f"{target} does not answer ({type(e).__name__})"}))
            return
        # Stream ids start again on each link: a dial that lands after its link went, or after the hub closed it, is
        # never wired into the new link's stream of the same id.
        self.dialing.discard(sid)
        if self.ws is not ws or sid in self.closing:
            self.closing.discard(sid)
            writer.close()
            return
        sent = 0
        try:
            self.streams[sid] = writer
            await ws.send_str(json.dumps({"t": "opened", "sid": sid}))
            while data := await reader.read(CHUNK):
                sent += len(data)
                await ws.send_bytes(sid.to_bytes(4, "big") + data)
        except (ConnectionError, OSError, RuntimeError):
            pass
        finally:
            if self.streams.pop(sid, None) is not None:
                writer.close()
                with contextlib.suppress(Exception):
                    await ws.send_str(json.dumps({"t": "close", "sid": sid}))

    def _data(self, sid: int, data: bytes) -> None:
        writer = self.streams.get(sid)
        if writer is None:
            return
        writer.write(data)
        if writer.transport.get_write_buffer_size() > MAX_BUFFER:  # the target does not read: the stream ends
            self.streams.pop(sid).close()
            asyncio.ensure_future(self.ws.send_str(json.dumps({"t": "close", "sid": sid})))


def _alive() -> None:
    with contextlib.suppress(OSError):
        ALIVE.write_text(str(time.time()))


def _netloc(host: str, port: int) -> str:
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def main(argv: list[str]) -> int:
    command = argv[0] if argv else "serve"
    if command == "alive":
        try:
            return 0 if time.time() - float(ALIVE.read_text()) < 60 else 1
        except (OSError, ValueError):
            return 1
    if command != "serve":
        print(__doc__.strip())
        return 2
    join = os.environ.get("POINTE_JOIN", "")
    try:
        targets = read_targets(Path(os.environ.get("POINTE_TARGETS") or "/etc/pointe/targets"))
        connector = Connector(join, targets, os.environ.get("POINTE_NAME") or socket.gethostname())
    except (OSError, ValueError) as e:
        log(f"cannot start: {e}")
        return 2
    log(f"targets: {', '.join(sorted(targets))}")
    try:
        asyncio.run(connector.run())
    except Revoked:
        return 3
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
