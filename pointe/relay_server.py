"""The Pointe relay: a public door for a hub that has no public address.
Experimental: not yet tested on real networks; feedback welcome. Usage:

  pointe relay serve [--port 443] [--state DIR]   run it (the container runs this)
  pointe relay line [--host ADDRESS]              the line for `pointe link on --relay` on the hub; it holds this
                                                  relay's admission secret, so it is printed only, never logged
  pointe relay health [--port 443]                exit 0 when a relay answers on this machine

The hub dials out to the relay and holds a control link; phones and machines dial the relay; the relay joins each
client's TCP connection to a fresh connection the hub dials back for it, and copies bytes both ways. The TLS session
inside runs from the client to the hub's own door listener and is pinned by its fingerprint, so the relay cannot read
or change it (docs/relay.md, "What the relay sees"). It keeps no accounts and stores nothing but its own certificate
and admission secret.

One TCP port takes everything. The first TLS message (the ClientHello) is read, never answered, to choose:
- it offers the ALPN protocol `pointe-relay/1`: a hub. The relay ends this TLS itself (its own certificate, which the
  hub pins) and speaks JSON lines: a challenge, then `register` (a new control link) or `attach` (one client's stream).
- anything else: a client. Its server name, if it starts with a channel id, picks the hub; a relay with one hub on it
  sends every client there. Devices dial the relay's own address, so a relay takes one hub (Limits.channels): a second
  is refused rather than leave the first one's devices with nowhere to go. The ClientHello is replayed to the hub byte for byte, then the bytes are copied.
- `GET /health`: one line of JSON, for a container health check. Its counts go to this machine only.

Standard library and `cryptography` only (Ed25519, and this relay's certificate), so the container stays small.
"""

import argparse
import asyncio
import base64
import contextlib
import datetime
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import ssl
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

ALPN = "pointe-relay/1"
LINE_VERSION = 1  # the `pointe://relay?v=` line's format
MAX_LINE = 4096  # a control frame
MAX_HELLO = 1 << 16  # a ClientHello, across records
HUB_SPARE = 8  # a hub's own address: its control link and the dials back for its clients, plus these
_CHANNEL = re.compile(r"[a-z2-7]{26}")  # channel_id's shape
REGISTER = b"pointe-relay register\n"  # what each signature and the admission HMAC cover, before the nonce
ATTACH = b"pointe-relay attach\n"
ADMIT = b"pointe-relay admit\n"

log = logging.getLogger("pointe.relay")


@dataclass
class Limits:
    """What one relay allows. The defaults carry a voice call (about 160 kbit/s) with room to spare."""
    hello_secs: float = 10.0  # a new connection's first message, whole
    attach_secs: float = 10.0  # the hub dials back for a client within this
    idle_secs: float = 300.0  # a joined stream with no byte either way is closed (calls ping every 2 s)
    handshake_secs: float = 10.0  # a joined client's first application data, its Finished (TLS 1.3: a round trip)
    ping_secs: float = 20.0  # on each control link
    dead_secs: float = 60.0  # a control link with no answer this long is dropped, with the clients still waiting on it
    clients_per_channel: int = 64
    connections: int = 1024  # every socket this relay holds
    per_source: int = 24  # sockets from one address at once (a household's devices): under half a hub's share
    handshakes_per_source: int = 8  # an address's clients waiting for the hub or for that Finished (a browser opens 6)
    new_per_minute: int = 240  # new connections from one address
    channels: int = 1  # hubs: devices dial the relay's address, never a hub's channel, so one relay serves one hub
    bytes_per_sec: int = 2_000_000 // 8  # each direction of each stream
    burst_bytes: int = 256 << 10


# ---------- identity ----------

def channel_id(public: bytes) -> str:
    """A hub's channel: the first 128 bits of SHA-256 of its Ed25519 public key, base32, lowercase. A DNS label."""
    return base64.b32encode(hashlib.sha256(public).digest()[:16]).decode().rstrip("=").lower()


def admit_mac(secret: str, nonce: str) -> str:
    return hmac.new(bytes.fromhex(secret), ADMIT + bytes.fromhex(nonce), hashlib.sha256).hexdigest()


def _hexed(text: str, size: int) -> bool:
    return len(text) == size and all(c in "0123456789abcdef" for c in text)


def _ip(address: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """A peer's address as an address (an IPv4-mapped IPv6 one as its IPv4), or None when it is not one."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


def _source(address: str) -> str:
    """What the per-address limits count by: an IPv4 address, or an IPv6 address's /64, since one home or server is
    given a whole /64 and can dial from any address in it. A peer that is not an address counts as itself."""
    ip = _ip(address)
    if ip is None:
        return address
    return str(ipaddress.ip_network((ip, 64), strict=False)) if ip.version == 6 else str(ip)


def _verify(public: bytes, signature: bytes, message: bytes) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        Ed25519PublicKey.from_public_bytes(public).verify(signature, message)
    except (InvalidSignature, ValueError):
        return False
    return True


def _write_private(path: Path, data: bytes) -> None:
    old = os.umask(0o077)
    try:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
    finally:
        os.umask(old)


def make_certificate(cert: Path, key: Path, name: str) -> None:
    """A self-signed EC P-256 certificate whose only name is `name`: it is pinned by fingerprint, never checked by a CA,
    and names nothing about who runs it."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    private = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.timezone.utc)
    made = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(private.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            # iOS refuses a server certificate without it, even one the app pins
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(private, hashes.SHA256()))
    cert.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _write_private(key, private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                              serialization.NoEncryption()))
    _write_private(cert, made.public_bytes(serialization.Encoding.PEM))


def cert_fingerprint(cert: Path) -> str:
    """SHA-256 of the certificate's DER: what a client pins."""
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()


class BadState(Exception):
    """The state folder holds something the relay cannot use. Said in one line; the relay does not start."""


class Identity:
    """The relay's own certificate and admission secret, kept in its state folder (a container volume), made once."""

    def __init__(self, state: Path):
        self.state = state
        self.cert, self.key, self.admit_path = state / "cert.pem", state / "key.pem", state / "admit"
        if not (self.cert.exists() and self.key.exists()):
            make_certificate(self.cert, self.key, "pointe-relay")
        if not self.admit_path.exists():
            _write_private(self.admit_path, secrets.token_hex(32).encode())
        self.admit = self.admit_path.read_bytes().decode("ascii", "replace").strip().lower()  # hex either case, as a line
        # An empty one would be an HMAC key anyone has. Never remade on its own: the hub's line would stop working unsaid.
        if not _hexed(self.admit, 64):
            raise BadState(f"{self.admit_path} is not an admission secret (64 lowercase hex characters): delete it to "
                           "make a new one, then give the hub the new line from `pointe relay line`")
        self.fingerprint = cert_fingerprint(self.cert)

    def line(self, host: str | None, port: int) -> str:
        """`pointe://relay?...`: where the relay is, its certificate, its admission secret. For the hub's owner only."""
        fields = {"v": LINE_VERSION, **({"host": host} if host else {}), "port": port, "fp": self.fingerprint,
                  "admit": self.admit}
        return "pointe://relay?" + urlencode(fields)

    def context(self) -> ssl.SSLContext:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.load_cert_chain(self.cert, self.key)
        context.set_alpn_protocols([ALPN])
        return context


def parse_line(line: str) -> dict:
    """`pointe://relay?v=1&host=&port=&fp=&admit=` -> {host (or None), port, fp, admit}. ValueError for anything else."""
    url = urlparse(line.strip())
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    if url.scheme != "pointe" or url.netloc != "relay" or q.get("v") != str(LINE_VERSION):
        raise ValueError("not a Pointe relay line (pointe://relay?v=1&...): run `pointe relay line` on the relay")
    fp, admit, port = q.get("fp", "").lower(), q.get("admit", "").lower(), q.get("port", "")
    if not (_hexed(fp, 64) and _hexed(admit, 64) and port.isdigit() and 0 < int(port) < 65536):
        raise ValueError("the relay line is incomplete: copy the whole line `pointe relay line` printed")
    host = q.get("host") or None
    if host is not None and not all(c.isalnum() or c in ".-:" for c in host):
        raise ValueError("the relay line's host is not a name or an address")
    return {"host": host, "port": int(port), "fp": fp, "admit": admit}


# ---------- the first message ----------

class NotTls(ValueError):
    pass


def parse_client_hello(handshake: bytes) -> tuple[str | None, list[str]]:
    """(server name, ALPN protocols) from a ClientHello handshake message (RFC 8446 4.1.2). ValueError if malformed."""
    if len(handshake) < 4 or handshake[0] != 1:
        raise ValueError("not a ClientHello")
    body = handshake[4:4 + int.from_bytes(handshake[1:4], "big")]
    at = 2 + 32  # legacy_version, random
    at += 1 + body[at]  # session id
    at += 2 + int.from_bytes(body[at:at + 2], "big")  # cipher suites
    at += 1 + body[at]  # compression methods
    if at + 2 > len(body):
        return None, []
    end = min(len(body), at + 2 + int.from_bytes(body[at:at + 2], "big"))
    at += 2
    name, protocols = None, []
    while at + 4 <= end:
        kind, size = int.from_bytes(body[at:at + 2], "big"), int.from_bytes(body[at + 2:at + 4], "big")
        data = body[at + 4:at + 4 + size]
        at += 4 + size
        if kind == 0 and len(data) >= 5 and data[2] == 0:  # server_name: list length, host_name type, length, name
            size = int.from_bytes(data[3:5], "big")
            name = data[5:5 + size].decode("ascii", "replace").lower().rstrip(".") or None
        elif kind == 16 and len(data) >= 2:  # application_layer_protocol_negotiation
            listed, i = data[2:2 + int.from_bytes(data[:2], "big")], 0
            while i < len(listed):
                size = listed[i]
                protocols.append(listed[i + 1:i + 1 + size].decode("ascii", "replace"))
                i += 1 + size
    return name, protocols


async def read_client_hello(reader: asyncio.StreamReader) -> tuple[bytes, str | None, list[str]]:
    """The whole first message, as it came (to replay it), with its server name and ALPN protocols. NotTls when the
    first byte is not a TLS handshake record (the caller may still answer `GET /health`)."""
    first = await reader.readexactly(1)
    if first != b"\x16":
        raise NotTls(first)
    raw, handshake = bytearray(first), bytearray()
    header = first + await reader.readexactly(4)
    raw += header[1:]
    while True:
        if header[0] != 0x16:
            raise ValueError("not a handshake record")
        size = int.from_bytes(header[3:5], "big")
        if size == 0 or size > 16384 + 2048:
            raise ValueError("a record of a size TLS does not send")
        fragment = await reader.readexactly(size)
        raw += fragment
        handshake += fragment
        if len(handshake) >= 4 and len(handshake) >= 4 + int.from_bytes(handshake[1:4], "big"):
            name, protocols = parse_client_hello(bytes(handshake))
            return bytes(raw), name, protocols
        if len(raw) > MAX_HELLO:
            raise ValueError("a ClientHello this long is not sent by a client")
        header = await reader.readexactly(5)
        raw += header


# ---------- the relay ----------

@dataclass
class _Pending:
    channel: str
    first: bytes
    reader: asyncio.StreamReader
    writer: asyncio.StreamWriter
    attached: asyncio.Future = field(default_factory=lambda: asyncio.get_running_loop().create_future())


@dataclass
class _Channel:
    id: str
    public: bytes
    writer: asyncio.StreamWriter
    address: str
    heard: float = field(default_factory=time.monotonic)


async def _send(writer: asyncio.StreamWriter, t: str, **fields) -> None:
    writer.write((json.dumps({"t": t, **fields}, separators=(",", ":")) + "\n").encode())
    await writer.drain()


async def _frame(reader: asyncio.StreamReader, timeout: float) -> dict | None:
    """One JSON line, or None for silence, a cut or anything malformed."""
    try:
        line = await asyncio.wait_for(reader.readuntil(b"\n"), timeout)
    except (asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError, OSError):
        return None
    try:
        frame = json.loads(line)
    except ValueError:
        return None
    return frame if isinstance(frame, dict) and isinstance(frame.get("t"), str) else None


def _close(writer: asyncio.StreamWriter | None) -> None:
    if writer is not None:
        with contextlib.suppress(Exception):
            writer.close()


class Relay:
    def __init__(self, identity: Identity, limits: Limits | None = None, host: str = "0.0.0.0", port: int = 443,
                 clock=time.monotonic):
        self.identity, self.limits, self.host, self.port, self._clock = identity, limits or Limits(), host, port, clock
        self.channels: dict[str, _Channel] = {}
        self.pending: dict[str, _Pending] = {}
        self.open = 0  # sockets held now
        self._per_source: dict[str, int] = {}
        self._buckets: dict[str, tuple[float, float]] = {}
        self._server: asyncio.base_events.Server | None = None
        self._tls = identity.context()
        self._tasks: set[asyncio.Task] = set()
        self.streams = 0  # joined streams now
        self._clients: dict[str, int] = {}  # channel id -> its clients, waiting or joined
        self._handshaking: dict[str, set[asyncio.Event]] = {}  # source -> its clients', each set once the client spoke

    async def start(self) -> "Relay":
        self._server = await asyncio.start_server(self._accepted, self.host, self.port, limit=MAX_LINE * 2,
                                                  reuse_address=True)
        self.port = self._server.sockets[0].getsockname()[1]
        self._spawn(self._pinger())
        log.info(f"relay listening on port {self.port}, certificate {self.identity.fingerprint[:16]}...")
        return self

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
        for channel in list(self.channels.values()):
            _close(channel.writer)
        for pending in list(self.pending.values()):
            _close(pending.writer)
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if self._server is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._server.wait_closed(), 2)

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def status(self) -> dict:
        """For `GET /health` from this machine: counts only, never a channel id or an address."""
        return {"ok": True, "channels": len(self.channels), "streams": self.streams}

    # ---- admission of a socket ----

    def _admit_source(self, source: str) -> bool:
        """A new socket from `source` (`_source`): within the relay's whole limit, and its source's share. A hub dials
        back once per client, at whatever rate strangers make it, so the source of a hub registered here has no rate
        limit and a socket cap with room for all of them; not unlimited, since strangers can share it (a carrier NAT, an
        office)."""
        lim = self.limits
        if self.open >= lim.connections:
            return False
        if any(_source(c.address) == source for c in self.channels.values()):
            return self._per_source.get(source, 0) < lim.clients_per_channel + HUB_SPARE
        if self._per_source.get(source, 0) >= lim.per_source:
            return False
        now = self._clock()
        most = float(lim.new_per_minute)
        tokens, then = self._buckets.get(source, (most, now))
        tokens = min(most, tokens + (now - then) * most / 60.0)
        if tokens < 1:
            self._buckets[source] = (tokens, now)
            return False
        self._buckets[source] = (tokens - 1, now)
        if len(self._buckets) > 65536:
            self._forget_quiet()
        return True

    def _forget_quiet(self) -> None:
        """An address quiet for a minute has its whole allowance back: its bucket is forgotten, not kept."""
        now = self._clock()
        self._buckets = {a: b for a, b in self._buckets.items() if now - b[1] < 60.0}

    async def _accepted(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername") or ("", 0)
        address = str(peer[0])
        source = _source(address)
        if not self._admit_source(source):
            _close(writer)
            return
        self.open += 1
        self._per_source[source] = self._per_source.get(source, 0) + 1
        try:
            await self._first(reader, writer, address)
        except Exception as e:  # noqa: BLE001  one socket's trouble never reaches another's
            log.debug(f"connection from {address} ended: {type(e).__name__}")
        finally:
            _close(writer)
            self.open -= 1
            self._per_source[source] -= 1
            if not self._per_source[source]:
                del self._per_source[source]

    async def _first(self, reader, writer, address: str) -> None:
        try:
            raw, name, protocols = await asyncio.wait_for(read_client_hello(reader), self.limits.hello_secs)
        except NotTls as e:
            await self._plain(bytes(e.args[0]), reader, writer, address)
            return
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ValueError, IndexError, ConnectionError):
            return  # silence, a slow first message, or not TLS: closed, said to nobody
        if ALPN in protocols:
            await self._hub(raw, reader, writer, address)
        else:
            await self._client(raw, name, reader, writer, address)

    async def _plain(self, first: bytes, reader, writer, address: str) -> None:
        """`GET /health` on the same port; anything else that is not TLS is closed. The counts show when a device or a
        call is live, so only a peer on this machine (the container's health check, `_health`) hears them."""
        try:
            line = first + await asyncio.wait_for(reader.readuntil(b"\n"), self.limits.hello_secs)
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError):
            return
        if line.split(b" ")[:2] != [b"GET", b"/health"]:
            return
        ip = _ip(address)
        body = json.dumps(self.status() if ip is not None and ip.is_loopback else {"ok": True}).encode()
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n"
                     + f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
        with contextlib.suppress(ConnectionError):
            await writer.drain()

    # ---- a client ----

    def _route(self, name: str | None) -> _Channel | None:
        """The hub a server name picks. A relay with one hub sends any other name there, but never a name that is a
        channel id: that device is another hub's, and would meet a certificate its pin refuses."""
        label = (name or "").split(".", 1)[0]
        if label in self.channels:
            return self.channels[label]
        if _CHANNEL.fullmatch(label):
            return None
        return next(iter(self.channels.values())) if len(self.channels) == 1 else None

    async def _client(self, first: bytes, name: str | None, reader, writer, address: str = "") -> None:
        """`address`: the client's, as this relay's socket saw it. It goes to the hub on its control link with `open`,
        so the hub counts wrong codes and unfinished connections per client, not per relay."""
        channel, source = self._route(name), _source(address)
        if channel is None or self._clients.get(channel.id, 0) >= self.limits.clients_per_channel:
            return
        if sum(not s.is_set() for s in self._handshaking.get(source, ())) >= self.limits.handshakes_per_source:
            return  # a stranger's silent clients cannot fill the hub's places from one address
        sid, spoke = secrets.token_hex(16), asyncio.Event()
        pending = self.pending[sid] = _Pending(channel.id, first, reader, writer)
        self._clients[channel.id] = self._clients.get(channel.id, 0) + 1
        self._handshaking.setdefault(source, set()).add(spoke)
        started = False
        try:
            await _send(channel.writer, "open", sid=sid, peer=address)
            hub_side = await asyncio.wait_for(pending.attached, self.limits.attach_secs)
            started = True
            await self._splice((reader, writer), hub_side, spoke)
        except (asyncio.TimeoutError, ConnectionError, OSError, RuntimeError):
            return
        finally:
            if not started and pending.attached.done() and not pending.attached.cancelled():
                pending.attached.result()[1].close()  # the hub attached as the wait ended: its side is let go
            self.pending.pop(sid, None)
            self._clients[channel.id] -= 1
            if not self._clients[channel.id]:
                del self._clients[channel.id]
            self._handshaking[source].discard(spoke)
            if not self._handshaking[source]:
                del self._handshaking[source]

    async def _splice(self, client: tuple, hub: tuple, spoke: asyncio.Event) -> None:
        """Copy both ways, byte for byte, at the rate limit, until either side ends or both go quiet. `spoke` is set
        when the client sends its first record of application data (_Records)."""
        (c_reader, c_writer), (h_reader, h_writer) = client, hub
        heard = [self._clock()]
        self.streams += 1
        pumps = [asyncio.ensure_future(self._pump(c_reader, h_writer, heard, spoke)),
                 asyncio.ensure_future(self._pump(h_reader, c_writer, heard))]
        idle = asyncio.ensure_future(self._idle(heard, spoke))
        try:
            await asyncio.wait([*pumps, idle], return_when=asyncio.FIRST_COMPLETED)
        finally:
            self.streams -= 1
            for task in (*pumps, idle):
                task.cancel()
            _close(c_writer)
            _close(h_writer)

    async def _pump(self, reader, writer, heard: list, spoke: asyncio.Event | None = None) -> None:
        lim, allowance, then = self.limits, float(self.limits.burst_bytes), self._clock()
        try:
            records = _Records() if spoke is not None else None
            while data := await reader.read(65536):
                if records is not None and records.feed(data):
                    spoke.set()
                    records = None
                heard[0] = now = self._clock()
                allowance = min(float(lim.burst_bytes), allowance + (now - then) * lim.bytes_per_sec) - len(data)
                then = now
                if allowance < 0:  # over the rate: held back before it is passed on, not after
                    await asyncio.sleep(-allowance / lim.bytes_per_sec)
                writer.write(data)
                await writer.drain()
        except (ConnectionError, OSError):
            pass

    async def _idle(self, heard: list, spoke: asyncio.Event) -> None:
        """Returns, which ends the stream, when the client sends no application data within handshake_secs (TLS 1.3 has
        it send its Finished in one a round trip after the hub's answer: a client that does not only holds a place), or
        when neither side sends for idle_secs."""
        try:
            await asyncio.wait_for(spoke.wait(), self.limits.handshake_secs)
        except asyncio.TimeoutError:
            return
        while True:
            left = self.limits.idle_secs - (self._clock() - heard[0])
            if left <= 0:
                return
            await asyncio.sleep(min(left, 5.0))

    # ---- a hub ----

    async def _tls_end(self, first: bytes, reader, writer):
        """End the hub's TLS here: the bytes already read are replayed into a socket pair whose other end asyncio's
        own TLS reads, so this relay never parses TLS records beyond the first message."""
        loop = asyncio.get_running_loop()
        inner, outer = socket.socketpair()
        inner.setblocking(False)
        outer.setblocking(False)
        o_reader, o_writer = await asyncio.open_connection(sock=outer)
        o_writer.write(first)
        feed = [asyncio.ensure_future(self._raw(reader, o_writer)), asyncio.ensure_future(self._raw(o_reader, writer))]
        t_reader = asyncio.StreamReader(limit=MAX_LINE * 2)
        protocol = asyncio.StreamReaderProtocol(t_reader)
        try:
            transport, _ = await loop.connect_accepted_socket(lambda: protocol, sock=inner, ssl=self._tls,
                                                              ssl_handshake_timeout=self.limits.hello_secs)
        except (ssl.SSLError, ConnectionError, OSError, asyncio.TimeoutError):
            for task in feed:
                task.cancel()
            _close(o_writer)
            inner.close()
            raise ConnectionError("the hub's TLS did not finish")
        return t_reader, asyncio.StreamWriter(transport, protocol, t_reader, loop), feed, o_writer

    @staticmethod
    async def _raw(reader, writer) -> None:
        try:
            while data := await reader.read(65536):
                writer.write(data)
                await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            _close(writer)

    async def _hub(self, first: bytes, reader, writer, address: str) -> None:
        try:
            t_reader, t_writer, feed, o_writer = await self._tls_end(first, reader, writer)
        except ConnectionError:
            return
        try:
            nonce = secrets.token_hex(32)
            await _send(t_writer, "challenge", nonce=nonce, v=LINE_VERSION)
            frame = await _frame(t_reader, self.limits.hello_secs)
            if frame is None:
                return
            public, signature = _hexbytes(frame.get("pub"), 32), _hexbytes(frame.get("sig"), 64)
            if frame["t"] == "register":
                await self._register(t_reader, t_writer, address, nonce, frame, public, signature)
            elif frame["t"] == "attach":
                await self._attach(t_reader, t_writer, nonce, frame, public, signature)
        finally:
            _close(t_writer)  # its last words (a refusal, TLS's close) still have to reach the hub: given a moment
            with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(feed[1]), 2.0)
            for task in feed:
                task.cancel()
            _close(o_writer)

    async def _register(self, reader, writer, address, nonce, frame, public, signature) -> None:
        admit = frame.get("admit")
        if not (isinstance(admit, str) and hmac.compare_digest(admit.encode(), admit_mac(self.identity.admit, nonce).encode())):
            log.warning(f"hub from {address} refused: wrong admission secret")
            return await _send(writer, "refused", why="admission")
        if public is None or signature is None or not _verify(public, signature, REGISTER + bytes.fromhex(nonce)):
            log.warning(f"hub from {address} refused: its signature does not match its key")
            return await _send(writer, "refused", why="signature")
        cid = channel_id(public)
        old = self.channels.get(cid)
        if old is None and len(self.channels) >= self.limits.channels:
            log.warning(f"hub from {address} refused: another hub uses this relay")
            return await _send(writer, "refused", why="full")
        channel = self.channels[cid] = _Channel(cid, public, writer, address)
        if old is not None:  # the same hub again (only its key signs for this id): the newer link wins
            _close(old.writer)
        log.info(f"channel {cid[:8]} registered from {address}")
        await _send(writer, "registered", channel=cid)
        try:
            while True:
                got = await _frame(reader, self.limits.dead_secs)
                if got is None:
                    return
                channel.heard = self._clock()
        finally:
            if self.channels.get(cid) is channel:
                del self.channels[cid]
                log.info(f"channel {cid[:8]} closed")
                for sid, pending in list(self.pending.items()):
                    if pending.channel == cid:
                        _close(pending.writer)

    async def _attach(self, reader, writer, nonce, frame, public, signature) -> None:
        sid = frame.get("sid")
        pending = self.pending.get(sid) if isinstance(sid, str) else None
        channel = self.channels.get(pending.channel) if pending else None
        if (pending is None or channel is None or public != channel.public or signature is None
                or not _verify(public, signature, ATTACH + bytes.fromhex(nonce) + sid.encode())
                or pending.attached.done()):
            return await _send(writer, "refused", why="attach")
        self.pending.pop(sid, None)
        await _send(writer, "attached")
        writer.write(pending.first)  # the client's first message, as it came
        await writer.drain()
        done = asyncio.get_running_loop().create_future()
        if pending.attached.done():  # the client gave up this very moment
            return
        pending.attached.set_result((reader, _Watched(writer, done)))
        await done  # the splice runs in the client's task; this one holds the hub side open until it ends

    async def _pinger(self) -> None:
        while True:
            await asyncio.sleep(self.limits.ping_secs)
            for channel in list(self.channels.values()):
                if self._clock() - channel.heard > self.limits.dead_secs:
                    _close(channel.writer)
                    continue
                # Not waited on: a hub whose link is stuck must not hold up the pings to the others.
                with contextlib.suppress(ConnectionError, OSError, RuntimeError):
                    channel.writer.write(b'{"t":"ping"}\n')
            self._forget_quiet()


class _Records:
    """A client's TLS records after its first message, read by their 5-byte headers only: whether one whole record of
    application data (type 23) has come, as TLS 1.3's Finished does. A ChangeCipherSpec, or the header of a record
    that never comes whole, is not a finished handshake. A forged whole one passes here; the hub's TLS then ends it,
    or, for a client that offered early data, holds it until its own handshake time."""

    def __init__(self):
        self._head, self._left, self._kind = b"", 0, 0

    def feed(self, data: bytes) -> bool:
        at = 0
        while at < len(data):
            if self._left:
                step = min(self._left, len(data) - at)
                self._left, at = self._left - step, at + step
                if not self._left and self._kind == 23:
                    return True
                continue
            take = 5 - len(self._head)
            self._head, at = self._head + data[at:at + take], at + take
            if len(self._head) == 5:
                self._kind, self._left, self._head = self._head[0], int.from_bytes(self._head[3:5], "big"), b""
                if not self._left and self._kind == 23:
                    return True
        return False


class _Watched:
    """A hub-side writer that resolves `done` when closed, so the attach task ends with the splice."""

    def __init__(self, writer: asyncio.StreamWriter, done: asyncio.Future):
        self._writer, self._done = writer, done

    def write(self, data: bytes) -> None:
        self._writer.write(data)

    async def drain(self) -> None:
        await self._writer.drain()

    def close(self) -> None:
        _close(self._writer)
        if not self._done.done():
            self._done.set_result(None)


def _hexbytes(value, size: int) -> bytes | None:
    if not isinstance(value, str) or len(value) != size * 2:
        return None
    try:
        return bytes.fromhex(value)
    except ValueError:
        return None


# ---------- the command ----------

def _state(given: str | None) -> Path:
    """Where the relay keeps its certificate and admission secret: --state, POINTE_RELAY_STATE (the container's
    volume), else beside Pointe's own state on this machine."""
    home = Path(os.environ.get("CLAUDE_VOICE_STATE") or Path.home() / ".claude-voice")
    return Path(given or os.environ.get("POINTE_RELAY_STATE") or home / "relay")


def _port(given: int | None) -> int:
    return given or int(os.environ.get("POINTE_RELAY_PORT") or 443)


async def _serve(state: Path, port: int) -> None:
    relay = await Relay(Identity(state), port=port).start()
    log.info("the line for `pointe link on --relay` holds this relay's admission secret, so it is never logged: "
             "`pointe relay line --host <this server's public address>` prints it (in the container: "
             "docker exec pointe-relay pointe-relay line --host <address>)")
    try:
        await asyncio.Event().wait()
    finally:
        await relay.stop()


def _health(port: int) -> int:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
            s.sendall(b"GET /health HTTP/1.1\r\nHost: relay\r\n\r\n")
            return 0 if s.recv(64).startswith(b"HTTP/1.1 200") else 1
    except OSError:
        return 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pointe relay", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int)
    serve.add_argument("--state")
    line = sub.add_parser("line")
    line.add_argument("--host", help="the address or name clients and the hub dial (default: POINTE_RELAY_HOST)")
    line.add_argument("--port", type=int, help="the public port, if not the one it listens on (a mapped container port)")
    line.add_argument("--state")
    health = sub.add_parser("health")
    health.add_argument("--port", type=int)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stderr)
    if args.command == "health":
        return _health(_port(args.port))
    try:
        if args.command == "serve":
            with contextlib.suppress(KeyboardInterrupt):
                asyncio.run(_serve(_state(args.state), _port(args.port)))
            return 0
        identity = Identity(_state(args.state))
    except BadState as e:
        print(f"pointe relay: {e}", file=sys.stderr)
        return 1
    host = args.host or os.environ.get("POINTE_RELAY_HOST")
    print(identity.line(host, args.port or int(os.environ.get("POINTE_RELAY_PUBLIC_PORT") or _port(None))))
    if not host:
        print("No host in this line: add --host <this server's public address or name>, or give it to "
              "pointe link on with --host.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
