"""How a fuzzed request reaches a listener, and what came back.

Two targets, one interface (`send(req) -> Response`, `health() -> bool`):
- SocketTarget: a real daemon over TCP, TLS for the phone listener, the request's exact bytes (malformed ones too).
- AsgiTarget: an ASGI app in this process, the scope built as uvicorn builds it; no socket, so no malformed HTTP.
Stdlib only. A WebSocket is opened by hand: the handshake, one masked frame, then whatever the server sends.
"""

import asyncio
import os
import socket
import ssl
import struct
import time
import urllib.parse
from dataclasses import dataclass, field

READ_CAP = 2 << 20  # bytes kept of one connection's answers: more is the daemon streaming, not answering
WS_LISTEN_SECS = 1.0  # after our frame: the hub answers a bad hello at once


@dataclass
class Answer:
    status: int | None
    headers: list  # [(name lowercased, value)], bytes
    body: bytes


@dataclass
class Response:
    responses: list = field(default_factory=list)  # every answer on the connection, in order
    ws_accepted: bool = False
    ws_frames: list = field(default_factory=list)  # what the server sent after accepting, as text
    ws_close: int | None = None
    error: str = ""  # no answer: "timeout", "refused", "reset"

    @property
    def status(self):
        if self.responses:
            return self.responses[0].status
        return 101 if self.ws_accepted else (self.error or "none")


def wire(req) -> bytes:
    """The request as sent: raw requests as generated; others with a Content-Length unless they carry their own framing,
    and Connection: close so one connection is one request."""
    if req.kind == "raw":
        return req.raw
    names = {name.lower() for name, _ in req.headers}
    lines = [b"%s %s HTTP/1.1" % (req.method.encode("latin-1"), req.target + (b"?" + req.query if req.query else b""))]
    lines += [name.encode("latin-1") + b": " + value for name, value in req.headers]
    if req.kind == "http":
        if not names & {"content-length", "transfer-encoding"} and (req.body or req.method in ("POST", "PUT", "PATCH")):
            lines.append(b"content-length: %d" % len(req.body))
        if "connection" not in names:
            lines.append(b"connection: close")
    return b"\r\n".join(lines) + b"\r\n\r\n" + (req.body if req.kind == "http" else b"")


# ---------- WebSocket frames (RFC 6455) ----------

def frame(payload: bytes, opcode: int = 1, mask: bool = True) -> bytes:
    size = len(payload)
    head = bytes([0x80 | opcode])
    flag = 0x80 if mask else 0
    if size < 126:
        head += bytes([flag | size])
    elif size < 1 << 16:
        head += bytes([flag | 126]) + struct.pack("!H", size)
    else:
        head += bytes([flag | 127]) + struct.pack("!Q", size)
    if not mask:
        return head + payload
    key = os.urandom(4)
    return head + key + bytes(b ^ key[i % 4] for i, b in enumerate(payload))


def unframe(data: bytes):
    """(opcode, payload, the bytes after it), or None while the frame is not all here."""
    if len(data) < 2:
        return None
    opcode, size, at = data[0] & 0x0F, data[1] & 0x7F, 2
    if size == 126:
        if len(data) < 4:
            return None
        size, at = struct.unpack("!H", data[2:4])[0], 4
    elif size == 127:
        if len(data) < 10:
            return None
        size, at = struct.unpack("!Q", data[2:10])[0], 10
    key = None
    if data[1] & 0x80:
        key, at = data[at:at + 4], at + 4
    if len(data) < at + size:
        return None
    payload = data[at:at + size]
    if key:
        payload = bytes(b ^ key[i % 4] for i, b in enumerate(payload))
    return opcode, payload, data[at + size:]


# ---------- HTTP answers ----------

def parse_answers(data: bytes) -> tuple[list, bytes]:
    """Every whole answer in `data`, and what follows the last (a 101's frames). Without a length, the rest is the body."""
    answers = []
    while data:
        head, sep, rest = data.partition(b"\r\n\r\n")
        if not sep or not head.startswith(b"HTTP/"):
            if data.strip():
                answers.append(Answer(None, [], data[:4096]))  # not HTTP: kept for the traceback oracle
            return answers, b""
        lines = head.split(b"\r\n")
        parts = lines[0].split(b" ", 2)
        try:
            status = int(parts[1])
        except (IndexError, ValueError):
            status = None
        headers = [(n.strip().lower(), v.strip()) for n, _, v in (line.partition(b":") for line in lines[1:])]
        values = dict(headers)
        if status == 101:
            answers.append(Answer(101, headers, b""))
            return answers, rest
        if b"chunked" in values.get(b"transfer-encoding", b"").lower():
            body, rest = _unchunk(rest)
        elif b"content-length" in values and values[b"content-length"].isdigit():
            size = int(values[b"content-length"])
            body, rest = rest[:size], rest[size:]
        else:
            body, rest = rest, b""
        answers.append(Answer(status, headers, body))
        data = rest
    return answers, b""


def _unchunk(data: bytes) -> tuple[bytes, bytes]:
    body = b""
    while True:
        line, sep, data = data.partition(b"\r\n")
        try:
            size = int(line.split(b";")[0], 16)
        except ValueError:
            return body, b""
        if not sep or size == 0:
            return body, data.partition(b"\r\n")[2]
        body, data = body + data[:size], data[size + 2:]


class SocketTarget:
    """A daemon on this machine: `port` its loopback listener, `tls_port` its phone listener (None: none)."""

    def __init__(self, port: int, tls_port: int | None, host: str = "127.0.0.1", timeout: float = 3.0,
                 raw_timeout: float = 1.0):
        self.port, self.tls_port, self.host, self.timeout, self.raw_timeout = port, tls_port, host, timeout, raw_timeout
        self._tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self._tls.check_hostname, self._tls.verify_mode = False, ssl.CERT_NONE  # the fuzzer attacks; it trusts nothing

    def _connect(self, listener: str):
        port = self.port if listener == "loop" else self.tls_port
        sock = socket.create_connection((self.host, port), timeout=self.timeout)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if listener == "tls":
            sock = self._tls.wrap_socket(sock)
        return sock

    def send(self, req) -> Response:
        try:
            sock = self._connect(req.listener)
        except ConnectionRefusedError:
            return Response(error="refused")
        except (OSError, ssl.SSLError) as e:
            return Response(error=f"connect: {type(e).__name__}")
        with sock:
            try:
                sock.sendall(wire(req))
            except (BrokenPipeError, ConnectionResetError, ssl.SSLError, socket.timeout):
                pass  # answered and closed before taking it all (a 403 to a huge body): read what it said
            if req.kind == "ws":
                return self._websocket(sock, req)
            data, error = self._read(sock, lambda got: False, self.raw_timeout if req.kind == "raw" else None)
        answers, _ = parse_answers(data)
        return Response(responses=answers, error=error if not answers else "")

    def _read(self, sock, enough, until: float | None = None) -> tuple[bytes, str]:
        data, error = b"", ""
        end = time.monotonic() + (self.timeout if until is None else until)
        while len(data) < READ_CAP and not enough(data):
            left = end - time.monotonic()
            if left <= 0:
                error = "timeout"
                break
            sock.settimeout(left)
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                error = "timeout"
                break
            except (ConnectionResetError, ssl.SSLError, OSError):
                error = "reset"
                break
            if not chunk:
                break
            data += chunk
        return data, error

    def _websocket(self, sock, req) -> Response:
        data, error = self._read(sock, lambda got: b"\r\n\r\n" in got)
        answers, rest = parse_answers(data)
        if not answers or answers[0].status != 101:
            more, _ = self._read(sock, lambda got: _whole(data + got), 0.5)  # the rest of a refusal's body
            answers, _ = parse_answers(data + more)
            return Response(responses=answers, error=error if not answers else "")
        got = Response(responses=answers, ws_accepted=True)
        opcode = 2 if not _text(req.ws_message) else 1
        try:
            sock.sendall(frame(req.ws_message, opcode))
        except (OSError, ssl.SSLError):
            pass
        more, _ = self._read(sock, lambda d: _closed(rest + d), WS_LISTEN_SECS)
        rest += more
        while (one := unframe(rest)) is not None:
            opcode, payload, rest = one
            if opcode == 8:
                got.ws_close = struct.unpack("!H", payload[:2])[0] if len(payload) >= 2 else 1005
                break
            got.ws_frames.append(payload.decode("utf-8", "replace"))
        return got

    def health(self) -> bool:
        """GET /voice/health answers {"ok": true}, twice tried a second apart."""
        for attempt in range(2):
            req = _Health(self.port)
            got = self.send(req)
            if got.responses and got.responses[0].status == 200 and got.responses[0].body.startswith(b'{"ok":true'):
                return True
            if attempt == 0:
                time.sleep(1.0)
        return False


def _whole(data: bytes) -> bool:
    """One answer is all here: a WebSocket refusal keeps the connection open, so its end is its length."""
    head, sep, rest = data.partition(b"\r\n\r\n")
    if not sep:
        return False
    values = dict((n.strip().lower(), v.strip()) for n, _, v in (line.partition(b":") for line in head.split(b"\r\n")[1:]))
    if b"content-length" in values and values[b"content-length"].isdigit():
        return len(rest) >= int(values[b"content-length"])
    if b"chunked" in values.get(b"transfer-encoding", b"").lower():
        return rest.endswith(b"0\r\n\r\n")
    return False


def _closed(data: bytes) -> bool:
    while (one := unframe(data)) is not None:
        if one[0] == 8:
            return True
        data = one[2]
    return False


def _text(message: bytes) -> bool:
    try:
        message.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


class _Health:
    """The one request the fuzzer makes on purpose: the open health route, as a script on this machine asks it."""

    kind, listener, method, target, query, body, index = "http", "loop", "GET", b"/voice/health", b"", b"", 0

    def __init__(self, port: int):
        self.headers = (("Host", b"127.0.0.1:%d" % port),)


class AsgiTarget:
    """An ASGI app in this process. `port` and `tls_port` go into the scope only, as the port that accepted the
    connection (Remote.on_tls_listener reads it): nothing listens on them."""

    def __init__(self, app, port: int, tls_port: int, timeout: float = 5.0):
        self.app, self.port, self.tls_port, self.timeout = app, port, tls_port, timeout
        self.loop = asyncio.new_event_loop()

    def close(self) -> None:
        self.loop.close()

    def scope(self, req, kind: str) -> dict:
        tls = req.listener == "tls"
        headers = [(name.lower().encode("latin-1"), value) for name, value in req.headers]
        if kind == "http" and req.body and not any(n in (b"content-length", b"transfer-encoding") for n, _ in headers):
            headers.append((b"content-length", str(len(req.body)).encode()))
        path = urllib.parse.unquote(req.target.decode("latin-1"))
        return {"type": kind, "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1",
                "method": req.method, "scheme": ("https" if tls else "http") if kind == "http" else ("wss" if tls else "ws"),
                "path": path, "raw_path": req.target, "query_string": req.query, "root_path": "", "headers": headers,
                "server": ("127.0.0.1", self.tls_port if tls else self.port), "client": ("127.0.0.1", 40000 + req.index % 20000),
                "subprotocols": [], "state": {}}

    def send(self, req) -> Response:
        if req.kind == "raw":
            raise ValueError("malformed HTTP needs a socket: generate with raw=False in process")
        run = self._websocket(req) if req.kind == "ws" else self._http(req, self.scope(req, "http"))
        return self.loop.run_until_complete(run)

    def health(self) -> bool:
        got = self.loop.run_until_complete(self._http(_Health(self.port), self.scope(_Health(self.port), "http")))
        return bool(got.responses) and got.responses[0].status == 200

    async def _http(self, req, scope) -> Response:
        status, headers, chunks, done, given = None, [], [], asyncio.Event(), False

        async def receive():
            nonlocal given
            if not given:
                given = True
                return {"type": "http.request", "body": req.body, "more_body": False}
            await done.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            nonlocal status, headers
            if message["type"] == "http.response.start":
                status, headers = message["status"], [(n.lower(), v) for n, v in message.get("headers", [])]
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))
                if not message.get("more_body"):
                    done.set()
        error = ""
        try:
            await asyncio.wait_for(self.app(scope, receive, send), self.timeout)
        except asyncio.TimeoutError:
            error = "timeout"
        except Exception as e:  # noqa: BLE001  the server would log it and answer 500 if it had not answered
            error = f"raised {type(e).__name__}"
        done.set()
        if status is None:
            return Response(error=error or "none")
        return Response(responses=[Answer(status, headers, b"".join(chunks))], error=error)

    async def _websocket(self, req) -> Response:
        got, closed = Response(), asyncio.Event()
        refused_status, connected, given = None, False, False

        async def receive():
            nonlocal connected, given
            if not connected:
                connected = True
                return {"type": "websocket.connect"}
            if got.ws_accepted and req.ws_message is not None and not given:
                given = True
                return ({"type": "websocket.receive", "text": req.ws_message.decode()} if _text(req.ws_message)
                        else {"type": "websocket.receive", "bytes": req.ws_message})
            try:
                await asyncio.wait_for(closed.wait(), WS_LISTEN_SECS)
            except asyncio.TimeoutError:
                pass
            return {"type": "websocket.disconnect", "code": 1000}

        async def send(message):
            nonlocal refused_status
            kind = message["type"]
            if kind == "websocket.accept":
                got.ws_accepted = True
            elif kind == "websocket.send":
                got.ws_frames.append(message.get("text") or (message.get("bytes") or b"").decode("utf-8", "replace"))
            elif kind == "websocket.close":
                got.ws_close = message.get("code", 1000)
                refused_status = refused_status or (None if got.ws_accepted else 403)  # uvicorn answers 403
                closed.set()
            elif kind == "websocket.http.response.start":
                refused_status = message["status"]
                closed.set()
        try:
            await asyncio.wait_for(self.app(self.scope(req, "websocket"), receive, send), self.timeout)
        except asyncio.TimeoutError:
            got.error = "timeout"
        except Exception as e:  # noqa: BLE001
            got.error = f"raised {type(e).__name__}"
        status = 101 if got.ws_accepted else refused_status
        if status is not None:
            got.responses = [Answer(status, [], b"")]
        return got
