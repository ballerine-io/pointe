"""Agent fleets: a connector in a cluster dials out to this hub and carries the hub's connections to the agent Services
its owner lists (docs/fleets.md). Nothing dials into the cluster, and the agents are not changed.

- A fleet has a name, a fixed list of targets (name -> host:port inside the cluster), a loopback port on this hub per
  target, and a reusable enrolment token, kept here only as its SHA-256. `pointe add fleet` makes it and writes the
  Kubernetes manifest: one connector Deployment, its token in a Secret, its targets in a ConfigMap.
- Each connector pod enrols with the token (POST /voice/enroll) and gets an instance id and a key of its own; at most
  MAX_INSTANCES per fleet, and an instance not seen for a day is removed. A new instance is a notice, not an Allow.
- The connector holds one WebSocket (/voice/connector): the node's handshake (challenge, HMAC over the nonce and the
  hub's id, welcome), then JSON text frames for control and binary frames for data, each 4 bytes of stream id then at
  most CHUNK bytes. The hub opens a stream to a target by name; the connector dials only a target on its own list.
- An agent added as fleet://<fleet>/<target> is dialled at http://127.0.0.1:<that target's port>: the listener there
  answers only this process (the daemon's own adapters) and joins each connection to a stream through the oldest live
  instance of the fleet.
"""

import asyncio
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from loguru import logger

from pointe import nodelink

MAX_INSTANCES = 4
RECONNECT_SECS = 300.0  # an allowed instance unlinked for less is reconnecting, not replaced
NOTICES = 20  # the newest kept, as many as `pointe fleet list` shows
UNSEEN_SECS = 24 * 3600.0
MAX_STREAMS = 64
MAX_BUFFER = 1 << 20  # bytes waiting for one stream's slow side: over this, the stream is closed
CHUNK = 64 << 10
OPEN_SECS = 10.0
ENROLL_PATH = "/voice/enroll"
CONNECTOR_PATH = "/voice/connector"
CLOSE_UNAUTHORIZED, CLOSE_ALREADY, CLOSE_BAD_HELLO = 4401, 4409, 4400
TELL_SECS = 2.0  # a connector that takes no close in this long is let go
MAX_WAITING, MAX_WAITING_PER_ADDRESS, HELLO_BYTES = 32, 8, 4096  # before a connector's key is proven
SERVING: dict[str, int] = {}  # "fleet/target" -> the loopback port this process serves it on now (dial_url)
NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?")  # a fleet's or a target's name: a DNS label
TARGET = re.compile(r"(?P<name>[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?)=(?P<host>[A-Za-z0-9](?:[A-Za-z0-9.-]{0,252}))"
                    r":(?P<port>\d{1,5})")


def parse_targets(items: list[str]) -> dict[str, dict]:
    """`name=host:port` each (as `pointe add fleet --target` and the connector's ConfigMap write them). ValueError."""
    out = {}
    for item in items:
        m = TARGET.fullmatch(item.strip())
        if not m or not 0 < int(m["port"]) < 65536:
            raise ValueError(f"{item!r}: a target is name=host:port, such as ace=openclaw-ace.agents.svc:18789")
        if m["name"] in out:
            raise ValueError(f"the target {m['name']} is named twice")
        out[m["name"]] = {"host": m["host"].lower().rstrip("."), "port": int(m["port"])}
    if not out or len(out) > 32:
        raise ValueError("a fleet needs one target at least, and at most 32")
    return out


def _options(options) -> dict:
    """The manifest's options a fleet keeps, so a rotate writes the same manifest: namespace, image, proxy."""
    options = options if isinstance(options, dict) else {}
    return {k: str(options[k])[:200] for k in ("namespace", "image", "proxy") if isinstance(options.get(k), str)}


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Fleets:
    """fleets.json (0600): fleets by name, each {token: sha256, targets: {name: {host, port, local}}, created}, and
    instances by id, each {fleet, name, key, enrolled, seen, address}. The key is a node key: it proves the link."""

    def __init__(self, state_dir: Path, clock=time.time):
        self.path, self._clock = state_dir / "fleets.json", clock
        self.fleets: dict[str, dict] = {}
        self.instances: dict[str, dict] = {}
        self.notices: list[str] = []
        self.load()

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            data = {}
        self.fleets = data.get("fleets") if isinstance(data.get("fleets"), dict) else {}
        self.instances = data.get("instances") if isinstance(data.get("instances"), dict) else {}

    def save(self) -> None:
        old = os.umask(0o077)
        try:
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps({"fleets": self.fleets, "instances": self.instances}) + "\n")
            tmp.replace(self.path)
        finally:
            os.umask(old)

    def add(self, name: str, targets: dict[str, dict], options: dict | None = None, strict: bool = False) -> str:
        """A new fleet and its enrolment token, returned once. ValueError for a bad or taken name."""
        if not NAME.fullmatch(name or ""):
            raise ValueError("a fleet's name is lowercase letters, digits and hyphens, such as prod")
        if name in self.fleets:
            raise ValueError(f"a fleet called {name} exists: pointe fleet rotate {name} for a new token, or "
                             f"pointe fleet remove {name}")
        token = secrets.token_hex(32)
        self.fleets[name] = {"token": _digest(token), "created": self._clock(), "options": _options(options),
                             "strict": bool(strict),
                             "targets": {t: {**where, "local": _free_port()} for t, where in targets.items()}}
        self.save()
        return token

    def rotate(self, name: str, options: dict | None = None) -> str:
        """A new token for the fleet: the old one enrols nothing more, and every instance enrols again. `options`:
        manifest options given with the rotate, kept for the next one."""
        if name not in self.fleets:
            raise KeyError(name)
        token = secrets.token_hex(32)
        self.fleets[name]["token"] = _digest(token)
        self.fleets[name]["options"] = {**self.fleets[name].get("options", {}), **_options(options)}
        self.instances = {i: v for i, v in self.instances.items() if v["fleet"] != name}
        self.save()
        return token

    def remove(self, name: str) -> bool:
        if self.fleets.pop(name, None) is None:
            return False
        self.instances = {i: v for i, v in self.instances.items() if v["fleet"] != name}
        self.save()
        return True

    def fleet_of(self, token) -> str | None:
        if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{64}", token):
            return None
        offered, found = _digest(token).encode(), None
        for name, fleet in self.fleets.items():  # each compared in full, in constant time
            if hmac.compare_digest(offered, fleet["token"].encode()) and found is None:
                found = name
        return found

    def enroll(self, body, address: str, live: set[str]) -> tuple[int, dict | str]:
        """POST /voice/enroll: (status, {id, key, fleet} or why not). `live`: instance ids linked now."""
        body = body if isinstance(body, dict) else {}
        name = self.fleet_of(body.get("token"))
        if name is None:
            return 403, "not a fleet's token (rotated, or the fleet was removed)"
        pod = " ".join(str(body.get("name") or "").split())[:63] or "connector"
        mine = {i: v for i, v in self.instances.items() if v["fleet"] == name}
        now = self._clock()
        if any(v["name"] == pod and i in live for i, v in mine.items()):
            return 409, f"a live instance of {name} is called {pod}"
        # Full: one makes room, in this order. An unlinked one waiting for Allow; an allowed one unlinked and not seen
        # for RECONNECT_SECS (a pod replaced: a Deployment names each new pod anew, so these would otherwise lock the
        # fleet out for a day); a linked one waiting for Allow (nobody allowed it, so it holds no place over an allowed
        # pod that is reconnecting); then an allowed one that is reconnecting. Within each, the oldest. An allowed
        # linked one never. An instance is never replaced by its name: a token holder could take a real pod's place
        # while it reconnects. FleetHub.close_removed_now ends the link of one removed here.
        while len(mine) >= MAX_INSTANCES:
            def turn(i):
                v, linked = mine[i], i in live
                if v.get("waiting"):
                    return (2 if linked else 0, v["waiting"])
                stale = now - v.get("seen", 0) > RECONNECT_SECS
                return (None if linked else 1 if stale else 3, v.get("seen", 0))

            order = sorted((turn(i), i) for i in mine if turn(i)[0] is not None)
            if not order:
                return 429, f"the fleet {name} has {MAX_INSTANCES} instances linked: try again later"
            oldest = order[0][1]
            del mine[oldest], self.instances[oldest]
        instance, key = secrets.token_hex(8), nodelink.new_key()
        strict = bool(self.fleets[name].get("strict"))
        self.instances[instance] = {"fleet": name, "name": pod, "key": key, "enrolled": now, "seen": now, "address": address,
                                    **({"waiting": now} if strict else {})}
        self.save()
        line = (f"{name}: a new connector joined, {pod}, from {address or 'an unknown address'}"
                + (", and waits for Allow on the hub" if strict else ""))
        self.notices = [*self.notices, line][-NOTICES:]
        logger.info(f"fleet {line}")
        return 200, {"id": instance, "key": key, "fleet": name}

    def set_strict(self, name: str, on: bool) -> None:
        """--allow-each-instance: each new instance waits for Allow on the hub and carries nothing until then. Turned
        off, those waiting are allowed. KeyError for no such fleet."""
        self.fleets[name]["strict"] = bool(on)
        if not on:
            for v in self.instances.values():
                if v["fleet"] == name:
                    v.pop("waiting", None)
        self.save()

    def waiting(self) -> list[dict]:
        """Instances of a strict fleet that wait for Allow, as the hub's Allow lists them (door.install_routes)."""
        return [{"kind": "connector", "id": i, "name": f"{v['fleet']}/{v['name']}", "what": "connector",
                 "words": nodelink.words(v["key"]), "since": v["waiting"]}
                for i, v in self.instances.items() if v.get("waiting")]

    def allow(self, instance: str) -> bool:
        v = self.instances.get(instance)
        if not v or not v.get("waiting"):
            return False
        del v["waiting"]
        self.save()
        logger.info(f"fleet {v['fleet']}: {v['name']} allowed")
        return True

    def deny(self, instance: str) -> bool:
        """Its key is deleted: its link carries nothing and is closed at the next minute (FleetHub.close_removed)."""
        v = self.instances.get(instance)
        if not v or not v.get("waiting"):
            return False
        del self.instances[instance]
        self.save()
        return True

    def expire(self) -> list[str]:
        now = self._clock()
        gone = [i for i, v in self.instances.items() if v.get("waiting") and now - v["waiting"] > nodelink.WAIT_SECS]
        names = [f"{self.instances[i]['fleet']}/{self.instances[i]['name']}" for i in gone]
        for i in gone:
            del self.instances[i]
        if gone:
            self.save()
        return names

    def seen(self, instance: str) -> None:
        """In memory at each frame; saved each minute for the linked ones (keep_seen), not at every frame."""
        if instance in self.instances:
            self.instances[instance]["seen"] = self._clock()

    def keep_seen(self, live: set[str]) -> None:
        for i in live:
            self.seen(i)
        if live:
            self.save()

    def prune(self, live: set[str]) -> list[str]:
        """Instances not seen for a day are removed, so dead pods do not pile up: their names."""
        now = self._clock()
        gone = [i for i, v in self.instances.items() if i not in live and now - v.get("seen", 0) > UNSEEN_SECS]
        for i in gone:
            del self.instances[i]
        if gone:
            self.save()
        return gone

    def target_port(self, fleet: str, target: str) -> int | None:
        where = (self.fleets.get(fleet) or {}).get("targets", {}).get(target)
        return where.get("local") if where else None


@dataclass
class Stream:
    sid: int
    writer: asyncio.StreamWriter | None = None  # the local side: the adapter's connection to the target's port
    opened: asyncio.Future = field(default_factory=lambda: asyncio.get_running_loop().create_future())


@dataclass
class Link:
    instance: str
    fleet: str
    ws: object
    since: float
    streams: dict[int, Stream] = field(default_factory=dict)
    targets: dict[str, bool] = field(default_factory=dict)
    next_sid: int = 1


def peer_is_this_process(peer_port: int, listen_port: int) -> bool:
    """Whether the client end of a loopback connection (local port `peer_port`, connected to `listen_port`) is a socket
    of this process: only the daemon's own adapters may use a fleet's target ports, never another program here. The
    accepted end, which this process holds too, has those ports the other way round, and does not count."""
    if sys.platform.startswith("linux"):
        mine = set()
        for fd in os.listdir("/proc/self/fd"):  # one at a time: the listing's own descriptor is gone by its read
            with contextlib.suppress(OSError):
                mine.add(os.readlink(f"/proc/self/fd/{fd}"))
        for table in ("/proc/net/tcp", "/proc/net/tcp6"):
            try:
                rows = Path(table).read_text().splitlines()[1:]
            except OSError:
                continue
            for row in rows:
                cols = row.split()
                if (len(cols) > 9 and int(cols[1].rsplit(":", 1)[1], 16) == peer_port
                        and int(cols[2].rsplit(":", 1)[1], 16) == listen_port and f"socket:[{cols[9]}]" in mine):
                    return True
        return False
    try:
        from pointe import childenv

        got = subprocess.run(["lsof", "-nP", "-a", "-p", str(os.getpid()), f"-iTCP:{peer_port}", "-Fn"],
                             capture_output=True, text=True, timeout=5, env=childenv.child_env())
    except (OSError, subprocess.TimeoutExpired):
        return False
    # Each socket as n<local>-><remote>: this process's client end is 127.0.0.1:<peer>->127.0.0.1:<listen>.
    return any(line.startswith("n") and line[1:].split("->")[0].endswith(f":{peer_port}")
               and line.split("->")[-1].endswith(f":{listen_port}") for line in got.stdout.splitlines() if "->" in line)


class FleetHub:
    """The connectors' links, their streams, and a loopback listener per fleet target."""

    def __init__(self, state_dir: Path, hub_id, clock=time.time, peer_check=peer_is_this_process):
        self.fleets = Fleets(state_dir, clock)
        self.hub_id, self._clock, self.peer_check = hub_id, clock, peer_check  # hub_id: () -> str
        self.links: dict[str, Link] = {}
        self._waiting: dict[str, int] = {}  # address -> sockets there not yet proven
        self._servers: dict[tuple[str, str], asyncio.base_events.Server] = {}
        self._closing: set[asyncio.Task] = set()

    def live(self) -> set[str]:
        return set(self.links)

    # ---- the connector's link ----

    async def serve(self, ws, address: str = "") -> None:
        """Before a key is proven, a socket is one of at most MAX_WAITING, MAX_WAITING_PER_ADDRESS from one address
        (the relay names each client's), and has 10 s for a hello of at most HELLO_BYTES: as the node link's."""
        if sum(self._waiting.values()) >= MAX_WAITING or self._waiting.get(address, 0) >= MAX_WAITING_PER_ADDRESS:
            return await _close(ws, 1013)
        self._waiting[address] = self._waiting.get(address, 0) + 1
        try:
            proven = await self._hello(ws)
        finally:
            self._waiting[address] -= 1
            if not self._waiting[address]:
                del self._waiting[address]
        if proven is not None:
            await self._linked(ws, *proven)

    async def _hello(self, ws):
        await ws.accept()
        nonce = nodelink.new_nonce()
        await ws.send_text(json.dumps({"t": "challenge", "nonce": nonce, "hub": self.hub_id()}))
        try:
            text = await asyncio.wait_for(ws.receive_text(), 10)
            hello = json.loads(text) if len(text) <= HELLO_BYTES else None
        except Exception:  # silence, or not JSON
            return await _close(ws, CLOSE_BAD_HELLO)
        ident, auth = (hello.get("id"), hello.get("auth")) if isinstance(hello, dict) else (None, None)
        if not (isinstance(ident, str) and isinstance(auth, str)):
            return await _close(ws, CLOSE_BAD_HELLO)
        instance = self.fleets.instances.get(ident)
        if instance is None or not nodelink.check(instance["key"], nonce, self.hub_id(), auth):
            return await _close(ws, CLOSE_UNAUTHORIZED)
        return instance, hello

    async def _linked(self, ws, instance: dict, hello: dict) -> None:
        if hello["id"] in self.links:
            return await _close(ws, CLOSE_ALREADY)
        link = Link(hello["id"], instance["fleet"], ws, self._clock())
        self.links[link.instance] = link
        self.fleets.seen(link.instance)
        await ws.send_text(json.dumps({"t": "welcome", "fleet": link.fleet}))
        logger.info(f"fleet {link.fleet}: {instance['name']} linked")
        try:
            while True:
                message = await ws.receive()
                if message.get("type") == "websocket.disconnect" or self.links.get(link.instance) is not link:
                    break
                self.fleets.seen(link.instance)
                if message.get("bytes") is not None:
                    self._data(link, message["bytes"])
                elif message.get("text") is not None:
                    await self._control(link, message["text"])
        except Exception:  # noqa: BLE001  the link ends; its streams with it
            pass
        finally:
            if self.links.get(link.instance) is link:
                del self.links[link.instance]
            for stream in list(link.streams.values()):
                self._end(link, stream)
            logger.info(f"fleet {link.fleet}: {instance['name']} unlinked")

    async def _control(self, link: Link, text: str) -> None:
        try:
            frame = json.loads(text)
        except ValueError:
            return
        if not isinstance(frame, dict):
            return
        t, sid = frame.get("t"), frame.get("sid")
        if t == "targets" and isinstance(frame.get("targets"), list):
            link.targets = {str(x.get("name")): bool(x.get("up")) for x in frame["targets"][:64] if isinstance(x, dict)}
        elif t in ("opened", "failed", "close") and isinstance(sid, int) and sid in link.streams:
            stream = link.streams[sid]
            if t == "opened" and not stream.opened.done():
                stream.opened.set_result(None)
            elif t == "failed" and not stream.opened.done():
                stream.opened.set_exception(ConnectionError(str(frame.get("why") or "failed")[:200]))
            else:
                self._end(link, stream)

    def _data(self, link: Link, data: bytes) -> None:
        if len(data) < 4:
            return
        stream = link.streams.get(int.from_bytes(data[:4], "big"))
        if stream is None or stream.writer is None:
            return
        stream.writer.write(data[4:])
        if stream.writer.transport.get_write_buffer_size() > MAX_BUFFER:  # the adapter does not read: not held for it
            self._end(link, stream, tell=True)

    def _end(self, link: Link, stream: Stream, tell: bool = False) -> None:
        if link.streams.pop(stream.sid, None) is None:
            return
        if not stream.opened.done():
            stream.opened.set_exception(ConnectionError("the link ended"))
        if stream.writer is not None:
            with contextlib.suppress(Exception):
                stream.writer.close()
        if tell:
            asyncio.ensure_future(_send(link.ws, {"t": "close", "sid": stream.sid}))

    def _instance_for(self, fleet: str) -> Link | None:
        """The live instance enrolled first: a newer one (perhaps with a stolen token) only when it is the only one
        linked. One at its stream limit is not passed over for a newer one: the connection is refused instead."""
        # Never one that waits for Allow, nor one whose key was deleted (denied, rotated): no agent token goes to it.
        links = [l for l in self.links.values() if l.fleet == fleet and l.instance in self.fleets.instances
                 and not self.fleets.instances[l.instance].get("waiting")]
        if not links:
            return None
        first = min(links, key=lambda l: (self.fleets.instances.get(l.instance, {}).get("enrolled", l.since), l.since))
        return first if len(first.streams) < MAX_STREAMS else None

    # ---- a target's loopback port ----

    async def _accepted(self, fleet: str, target: str, reader, writer) -> None:
        peer = writer.get_extra_info("peername") or ("", 0)
        if not await asyncio.to_thread(self.peer_check, peer[1], writer.get_extra_info("sockname")[1]):
            logger.warning(f"fleet {fleet}/{target}: a connection from another program on this machine refused")
            writer.close()
            return
        link = self._instance_for(fleet)
        if link is None:
            logger.info(f"fleet {fleet}/{target}: no connector is linked")
            writer.close()
            return
        sid, link.next_sid = link.next_sid, link.next_sid + 1
        stream = link.streams[sid] = Stream(sid, writer)  # a target that speaks first is heard from the start
        try:
            await _send(link.ws, {"t": "open", "sid": sid, "target": target})
            await asyncio.wait_for(asyncio.shield(stream.opened), OPEN_SECS)
        except (asyncio.TimeoutError, ConnectionError, OSError, RuntimeError) as e:
            logger.info(f"fleet {fleet}/{target}: not opened ({type(e).__name__}: {e})")
            self._end(link, stream, tell=True)
            return
        try:
            while (data := await reader.read(CHUNK)) and sid in link.streams:
                await link.ws.send_bytes(sid.to_bytes(4, "big") + data)
        except (ConnectionError, OSError, RuntimeError):
            pass
        finally:
            if sid in link.streams:
                self._end(link, stream, tell=True)

    async def listen(self) -> None:
        """A loopback listener per fleet target, at the port fleets.json gave it; one that is gone is closed. The
        registry is this process's own (every change comes through its routes): never read back over it."""
        wanted = {(f, t): where["local"] for f, fleet in self.fleets.fleets.items() for t, where in fleet["targets"].items()}
        for key in [k for k in self._servers if k not in wanted]:
            self._servers.pop(key).close()
        for (f, t), port in wanted.items():
            if (f, t) in self._servers:
                continue
            try:
                self._servers[(f, t)] = await asyncio.start_server(
                    lambda r, w, f=f, t=t: self._accepted(f, t, r, w), "127.0.0.1", port)
            except OSError as e:
                logger.warning(f"fleet {f}/{t}: cannot listen on 127.0.0.1:{port} ({e.strerror or e})")
        SERVING.clear()
        SERVING.update({f"{f}/{t}": wanted[(f, t)] for f, t in self._servers})

    async def stop(self) -> None:
        for server in self._servers.values():
            server.close()
        self._servers = {}
        SERVING.clear()
        for link in list(self.links.values()):
            with contextlib.suppress(Exception):
                await link.ws.close(code=1001)

    def close_removed_now(self) -> None:
        """An enrolment removed an instance to make room: its link is closed now, in the background, not at the next
        minute, so enrolments cannot pile up links that carry nothing."""
        task = asyncio.ensure_future(self.close_removed())
        self._closing.add(task)
        task.add_done_callback(self._closing.discard)

    async def close_removed(self) -> None:
        """Links whose instance is gone (denied, rotated, removed) are closed: their connector enrols again, if it may."""
        gone = [l for l in self.links.values() if l.instance not in self.fleets.instances]
        for link in gone:  # it carries nothing from here on, also when it takes no close
            del self.links[link.instance]
            for stream in list(link.streams.values()):
                self._end(link, stream)
        await asyncio.gather(*(_close(link.ws, CLOSE_UNAUTHORIZED) for link in gone))

    def status(self) -> list[dict]:
        out = []
        for name, fleet in self.fleets.fleets.items():
            mine = [(i, v) for i, v in self.fleets.instances.items() if v["fleet"] == name]
            up = {t for i, _ in mine if i in self.links for t, ok in self.links[i].targets.items() if ok}
            out.append({"name": name, "strict": bool(fleet.get("strict")), "targets": [{"name": t, "address": f"fleet://{name}/{t}", "local": w["local"],
                                                   "up": t in up} for t, w in fleet["targets"].items()],
                        "instances": [{"name": v["name"], "online": i in self.links, "seen": v.get("seen"),
                                       "address": v.get("address"), **({"waiting": True} if v.get("waiting") else {})}
                                      for i, v in mine]})
        return out


async def _send(ws, frame: dict) -> None:
    await ws.send_text(json.dumps(frame, separators=(",", ":")))


async def _close(ws, code: int) -> None:
    with contextlib.suppress(Exception):
        await asyncio.wait_for(ws.close(code=code), TELL_SECS)


def resolve(url: str, state_dir: Path) -> str:
    """fleet://<fleet>/<target>[/path] -> http://127.0.0.1:<its port>[/path]; any other address as it is. ValueError
    for a fleet or target this hub does not have."""
    if not url.startswith("fleet://"):
        return url
    rest = url[len("fleet://"):]
    fleet, _, more = rest.partition("/")
    target, _, path = more.partition("/")
    port = Fleets(state_dir).target_port(fleet, target)
    if port is None:
        raise ValueError(f"no fleet target {fleet}/{target} here: pointe fleet list names them")
    return f"http://127.0.0.1:{port}" + (f"/{path}" if path else "")


# ---------- the manifest ----------

def _yaml(value, indent: int = 0) -> str:
    """Block-style YAML for dicts, lists and scalars; every string JSON-quoted, which YAML reads as the same string."""
    pad = "  " * indent
    if value == {}:
        return "{}"
    if isinstance(value, dict):
        lines = []
        for k, v in value.items():
            if isinstance(v, (dict, list)) and v:
                lines.append(f"{pad}{k}:\n{_yaml(v, indent + 1)}")
            else:
                lines.append(f"{pad}{k}: {_yaml(v)}")
        return "\n".join(lines)
    if isinstance(value, list):
        if not value:
            return "[]"
        out = []
        for v in value:
            inner = _yaml(v, indent + 1).lstrip() if isinstance(v, (dict, list)) and v else _yaml(v)
            out.append(f"{pad}- {inner}")
        return "\n".join(out)
    return json.dumps(value)


def manifest(fleet: str, line: str, targets: dict[str, dict], namespace: str = "agents", image: str = "",
             proxy: str = "") -> str:
    """The Kubernetes objects for one connector Deployment: the join line in a Secret, the targets in a ConfigMap, the
    Deployment (outbound only, no service account token, read-only, every capability dropped), and a NetworkPolicy:
    no ingress; egress to DNS, the listed targets' ports and the hub or the proxy. Names are the fleet's."""
    app = f"pointe-connector-{fleet}"
    meta = {"name": app, "namespace": namespace, "labels": {"app": app}}
    from pointe import skew  # here, not at the top: the connector's image imports this module and ships no skew.py

    image = image or f"pointe-connector:{skew.version()}"  # tagged with this version, not :latest
    env = [{"name": "POINTE_TARGETS", "value": "/etc/pointe/targets"}]
    if proxy:
        env.append({"name": "HTTPS_PROXY", "value": proxy})
    container = {
        "name": "connector", "image": image, "args": ["serve"],
        "envFrom": [{"secretRef": {"name": app}}], "env": env,
        "volumeMounts": [{"name": "targets", "mountPath": "/etc/pointe", "readOnly": True},
                         {"name": "tmp", "mountPath": "/tmp"}],  # the liveness file: the root is read-only
        "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True,
                            "capabilities": {"drop": ["ALL"]}},
        "resources": {"requests": {"cpu": "10m", "memory": "48Mi"}, "limits": {"memory": "128Mi"}},
        "livenessProbe": {"exec": {"command": ["pointe-connector", "alive"]}, "periodSeconds": 30,
                          "initialDelaySeconds": 30},
    }
    deployment = {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": meta, "spec": {
        "replicas": 1, "selector": {"matchLabels": {"app": app}},
        "template": {"metadata": {"labels": {"app": app}}, "spec": {
            "automountServiceAccountToken": False, "enableServiceLinks": False,
            "securityContext": {"runAsNonRoot": True, "runAsUser": 10001, "seccompProfile": {"type": "RuntimeDefault"}},
            "containers": [container],
            "volumes": [{"name": "targets", "configMap": {"name": app}}, {"name": "tmp", "emptyDir": {}}]}}}}
    ports = sorted({w["port"] for w in targets.values()})
    egress = [{"ports": [{"protocol": "UDP", "port": 53}, {"protocol": "TCP", "port": 53}]},
              {"ports": [{"protocol": "TCP", "port": p} for p in ports]},
              # every port of every route in the line (the hub's own, the relay's), or the proxy's
              {"ports": [{"protocol": "TCP", "port": p} for p in ([_proxy_port(proxy)] if proxy else _line_ports(line))]}]
    policy = {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy", "metadata": meta, "spec": {
        "podSelector": {"matchLabels": {"app": app}}, "policyTypes": ["Ingress", "Egress"], "ingress": [],
        "egress": egress}}
    secret = {"apiVersion": "v1", "kind": "Secret", "metadata": meta, "type": "Opaque",
              "stringData": {"POINTE_JOIN": line}}
    config = {"apiVersion": "v1", "kind": "ConfigMap", "metadata": meta,
              "data": {"targets": "".join(f"{t}={w['host']}:{w['port']}\n" for t, w in targets.items())}}
    head = (f"# The Pointe connector for the fleet {fleet}: kubectl apply -f this file. The Secret holds the fleet's\n"
            "# enrolment token: keep this file private, or put the Secret in your secret store instead.\n"
            "# Tighten the NetworkPolicy's egress to your targets' and proxy's addresses where you know them.\n")
    return head + "\n---\n".join(_yaml(doc) + "\n" for doc in (secret, config, deployment, policy))


def _line_ports(line: str) -> list[int]:
    joined = nodelink.parse_fleet_line(line)
    return sorted({joined["port"], *(r["port"] for r in joined["routes"])})


def _proxy_port(proxy: str) -> int:
    from urllib.parse import urlparse

    return urlparse(proxy).port or (443 if proxy.startswith("https:") else 80)


def install(app, hub: FleetHub) -> None:
    """The enrolment post and the connector socket (their own checks: a token, an HMAC), and the owner's routes."""
    from contextlib import asynccontextmanager

    from fastapi import Request, WebSocket
    from fastapi.responses import JSONResponse, PlainTextResponse

    from pointe import door
    from pointe.remote import Remote

    @app.post(ENROLL_PATH)
    async def enroll(request: Request):
        from pointe.hub_nodes import pairing_body

        body = await pairing_body(request)  # at most a few kilobytes, read before the token is checked
        if body is None:
            return PlainTextResponse("too large", status_code=413)
        status, answer = hub.fleets.enroll(body, door.client_of(request.scope), hub.live())
        if status != 200:
            return PlainTextResponse(answer, status_code=status)
        hub.close_removed_now()
        return JSONResponse({**answer, "hub": hub.hub_id()})

    @app.websocket(CONNECTOR_PATH)
    async def connector(websocket: WebSocket):
        await hub.serve(websocket, door.client_of(websocket.scope))

    refused = PlainTextResponse("forbidden", status_code=403)

    def owner(request: Request) -> bool:
        return not Remote.on_tls_listener(request.scope)

    @app.get("/voice/fleets")
    async def fleets(request: Request):
        return {"fleets": hub.status(), "notices": hub.fleets.notices} if owner(request) else refused

    @app.post("/voice/fleets")
    async def fleets_change(request: Request):
        """{"add": name, "targets": ["a=h:p", ...]} | {"rotate": name} | {"remove": name}. The token is answered once."""
        if not owner(request):
            return refused
        body = await request.json()
        try:
            if body.get("add"):
                token = hub.fleets.add(str(body["add"]), parse_targets(list(body.get("targets") or [])), body.get("options"),
                                       strict=body.get("strict") is True)
                name = body["add"]
            elif body.get("rotate"):
                name, token = body["rotate"], hub.fleets.rotate(str(body["rotate"]), body.get("options"))
            elif body.get("strict"):
                hub.fleets.set_strict(str(body["strict"]), body.get("on") is True)
                return {"ok": True, "strict": body.get("on") is True}
            elif body.get("remove"):
                if not hub.fleets.remove(str(body["remove"])):
                    return PlainTextResponse("no such fleet", status_code=404)
                await hub.close_removed()
                await hub.listen()
                return {"ok": True}
            else:
                return PlainTextResponse("add, rotate or remove", status_code=400)
        except (ValueError, KeyError) as e:
            return PlainTextResponse(str(e).strip("'"), status_code=409)
        if body.get("rotate"):
            await hub.close_removed()
        await hub.listen()
        fleet = hub.fleets.fleets[name]
        return {"name": name, "token": token, "targets": fleet["targets"], "options": fleet.get("options") or {}}

    previous = app.router.lifespan_context

    async def every_minute() -> None:
        while True:
            with contextlib.suppress(Exception):
                await hub.listen()
                hub.fleets.keep_seen(hub.live())  # a link up for days is seen, on disk too
                for gone in hub.fleets.expire():
                    logger.info(f"fleet: {gone} was not allowed within ten minutes: its key is deleted")
                await hub.close_removed()
                for gone in hub.fleets.prune(hub.live()):
                    logger.info(f"fleet: instance {gone} not seen for a day, removed")
            await asyncio.sleep(60)

    @asynccontextmanager
    async def lifespan(_app):
        task = asyncio.create_task(every_minute())
        try:
            async with previous(_app):
                yield
        finally:
            task.cancel()
            await hub.stop()

    app.router.lifespan_context = lifespan
