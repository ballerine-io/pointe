"""The hub's side of a Pointe relay (pointe/relay_server.py): outbound only.

The hub dials the relay, pins its certificate by the fingerprint in the relay's line, answers its challenge with this
hub's channel key and the relay's admission secret, and holds that control link. For each client that reaches the relay
the relay says `open`; the hub dials a second connection for it, proves the same key, and copies bytes between it and
its own door listener on loopback (door.py). The TLS session inside is the client's with that door: the relay passes it
and never holds its key. A lost link is dialled again, 1 s doubling to 30 s.

Files in the state folder: link.json's `relay` (host, port, fingerprint; written by `pointe link on --relay`),
door/relay_admit (the admission secret, 0600) and door/channel.key (this hub's Ed25519 key, 0600, made once: the
channel id clients are routed by is its hash, so it stays the same across restarts).
"""

import asyncio
import contextlib
import hashlib
import json
import ssl
import time
from pathlib import Path

from loguru import logger

from pointe import relay_server as rs

BACKOFF_MAX_SECS = 30.0
DIAL_SECS = 10.0
QUIET_SECS = 60.0  # the relay pings every 20 s: this long without a frame, the link is dead
MAX_STREAMS = rs.Limits().clients_per_channel  # opens past this are dropped: a relay cannot make the hub dial without end


class Mismatch(Exception):
    """The relay answered with another certificate, or is not a Pointe relay: said, never dialled past."""


def channel_key(state_dir: Path):
    """This hub's Ed25519 key for its channel on a relay, made once."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    path = state_dir / "door" / "channel.key"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        rs._write_private(path, Ed25519PrivateKey.generate().private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return serialization.load_pem_private_key(path.read_bytes(), password=None)


def public_bytes(key) -> bytes:
    from cryptography.hazmat.primitives import serialization

    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def read_config(state_dir: Path) -> dict | None:
    """{host, port, fp, admit} of the relay this hub uses, or None (no relay, or a file cut short)."""
    try:
        relay = json.loads((state_dir / "link.json").read_text()).get("relay")
        admit = (state_dir / "door" / "relay_admit").read_text().strip()
    except (OSError, ValueError, AttributeError):
        return None
    if not (isinstance(relay, dict) and isinstance(relay.get("host"), str) and isinstance(relay.get("port"), int)
            and isinstance(relay.get("fp"), str) and len(admit) == 64):
        return None
    return {"host": relay["host"], "port": relay["port"], "fp": relay["fp"].lower(), "admit": admit}


async def dial(host: str, port: int, fp: str, timeout: float = DIAL_SECS):
    """A TLS connection to the relay whose certificate is `fp` and which speaks the relay protocol; Mismatch otherwise.
    Nothing is sent before both are checked."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE  # trusted by its fingerprint below, not a CA
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.set_alpn_protocols([rs.ALPN])
    reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port, ssl=context, server_hostname=host,
                                                                    limit=rs.MAX_LINE * 2), timeout)
    tls = writer.get_extra_info("ssl_object")
    seen = hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest()
    if seen != fp:
        rs._close(writer)
        raise Mismatch(f"the relay at {host}:{port} shows another certificate than its line ({seen[:16]}...): "
                       "nothing was sent. If the relay was set up again, run pointe link on --relay with its new line")
    if tls.selected_alpn_protocol() != rs.ALPN:
        rs._close(writer)
        raise Mismatch(f"{host}:{port} is not a Pointe relay")
    return reader, writer


REFUSALS = {"admission": "the relay refused this hub's admission secret: run pointe link on --relay with its line again",
            "signature": "the relay refused this hub's channel key",
            "full": "another hub already uses this relay, and one relay serves one hub: set up a relay of its own for "
                    "this hub. If this hub's own key changed, its earlier link is dropped within a minute and it is "
                    "tried again"}


def peer_address(value) -> str | None:
    """The client's address as the relay named it on the control link, or None: only an IP address is taken."""
    import ipaddress

    if not isinstance(value, str) or not value:
        return None
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


def backoff(attempt: int) -> float:
    return min(BACKOFF_MAX_SECS, float(2 ** max(0, attempt - 1)))


class RelayLink:
    """The control link and the streams it opens. `state` is off (no relay set up), connecting, online or offline;
    `error` says why it is not online, in a sentence."""

    def __init__(self, state_dir: Path, door_port: int, clock=time.time, peers: dict[int, str] | None = None):
        """`peers`: filled while a stream is joined: (host, port) of this hub's own end of its connection to the door
        -> the client's address as the relay named it (door.PEERS in the daemon, where the door reads it)."""
        self.state_dir, self.door_port, self._clock = state_dir, door_port, clock
        self.peers: dict[tuple, str] = {} if peers is None else peers
        self.state, self.since, self.error, self.channel = "off", clock(), "", None
        self.streams = 0  # joined client streams now
        self.rtt_ms: int | None = None
        self._task: asyncio.Task | None = None
        self._streams: set[asyncio.Task] = set()
        self.backoff = backoff

    def _set(self, state: str, error: str = "") -> None:
        if state != self.state:
            self.since = self._clock()
            if state == "online":
                logger.info(f"relay: online, channel {str(self.channel)[:8]}")
            elif self.state == "online" or error != self.error:
                logger.info(f"relay: {state}{f': {error}' if error else ''}")
        self.state, self.error = state, error

    def status(self) -> dict:
        config = read_config(self.state_dir)
        return {"state": self.state, "since": self.since, "error": self.error or None, "streams": self.streams,
                "relay": f"{config['host']}:{config['port']}" if config else None, "channel": self.channel}

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._forever())

    async def stop(self) -> None:
        for task in [self._task, *self._streams]:
            if task is not None:
                task.cancel()
        await asyncio.gather(*[t for t in [self._task, *self._streams] if t is not None], return_exceptions=True)
        self._task, self._streams = None, set()
        self._set("off")

    async def restart(self) -> None:
        """link.json or the admission secret changed: the old link ends, and the new one is dialled now."""
        await self.stop()
        self.start()

    async def _forever(self) -> None:
        attempt = 0
        while True:
            config = read_config(self.state_dir)
            if config is None:
                self.channel = None
                return self._set("off")
            self._set("connecting" if self.state != "offline" else "offline", self.error)
            registered = False
            try:
                registered = await self._once(config)
            except Mismatch as e:
                self._set("offline", str(e))
            except (OSError, ConnectionError, asyncio.TimeoutError, ssl.SSLError, ValueError) as e:
                self._set("offline", f"cannot reach the relay at {config['host']}:{config['port']} ({type(e).__name__})")
            attempt = 0 if registered else attempt + 1
            await asyncio.sleep(self.backoff(attempt))

    async def _once(self, config: dict) -> bool:
        """One control link: True if the relay registered this hub (the next try then waits only 1 s)."""
        key = channel_key(self.state_dir)
        reader, writer = await dial(config["host"], config["port"], config["fp"])
        try:
            challenge = await rs._frame(reader, DIAL_SECS)
            if not challenge or challenge["t"] != "challenge" or not isinstance(challenge.get("nonce"), str):
                self._set("offline", "the relay sent no challenge")
                return False
            nonce = bytes.fromhex(challenge["nonce"])
            await rs._send(writer, "register", pub=public_bytes(key).hex(), sig=key.sign(rs.REGISTER + nonce).hex(),
                           admit=rs.admit_mac(config["admit"], challenge["nonce"]))
            answer = await rs._frame(reader, DIAL_SECS)
            if not answer or answer["t"] != "registered":
                why = (answer or {}).get("why")
                self._set("offline", REFUSALS.get(why, "the relay did not register this hub"))
                return False
            self.channel = answer.get("channel")
            self._set("online")
            while True:
                frame = await rs._frame(reader, QUIET_SECS)
                if frame is None:
                    self._set("offline", "the link to the relay dropped; dialling again")
                    return True
                if frame["t"] == "open" and isinstance(frame.get("sid"), str) and len(self._streams) < MAX_STREAMS:
                    task = asyncio.create_task(self._stream(config, key, frame["sid"], peer_address(frame.get("peer"))))
                    self._streams.add(task)
                    task.add_done_callback(self._streams.discard)
                elif frame["t"] == "ping":
                    await rs._send(writer, "pong")
        finally:
            rs._close(writer)

    async def _stream(self, config: dict, key, sid: str, peer: str | None = None) -> None:
        """One client: a connection back to the relay for it, joined to the door listener on loopback."""
        try:
            reader, writer = await dial(config["host"], config["port"], config["fp"])
        except (Mismatch, OSError, ConnectionError, asyncio.TimeoutError, ssl.SSLError):
            return
        door = None
        try:
            challenge = await rs._frame(reader, DIAL_SECS)
            if not challenge or challenge["t"] != "challenge" or not isinstance(challenge.get("nonce"), str):
                return
            await rs._send(writer, "attach", pub=public_bytes(key).hex(), sid=sid,
                           sig=key.sign(rs.ATTACH + bytes.fromhex(challenge["nonce"]) + sid.encode()).hex())
            answer = await rs._frame(reader, DIAL_SECS)
            if not answer or answer["t"] != "attached":
                return
            door = await asyncio.open_connection("127.0.0.1", self.door_port)
            local = tuple(door[1].get_extra_info("sockname")[:2])
            if peer:  # before a byte goes to the door: its first request already knows whose it is
                self.peers[local] = peer
            self.streams += 1
            try:
                await _join((reader, writer), door)
            finally:
                self.streams -= 1
                if self.peers.get(local) == peer:
                    self.peers.pop(local, None)
        except (OSError, ConnectionError, asyncio.TimeoutError, ValueError):
            pass
        finally:
            rs._close(writer)
            if door is not None:
                rs._close(door[1])


async def _join(a: tuple, b: tuple) -> None:
    async def pump(reader, writer) -> None:
        try:
            while data := await reader.read(65536):
                writer.write(data)
                await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            with contextlib.suppress(Exception):
                writer.close()

    tasks = [asyncio.ensure_future(pump(a[0], b[1])), asyncio.ensure_future(pump(b[0], a[1]))]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
