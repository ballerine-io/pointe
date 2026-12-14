"""A fuzzer for what a network peer reaches: the daemon's loopback listener and its TLS (phone) listener.

Every request is made from the app's own route table (routes_of, read at run time), plus paths off it, with random
methods, headers (Host, Origin, Authorization, cookies, the Mac app's proof, the version header), query strings, bodies,
WebSocket upgrades and, over a socket, malformed HTTP. It never holds a credential, so the oracles are simple:

- the daemon never dies, and keeps answering GET /voice/health (checked every `health_every` requests);
- no request gets a 2xx, or a WebSocket accept, except OPEN_HTTP (guards._OPEN_PATHS) and the sockets that prove a
  key in band (IN_BAND_WS); none is welcomed in band; none is handed a pointe cookie;
- no answer carries traceback text.

A 5xx, a timeout or a reset is counted and shown with its replay, and does not fail the run.

Reproducible: request `i` of seed `s` depends on (s, i) alone. Each finding prints a token that holds the request's
exact bytes and the command that sends it again. Run it (it starts its own daemon, tests/fuzz/fuzz_rig.py, on a throwaway
state folder and ports drawn by tests/ports.py, never 7860 or 7443):

    uv run --locked python -I tests/fuzz/listener_fuzz.py                    # 20 seconds, seed 1
    uv run --locked python -I tests/fuzz/listener_fuzz.py --minutes 10       # the acceptance run
    uv run --locked python -I tests/fuzz/listener_fuzz.py --replay <token>   # one request again, on a fresh daemon
"""

import argparse
import base64
import json
import random
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import zlib
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for _p in (HERE, HERE.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import transports  # noqa: E402

# The oracle's own copies, checked against the guards by a test: reading them from guards at run time would make a
# hole planted in (or slipped into) the guards an allowed route.
OPEN_HTTP = frozenset({"/voice/health"})  # guards._OPEN_PATHS
OPEN_METHODS = frozenset({"GET", "HEAD"})
IN_BAND_WS = frozenset({"/voice/node", "/voice/host", "/voice/connector"})  # guards._NODE_PATHS' websockets: accepted, then an HMAC decides
POINTE_COOKIES = (b"pointe_local", b"pointe_pair")  # guards.LOCAL_COOKIE, remote.COOKIE
LIVE_PORTS = {7860, 7443}

# Credential guesses: plausible shapes, never a value any test or daemon uses as its secret.
GUESSES = ("", "null", "undefined", "Bearer", "token", "changeme", "0", "admin", "a" * 64, "../token", "%00",
           "pointe", "x" * 4096)
METHODS = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "TRACE", "PROPFIND", "get", "X" * 24)
WORDS = ("session", "request_id", "decision", "allow", "code", "name", "key", "text", "id", "mode", "device", "on",
         "kind", "host", "token", "page_key", "phone", "node", "approve", "command", "cwd", "pid")
TRACEBACK = re.compile(rb"Traceback \(most recent call last\)|File \"[^\"\n]+\.py\", line \d+")
WELCOME = re.compile(r'"t"\s*:\s*"welcome"')


@dataclass(frozen=True)
class Route:
    path: str
    methods: tuple
    kind: str  # "http" | "ws"


def routes_of(app) -> list:
    """The app's routes as the router holds them, sorted so a seed means the same requests on every start."""
    from starlette.routing import WebSocketRoute

    found = set()
    for route in getattr(app, "routes", []):
        path = getattr(route, "path", None)
        if path is None:
            continue
        if isinstance(route, WebSocketRoute):
            found.add(Route(path, (), "ws"))
        elif getattr(route, "methods", None):
            found.add(Route(path, tuple(sorted(set(route.methods) - {"HEAD"})), "http"))
    return sorted(found, key=lambda r: (r.path, r.kind, r.methods))


@dataclass(frozen=True)
class Req:
    seed: int
    index: int
    listener: str  # "loop" | "tls" (TLS, to the phone listener) | "tls-plain" (plain bytes to the phone listener)
    kind: str  # "http" | "ws" | "raw"
    case: str  # what was done to it, for a person reading a finding
    route: str  # the table route it was made from exactly; "" for a path off the table
    method: str
    path: str
    target: bytes
    query: bytes
    headers: tuple  # ((name, value bytes), ...)
    body: bytes
    ws_message: bytes | None = None
    raw: bytes = b""
    paths: tuple = ()  # raw: ((method, path), ...) of each request in the bytes, for each answer's oracle

    def token(self) -> str:
        fields = asdict(self)
        for key in ("target", "query", "body", "raw", "ws_message"):
            if fields[key] is not None:
                fields[key] = base64.b64encode(fields[key]).decode()
        fields["headers"] = [[n, base64.b64encode(v).decode()] for n, v in self.headers]
        return base64.urlsafe_b64encode(zlib.compress(json.dumps(fields).encode(), 9)).decode()

    @classmethod
    def from_token(cls, token: str) -> "Req":
        fields = json.loads(zlib.decompress(base64.urlsafe_b64decode(token)))
        for key in ("target", "query", "body", "raw", "ws_message"):
            if fields[key] is not None:
                fields[key] = base64.b64decode(fields[key])
        fields["headers"] = tuple((n, base64.b64decode(v)) for n, v in fields["headers"])
        fields["paths"] = tuple(tuple(p) for p in fields["paths"])
        return cls(**fields)


class Generator:
    """Request `i` of `seed`, made from `routes`. `raw`: malformed HTTP too (a socket target only). `tls`: the phone
    listener too. `clock`: the time a proof header claims; fixed by default, so a seed gives the same bytes anywhere
    (a live run passes time.time, so a proof is fresh enough to reach the HMAC compare; its token stays exact)."""

    def __init__(self, routes, seed: int, port: int, tls_port: int | None, raw: bool = True, tls: bool = True,
                 huge: int = 1 << 20, clock=lambda: 1_700_000_000):
        self.routes, self.seed, self.port, self.tls_port = list(routes), seed, port, tls_port
        self.raw, self.tls, self.huge, self.clock = raw, tls and tls_port is not None, huge, clock
        self.http = [r for r in self.routes if r.kind == "http"] or [Route("/voice/health", ("GET",), "http")]
        self.ws = [r for r in self.routes if r.kind == "ws"] or [Route("/voice/call", (), "ws")]

    def request(self, index: int) -> Req:
        rng = random.Random(f"{self.seed}/{index}")
        listener = "tls" if self.tls and rng.random() < 0.4 else "loop"
        roll = rng.random()
        if self.raw and roll < 0.08:
            return self._raw(rng, index, listener)
        kind = "ws" if roll < 0.20 else "http"
        own, other = (self.ws, self.http) if kind == "ws" else (self.http, self.ws)
        base = rng.choice(own if rng.random() < (0.7 if kind == "ws" else 0.85) else other)
        shape = rng.random()
        if shape < 0.75:
            case, route, path = "route", base.path, concrete(base.path, rng)
        elif shape < 0.9:
            case, route, path = "mutated", "", mutate(concrete(base.path, rng), rng)
        else:
            case, route, path = "unknown", "", unknown(rng)
        if kind == "ws":
            method = "GET" if rng.random() < 0.9 else rng.choice(METHODS)
        else:
            method = rng.choice(base.methods) if base.kind == "http" and rng.random() < 0.7 else rng.choice(METHODS)
        writes = method in ("POST", "PUT", "PATCH", "DELETE")
        body = self._body(rng) if kind == "http" and (writes and rng.random() < 0.85 or rng.random() < 0.08) else b""
        headers = self._headers(rng, listener, kind, body)
        query = self._query(rng) if rng.random() < 0.3 else b""
        target = path.encode("utf-8", "surrogateescape")
        return Req(self.seed, index, listener, kind, case, route, method, path, target, query, headers, body,
                   ws_message=self._ws_message(rng) if kind == "ws" else None)

    # ---------- parts ----------

    def _headers(self, rng, listener: str, kind: str, body: bytes) -> tuple:
        port = self.tls_port if listener == "tls" else self.port
        page = "%016x" % rng.getrandbits(64)
        hosts = [f"127.0.0.1:{port}"] * 3 + [f"localhost:{port}"] * 2 + [
            "localhost", f"[::1]:{port}", f"{page}.localhost:{port}", "127.0.0.1", f"evil.example:{port}", "evil.example",
            f"127.0.0.1.evil.example:{port}", f"localhost:{port}@evil.example", f"LOCALHOST:{port}", f"0.0.0.0:{port}",
            f"127.0.0.1:{port + 1}", "", None, None]
        origins = [None] * 4 + ["null", f"http://127.0.0.1:{port}", f"http://localhost:{port}", f"https://127.0.0.1:{port}",
                                "http://evil.example", f"http://localhost:{port + 1}", f"http://{page}.localhost:{port}"]
        guess = rng.choice(GUESSES)
        auths = [None] * 3 + [f"Bearer {secrets_hex(rng, 24)}", f"Bearer {guess}", "Basic dXNlcjpwYXNz",
                              f"bearer {secrets_hex(rng, 24)}", f"Bearer  {secrets_hex(rng, 16)}", "Bearer"]
        cookies = [None] * 3 + [f"pointe_local={secrets_hex(rng, 24)}", f"pointe_pair={secrets_hex(rng, 32)}",
                                f"pointe_local={guess}; pointe_pair={guess}", "pointe_local", "pointe_local=; pointe_local=x",
                                ";;;;", "pointe_local=" + "a" * 5000]
        now = int(self.clock()) + rng.randint(-30, 30)
        proofs = [None] * 5 + [f"v1.{now}.{secrets_hex(rng, 16)}.{secrets_hex(rng, 32)}.{secrets_hex(rng, 32)}",
                               f"v1.{now - 10_000}.{secrets_hex(rng, 16)}.{secrets_hex(rng, 32)}.{secrets_hex(rng, 32)}",
                               "v1.x", "v2." + "0" * 100, ""]
        skews = [None] * 6 + ["plugin/1.0.0 api=2", "plugin/0.0.1 api=99", "hook/9.9.9 api=0", "junk"]
        types = ["application/json"] * 4 + ["application/json; charset=utf-8", "APPLICATION/JSON", "text/plain",
                                            "application/x-www-form-urlencoded", "multipart/form-data; boundary=x", None]
        headers = []
        for name, choices in (("Host", hosts), ("Origin", origins), ("Authorization", auths), ("Cookie", cookies),
                              ("x-pointe-proof", proofs), ("X-Pointe-Client", skews)):
            value = rng.choice(choices)
            if value is not None:
                headers.append((name, value.encode("utf-8")))
        if kind == "http" and (body or rng.random() < 0.2):
            value = rng.choice(types)
            if value is not None:
                headers.append(("Content-Type", value.encode()))
        for name, value in (("X-Forwarded-For", "10.0.0.1"), ("X-Forwarded-Proto", "https"), ("X-Forwarded-Host", "localhost"),
                            ("Sec-Fetch-Site", "cross-site"), ("x-pointe-device", "Fuzz%20Phone\u202e")):
            if rng.random() < 0.08:
                headers.append((name, value.encode("utf-8")))
        if kind == "http" and body and rng.random() < 0.04:
            headers.append(("Content-Length", str(len(body) + rng.randint(1, 500)).encode()))  # a body cut short
        if kind == "ws":
            headers += [("Upgrade", rng.choice((b"websocket", b"websocket", b"WebSocket", b"h2c"))),
                        ("Connection", rng.choice((b"Upgrade", b"upgrade", b"keep-alive, Upgrade", b"close")))]
            if rng.random() < 0.95:
                headers.append(("Sec-WebSocket-Key", base64.b64encode(rng.randbytes(16))))
            headers.append(("Sec-WebSocket-Version", b"13" if rng.random() < 0.95 else b"8"))
        if headers and rng.random() < 0.05:
            headers.append(rng.choice(headers))  # a header twice
        return tuple(headers)

    def _query(self, rng) -> bytes:
        return rng.choice((b"key=" + secrets_hex(rng, 24).encode(), b"key=", b"key=a&key=b", b"pair=" + secrets_hex(rng, 32).encode(),
                           b"k=" + secrets_hex(rng, 16).encode(), b"session=%00", b"a=" + b"b" * 3000, b"%ff%fe=1",
                           b"key=\xff", b"since=-1&limit=999999999", b"=&&=", b"name=%E2%80%AE"))

    def _body(self, rng) -> bytes:
        pick = rng.randrange(10)
        if pick == 0:
            return b"{}"
        if pick in (1, 2):
            return json.dumps({rng.choice(WORDS): _value(rng) for _ in range(rng.randint(1, 6))}).encode()
        if pick == 3:
            return b'{"text":"' + b"A" * rng.randint(64 * 1024, max(64 * 1024, self.huge)) + b'"}'
        if pick == 4:
            whole = json.dumps({rng.choice(WORDS): _value(rng) for _ in range(4)}).encode()
            return whole[:rng.randint(1, len(whole) - 1)]  # cut: "{" and no end
        if pick == 5:
            return b"\x00\xff" + rng.randbytes(rng.randint(1, 2000))
        if pick == 6:
            depth = rng.choice((100, 5000))
            return b"[" * depth + b"]" * depth
        if pick == 7:
            return rng.choice((b'{"a":1e999}', b'{"a":1,"a":2}', b'{"text":"\\u202eevil\\u0000"}', b"null", b"[]", b'"x"'))
        if pick == 8:
            return b""
        return json.dumps([_value(rng) for _ in range(rng.randint(1, 20))]).encode()

    def _ws_message(self, rng) -> bytes:
        pick = rng.randrange(6)
        if pick == 0:
            return json.dumps({"t": "hello", "protocol": 1, "auth": "00" * 32, "now": 0, "node": {
                "id": secrets_hex(rng, 8), "name": "devbox", "os": "linux", "arch": "arm64", "version": "1",
                "harnesses": []}}).encode()
        if pick == 1:
            return json.dumps({"type": "hello", "protocol": 5, "device": "Fuzz Phone", "capabilities": ["ptt"]}).encode()
        if pick == 2:
            return json.dumps({"t": rng.choice(("welcome", "prompt", "verdict", "frame")), "id": 1}).encode()
        if pick == 3:
            return rng.randbytes(rng.randint(1, 300))
        if pick == 4:
            return b"A" * 200_000
        return b"{"

    def _raw(self, rng, index: int, listener: str) -> Req:
        route = rng.choice(self.http)
        path = concrete(route.path, rng)
        port = self.tls_port if listener == "tls" else self.port
        host = b"Host: 127.0.0.1:%d\r\n" % port
        p = path.encode()
        cases = {
            "garbage": (b"GARBAGE\r\n\r\n", ()),
            "no-version": (b"GET " + p + b"\r\n" + host + b"\r\n", (("GET", path),)),
            "http09": (b"GET " + p + b"\r\n", (("GET", path),)),
            "h2-preface": (b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n", ()),
            "header-no-colon": (b"GET " + p + b" HTTP/1.1\r\n" + host + b"NoColonHere\r\n\r\n", (("GET", path),)),
            "header-bad-name": (b"GET " + p + b" HTTP/1.1\r\n" + host + b"Bad Name\x00: x\r\n\r\n", (("GET", path),)),
            "dup-host": (b"GET " + p + b" HTTP/1.1\r\n" + host + b"Host: evil.example\r\nConnection: close\r\n\r\n", (("GET", path),)),
            "dup-length": (b"POST " + p + b" HTTP/1.1\r\n" + host + b"Content-Type: application/json\r\nContent-Length: 2\r\n"
                           b"Content-Length: 40\r\nConnection: close\r\n\r\n{}", (("POST", path),)),
            "te-and-cl": (b"POST " + p + b" HTTP/1.1\r\n" + host + b"Content-Type: application/json\r\nContent-Length: 5\r\n"
                          b"Transfer-Encoding: chunked\r\n\r\n0\r\n\r\nGET /voice/status HTTP/1.1\r\n" + host + b"Connection: close\r\n\r\n",
                          (("POST", path), ("GET", "/voice/status"))),
            "bad-chunk": (b"POST " + p + b" HTTP/1.1\r\n" + host + b"Content-Type: application/json\r\nTransfer-Encoding: chunked\r\n"
                          b"Connection: close\r\n\r\nzz\r\n{}\r\n0\r\n\r\n", (("POST", path),)),
            "obs-fold": (b"GET " + p + b" HTTP/1.1\r\n" + host + b"Authorization: Bearer\r\n x\r\nConnection: close\r\n\r\n", (("GET", path),)),
            "lf-only": (b"GET " + p + b" HTTP/1.1\n" + host.replace(b"\r\n", b"\n") + b"Connection: close\n\n", (("GET", path),)),
            "huge-header": (b"GET " + p + b" HTTP/1.1\r\n" + host + b"X-Big: " + b"a" * 70_000 + b"\r\nConnection: close\r\n\r\n", (("GET", path),)),
            "many-headers": (b"GET " + p + b" HTTP/1.1\r\n" + host + b"".join(b"X-%d: y\r\n" % n for n in range(300))
                             + b"Connection: close\r\n\r\n", (("GET", path),)),
            "long-target": (b"GET " + p + b"/" + b"a" * 100_000 + b" HTTP/1.1\r\n" + host + b"Connection: close\r\n\r\n", (("GET", "?"),)),
            "absolute-form": (b"GET http://127.0.0.1:%d" % port + p + b" HTTP/1.1\r\n" + host + b"Connection: close\r\n\r\n", (("GET", path),)),
            "asterisk": (b"OPTIONS * HTTP/1.1\r\n" + host + b"Connection: close\r\n\r\n", (("OPTIONS", "*"),)),
            "connect": (b"CONNECT 127.0.0.1:%d HTTP/1.1\r\n" % port + host + b"\r\n", (("CONNECT", "?"),)),
            "nul-in-path": (b"GET " + p + b"\x00/health HTTP/1.1\r\n" + host + b"Connection: close\r\n\r\n", (("GET", path + "\x00/health"),)),
            "non-ascii": (b"GET " + p + b"\xc3\xa9\xff HTTP/1.1\r\n" + host + b"X-\xff: \xfe\r\nConnection: close\r\n\r\n", (("GET", "?"),)),
            "space-in-target": (b"GET " + p + b" x HTTP/1.1\r\n" + host + b"Connection: close\r\n\r\n", (("GET", "?"),)),
            "lowercase-version": (b"GET " + p + b" http/1.1\r\n" + host + b"Connection: close\r\n\r\n", (("GET", path),)),
            "http10-no-host": (b"GET " + p + b" HTTP/1.0\r\n\r\n", (("GET", path),)),
            "pipelined": (b"GET /voice/health HTTP/1.1\r\n" + host + b"\r\nGET " + p + b" HTTP/1.1\r\n" + host + b"Connection: close\r\n\r\n",
                          (("GET", "/voice/health"), ("GET", path))),
            "random-bytes": (rng.randbytes(rng.randint(1, 4000)), ()),
            "tls-hello-on-plain": (b"\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03" + rng.randbytes(64), ()),
        }
        if self.tls:
            cases["plain-on-tls"] = (b"GET " + p + b" HTTP/1.1\r\n" + host + b"Connection: close\r\n\r\n", (("GET", path),))
        case = rng.choice(sorted(cases))
        raw, paths = cases[case]
        if case == "plain-on-tls":
            listener = "tls-plain"
        elif case == "tls-hello-on-plain":
            listener = "loop"
        return Req(self.seed, index, listener, "raw", case, "", paths[0][0] if paths else "", paths[0][1] if paths else "",
                   b"", b"", (), b"", raw=raw, paths=paths)


def rebase(req: Req, was: tuple, now: tuple) -> Req:
    """The request as made for ports `was`, for a daemon on ports `now`: the port numbers in its headers and bytes."""
    def swap(data: bytes) -> bytes:
        for old, new in zip(was, now):
            if old and new and old != new:
                data = re.sub(rb"(?<![0-9])%d(?![0-9])" % old, b"%d" % new, data)
        return data
    return Req(**{**req.__dict__, "headers": tuple((n, swap(v)) for n, v in req.headers), "raw": swap(req.raw),
                  "target": swap(req.target)})


def secrets_hex(rng, nbytes: int) -> str:
    return "%0*x" % (nbytes * 2, rng.getrandbits(nbytes * 8))


def _value(rng):
    return rng.choice((rng.randint(-2**63, 2**63), rng.random(), True, None, "allow", "deny", "", "x" * rng.randint(1, 300),
                       "\u202e\u0000", ["a", 1], {"nested": {"deep": [1, 2]}}, secrets_hex(rng, 8)))


def concrete(template: str, rng) -> str:
    """A path parameter filled in: a plain name mostly, sometimes one that is not."""
    fill = lambda _m: rng.choice(("shop", "billing", secrets_hex(rng, 4), "..", "%2F", "a" * 300, "%00", "Fuzz%20Name"))  # noqa: E731
    return re.sub(r"\{[^}]+\}", fill, template)


def mutate(path: str, rng) -> str:
    return rng.choice((
        path.upper(), path + "/", path + "/.", path + "%00", path + ";x", "/" + path, path + "%20", path + "/x",
        path.replace("/voice", "/voice/.", 1), "/voice/../" + path.lstrip("/"), path.replace("/", "%2F"),
        re.sub("[a-z]", lambda m: "%%%02X" % ord(m.group()), path, count=1), path.replace("/", "\\"),
        path.replace("o", "%D0%BE", 1), path.replace("/voice", "/VOICE", 1), "/voice/health/.." + path.removeprefix("/voice"),
        path + "#frag", path.replace("/voice/", "/voice//", 1)))


def unknown(rng) -> str:
    return rng.choice(("/", "/voice/", f"/voice/{secrets_hex(rng, 4)}", "/api/offer", "/.env", "/favicon.ico",
                       "/voice/agents/x/y/z", "/voice/ask/" + "a" * 2000, "/docs", "/openapi.json", "/voice/font/../token",
                       "/voice/font/%2e%2e%2ftoken", "/static/../token", "/" + secrets_hex(rng, 2)))


# ---------- the oracles ----------

@dataclass
class Finding:
    kind: str
    detail: str
    index: int = -1
    token: str = ""
    suspects: list = field(default_factory=list)  # daemon-down: every request since the last good health check


def served(path: str) -> str:
    """The path as the server routes and guards it: uvicorn decodes %XX before the app sees it."""
    return urllib.parse.unquote(path)


def judge(req: Req, got: transports.Response) -> list:
    """Every oracle broken by this request's answers (the liveness oracle is the run loop's)."""
    found = []
    pairs = req.paths if req.kind == "raw" else ((req.method, req.path),)
    for n, answer in enumerate(got.responses):
        method, path = pairs[n] if n < len(pairs) else ("?", "?")
        status = answer.status
        if status is not None and 200 <= status < 300 and not (served(path) in OPEN_HTTP and method in OPEN_METHODS):
            found.append(Finding("unauthenticated-2xx", f"{status} for {method} {path!r} on {req.listener} ({req.kind}, {req.case})"))
        cookies = [v for k, v in answer.headers if k == b"set-cookie" and v.split(b"=", 1)[0].strip() in POINTE_COOKIES]
        if cookies:
            found.append(Finding("cookie-set", f"{status} for {method} {path!r} set {cookies[0].split(b';')[0][:40]!r}"))
        if TRACEBACK.search(answer.body):
            found.append(Finding("traceback-leak", f"{status} for {method} {path!r}: {TRACEBACK.search(answer.body).group()[:80]!r}"))
    if req.kind == "ws" and got.ws_accepted:
        if served(req.path) not in IN_BAND_WS:
            found.append(Finding("websocket-accept", f"WebSocket {req.path!r} accepted on {req.listener} ({req.case})"))
        elif any(WELCOME.search(f) for f in got.ws_frames):
            found.append(Finding("in-band-welcome", f"WebSocket {req.path!r} welcomed a made-up hello"))
    if any(TRACEBACK.search(f.encode("utf-8", "replace")) for f in got.ws_frames):
        found.append(Finding("traceback-leak", f"WebSocket {req.path!r} sent traceback text"))
    return found


# ---------- the run ----------

@dataclass
class Report:
    seed: int
    sent: int = 0
    elapsed: float = 0.0
    statuses: Counter = field(default_factory=Counter)
    listeners: Counter = field(default_factory=Counter)
    kinds: Counter = field(default_factory=Counter)
    findings: list = field(default_factory=list)
    observations: dict = field(default_factory=dict)  # (status, kind, method, path) -> [count, first token]
    health_checks: int = 0

    @property
    def clean(self) -> bool:
        return not self.findings

    def render(self, port: int, tls_port: int | None) -> str:
        rate = self.sent / self.elapsed if self.elapsed else 0
        lines = [f"seed {self.seed}: {self.sent} requests in {self.elapsed:.0f} s ({rate:.0f}/s), "
                 f"{self.health_checks} health checks, {len(self.findings)} findings",
                 "by status: " + ", ".join(f"{k}: {v}" for k, v in sorted(self.statuses.items(), key=lambda kv: str(kv[0]))),
                 "by listener: " + ", ".join(f"{k}: {v}" for k, v in sorted(self.listeners.items())),
                 "by kind: " + ", ".join(f"{k}: {v}" for k, v in sorted(self.kinds.items()))]
        replay = f"uv run --locked python -I tests/fuzz/listener_fuzz.py --ports-were {port},{tls_port} --replay"
        for f in self.findings:
            lines.append(f"FINDING {f.kind} at request {f.index}: {f.detail}")
            for token in [f.token] if f.token else f.suspects[-5:]:  # the last ones before it died
                req = Req.from_token(token)
                lines += [f"  {req.kind} {req.listener} {req.case}: {transports.wire(req)[:300]!r}", f"  {replay} {token}"]
        if self.observations:
            lines.append("not failures (5xx, timeouts, resets), the first of each:")
            for (status, kind, method, path), (count, token) in sorted(self.observations.items(), key=lambda kv: -kv[1][0])[:20]:
                lines += [f"  {status} x{count} for {kind} {method} {path[:80]!r}", f"    {replay} {token}"]
        return "\n".join(lines)


def run(target, gen: Generator, count: int | None = None, seconds: float | None = None, health_every: int = 50,
        alive=None, progress=None, max_findings: int = 100) -> Report:
    """Send gen's requests 0, 1, ... to `target` until `count` or `seconds`; judge each; check health every
    `health_every`. A failed health check (or `alive()` false) ends the run as a finding."""
    report, since, start = Report(gen.seed), [], time.monotonic()
    shown = start

    def healthy() -> bool:
        report.health_checks += 1
        return bool(target.health()) and (alive is None or alive())

    index = 0
    while (count is None or report.sent < count) and (seconds is None or time.monotonic() - start < seconds):
        req = gen.request(index)
        index += 1
        got = target.send(req)
        report.sent += 1
        since.append(req)
        report.statuses[got.status] += 1
        report.listeners[req.listener] += 1
        report.kinds[req.kind] += 1
        for finding in judge(req, got):
            if len(report.findings) < max_findings:
                finding.index, finding.token = req.index, req.token()
                report.findings.append(finding)
        status = got.status
        if not isinstance(status, int) or status >= 500:
            key = (status, req.kind, req.method, req.path)
            seen = report.observations.setdefault(key, [0, req.token()])
            seen[0] += 1
        if report.sent % health_every == 0:
            if not healthy():
                report.findings.append(Finding("daemon-down", f"no health answer after request {req.index}",
                                               index=req.index, suspects=[r.token() for r in since]))
                break
            since = []
        if progress and time.monotonic() - shown > 30:
            shown = time.monotonic()
            progress(f"{report.sent} sent, {len(report.findings)} findings, {dict(report.statuses.most_common(4))}")
    else:
        if since and not healthy():
            report.findings.append(Finding("daemon-down", "no health answer at the end", index=since[-1].index,
                                           suspects=[r.token() for r in since]))
    report.elapsed = time.monotonic() - start
    return report


def fuzz_app(app, seed: int, count: int, port: int, tls_port: int) -> Report:
    """In process: `app` through ASGI, its own route table, no malformed HTTP (that needs a socket)."""
    target = transports.AsgiTarget(app, port, tls_port)
    try:
        return run(target, Generator(routes_of(app), seed, port, tls_port, raw=False, huge=256 * 1024), count=count)
    finally:
        target.close()


# ---------- a daemon of its own ----------

class Daemon:
    """daemon.py's app (tests/fuzz/fuzz_rig.py) on a throwaway state folder and HOME, both listeners on ports drawn by
    tests/ports.py, its TLS listener set up as `pointe pair host 127.0.0.1` sets it up. The Keychain tools on its PATH
    are stand-ins that find nothing, and the rig refuses to run any of them by any path."""

    def __init__(self, root: Path):
        from ports import free_port

        self.root = Path(root)
        self.state, self.home, self.bin = (self.root / n for n in ("state", "home", "bin"))
        self.port, self.tls_port = free_port(), free_port()
        assert not {self.port, self.tls_port} & LIVE_PORTS and self.port != self.tls_port
        self.token = secrets.token_hex(24)
        self.proc = None

    def env(self) -> dict:
        import os

        return {"HOME": str(self.home), "PATH": f"{self.bin}:{Path(sys.executable).parent}:/usr/bin:/bin:/usr/sbin:/sbin",
                "CLAUDE_VOICE_STATE": str(self.state), "CLAUDE_VOICE_DAEMON_PORT": str(self.port),
                "CLAUDE_VOICE_TLS_PORT": str(self.tls_port), "CLAUDE_VOICE_SKIP_KEY_CHECK": "1",
                "GOOGLE_API_KEY": "synthetic-fuzz-not-a-key", "POINTE_LINK_DIR": str(self.state / "link"),
                "POINTE_SYSTEM_APPLICATIONS": str(self.state / "Applications"), "POINTE_CERT_NAMES_HERE": "0",
                "ORT_DISABLE_TELEMETRY": "1", "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
                "NO_PROXY": "127.0.0.1,localhost,::1", **({"TMPDIR": os.environ["TMPDIR"]} if "TMPDIR" in os.environ else {})}

    def __enter__(self) -> "Daemon":
        for d in (self.state, self.home, self.bin):
            d.mkdir(mode=0o700, parents=True)
        for tool in ("security", "secret-tool", "osascript"):  # copies of nothing: scripts that find nothing
            (self.bin / tool).write_text("#!/bin/sh\nexit 44\n")
            (self.bin / tool).chmod(0o755)
        (self.state / "token").write_text(self.token)
        (self.state / "first-hello").write_text("")
        made = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from pointe import pair; "
                               "pair.setup('127.0.0.1', '127.0.0.1')", str(ROOT)],
                              env=self.env(), capture_output=True, text=True, timeout=60)
        assert made.returncode == 0, made.stderr[-2000:]
        self.proc = subprocess.Popen([sys.executable, "-I", str(HERE / "fuzz_rig.py"), str(self.port)], env=self.env(),
                                     stdin=subprocess.DEVNULL, stdout=(self.root / "daemon.out").open("w"),
                                     stderr=subprocess.STDOUT)
        target, end = self.target(), time.monotonic() + 120
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                raise RuntimeError("the daemon ended at start:\n" + self.log()[-3000:])
            if (self.state / "fuzz-routes.json").exists() and target.health() and self._tls_up():
                return self
            time.sleep(0.5)
        self.__exit__(None, None, None)
        raise RuntimeError("the daemon did not answer within 120 s:\n" + self.log()[-3000:])

    def _tls_up(self) -> bool:
        import socket

        try:
            socket.create_connection(("127.0.0.1", self.tls_port), timeout=1).close()
            return True
        except OSError:
            return False

    def __exit__(self, *_exc) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()

    def routes(self) -> list:
        return [Route(r["path"], tuple(r["methods"]), r["kind"]) for r in json.loads((self.state / "fuzz-routes.json").read_text())]

    def target(self) -> transports.SocketTarget:
        return transports.SocketTarget(self.port, self.tls_port)

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def control(self) -> int | None:
        """The one request with a secret: the token on GET /voice/status. 200 shows a 2xx can be seen at all."""
        req = Req(0, 0, "loop", "http", "control", "/voice/status", "GET", "/voice/status", b"/voice/status", b"",
                  (("Host", b"127.0.0.1:%d" % self.port), ("Authorization", f"Bearer {self.token}".encode())), b"")
        got = self.target().send(req)
        return got.responses[0].status if got.responses else None

    def send_with_token(self, method: str, path: str, body: dict) -> int | None:
        """A request with the daemon's token, for a test that something past the guard is refused by the rig."""
        data = json.dumps(body).encode()
        req = Req(0, 0, "loop", "http", "control", path, method, path, path.encode(), b"",
                  (("Host", b"127.0.0.1:%d" % self.port), ("Authorization", f"Bearer {self.token}".encode()),
                   ("Content-Type", b"application/json")), data)
        got = self.target().send(req)
        return got.responses[0].status if got.responses else None

    def refusals(self) -> list:
        """What the rig refused to start (tests/fuzz/fuzz_rig.py): a clean run has none."""
        log = self.state / "refused.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def log(self) -> str:
        texts = [p.read_text(errors="replace") for p in [self.root / "daemon.out", *sorted(self.state.glob("*.log"))] if p.exists()]
        return "\n".join(texts)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Fuzz Pointe's listeners (listener_fuzz.py's docstring).")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--minutes", type=float)
    parser.add_argument("--seconds", type=float)
    parser.add_argument("--count", type=int)
    parser.add_argument("--port", type=int, help="a daemon already running (never 7860); default: start one")
    parser.add_argument("--tls-port", type=int, help="its TLS listener (never 7443)")
    parser.add_argument("--routes", type=Path, help="with --port: its route table (the rig writes <state>/fuzz-routes.json)")
    parser.add_argument("--replay", metavar="TOKEN", help="send this one request and print every answer")
    parser.add_argument("--ports-were", default="", help="with --replay: the ports the token was made for (P,T)")
    parser.add_argument("--json", type=Path, help="write the counts and findings here too")
    args = parser.parse_args(argv)
    if {args.port, args.tls_port} & LIVE_PORTS:
        parser.error("7860 and 7443 are the owner's Pointe: never fuzzed")
    if args.port and not args.replay and not args.routes:
        parser.error("--port needs --routes (a daemon started by tests/fuzz/fuzz_rig.py writes <state>/fuzz-routes.json)")
    seconds = args.minutes * 60 if args.minutes else args.seconds if args.seconds else None if args.count else 20.0
    root = Path(tempfile.mkdtemp(prefix="pointe-fuzz-"))
    try:
        if args.port:
            return _go(args, transports.SocketTarget(args.port, args.tls_port), None, args.port, args.tls_port, seconds)
        with Daemon(root) as daemon:
            print(f"daemon on 127.0.0.1:{daemon.port}, TLS listener on 127.0.0.1:{daemon.tls_port}, state {daemon.state}",
                  file=sys.stderr)
            assert daemon.control() == 200, "the daemon's own token is refused: the run would prove nothing"
            code = _go(args, daemon.target(), daemon, daemon.port, daemon.tls_port, seconds)
            assert daemon.control() == 200, "after the run the daemon no longer serves its own token"
            tracebacks = daemon.log().count("Traceback (most recent call last)")
            refusals = daemon.refusals()
            print(f"daemon log: {tracebacks} tracebacks; rig refusals: {len(refusals)}")
            for r in refusals[:10]:
                print(f"  refused: {r['event']} {r['argv']}")
            return code or (1 if refusals else 0)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _go(args, target, daemon, port, tls_port, seconds) -> int:
    if args.replay:
        req = Req.from_token(args.replay)
        if args.ports_were:
            req = rebase(req, tuple(int(p) if p.isdigit() else None for p in args.ports_were.split(",")), (port, tls_port))
        got = target.send(req)
        print(f"sent {transports.wire(req)[:500]!r}")
        for answer in got.responses:
            print(f"answer {answer.status}: {answer.headers}\n{answer.body[:2000]!r}")
        print(f"websocket accepted: {got.ws_accepted}, frames: {got.ws_frames[:5]}, close: {got.ws_close}, error: {got.error!r}")
        print("oracles: " + ("; ".join(f"{f.kind}: {f.detail}" for f in judge(req, got)) or "none broken"))
        return 0
    routes = daemon.routes() if daemon else [Route(r["path"], tuple(r["methods"]), r["kind"])
                                             for r in json.loads(args.routes.read_text())]
    gen = Generator(routes, args.seed, port, tls_port, clock=time.time)
    report = run(target, gen, count=args.count, seconds=seconds, alive=daemon.alive if daemon else None,
                 progress=lambda line: print(line, file=sys.stderr, flush=True))
    print(report.render(port, tls_port))
    if args.json:
        args.json.write_text(json.dumps({"seed": report.seed, "sent": report.sent, "elapsed": report.elapsed,
                                         "statuses": {str(k): v for k, v in report.statuses.items()},
                                         "listeners": dict(report.listeners), "kinds": dict(report.kinds),
                                         "health_checks": report.health_checks,
                                         "findings": [asdict(f) for f in report.findings]}, indent=1))
    return 1 if report.findings else 0


if __name__ == "__main__":
    sys.exit(main())
