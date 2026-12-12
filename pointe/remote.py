"""Reaching Pointe from a phone through a private network (Twingate), without opening it to the LAN.

A second, HTTPS-only listener on 127.0.0.1 serves the same app; a network connector on this machine
forwards to it. A Host header is easy to forge, so a remote browser also needs a pairing cookie,
set once from a link that carries this machine's pairing secret. Localhost access is unchanged.
"""

import asyncio
import errno
import os
import hashlib
import hmac
import json
import socket
import ssl
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from loguru import logger

from pointe import nodelink
from pointe.guards import is_local_request
from pointe.phone_check import _here

TLS_PORT = int(os.environ.get("CLAUDE_VOICE_TLS_PORT", "7443"))  # a second daemon (tests) needs its own
DOOR_PORT = int(os.environ.get("CLAUDE_VOICE_DOOR_PORT", "7442"))  # door.py: loopback only, behind a relay
COOKIE = "pointe_pair"
LOOPBACK = "127.0.0.1"
UNREADABLE = (OSError, ValueError, TypeError, AttributeError)  # a remote.json cut short or edited by hand


def _bind(address: str) -> socket.socket:
    """The listening socket for one address, bound here so the error says which address failed and why: uvicorn
    binding it itself only logs the error and calls sys.exit, which ends every listener with it."""
    return _bind_on(address, TLS_PORT)


def _bind_on(address: str, port: int) -> socket.socket:
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if family == socket.AF_INET6:
            sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        sock.bind((address, port))
        sock.listen(2048)
        sock.setblocking(False)
    except OSError:
        sock.close()
        raise
    return sock


def _why(address: str, error: BaseException) -> str:
    where = f"{address} port {TLS_PORT}"
    if isinstance(error, ssl.SSLError) or (isinstance(error, OSError) and error.filename):
        return f"could not listen on {where}: the certificate cannot be read (pointe pair rotate makes a new one)"
    code = getattr(error, "errno", None)
    if code == errno.EADDRINUSE:
        return f"could not listen on {where}: another program is using it"
    if code == errno.EADDRNOTAVAIL:
        return (f"could not listen on {where}: it is not an address of this {_here()} now (a network or Docker's "
                "bridge that is down); tried again every few seconds")
    if code == errno.EACCES:
        return f"could not listen on {where}: not allowed"
    return f"could not listen on {where}: {getattr(error, 'strerror', None) or error}"


class Remote:
    def __init__(self, state_dir: Path):
        self.state_dir = state_dir
        self._app, self._task = None, None
        self._servers: dict = {}  # address -> its uvicorn server, while it serves
        self._tasks: dict[str, asyncio.Task] = {}
        self.problems: dict[str, str] = {}  # address -> why it does not listen; retried at each liveness round
        self._restarting: asyncio.Lock | None = None
        self.host, self.hosts, self.listen, self._seen = None, set(), [LOOPBACK], []
        self._token_seen, self.token = None, None
        self.cert, self.key = state_dir / "tls" / "cert.pem", state_dir / "tls" / "key.pem"
        try:
            self.load()
        except UNREADABLE as e:  # the daemon still starts, without the phone listener, and says why
            logger.error(f"{state_dir / 'remote.json'} cannot be read ({type(e).__name__}): no phone listener until "
                         "pointe pair writes it again")
            self._fresh_token()

    def load(self) -> None:
        """Read remote.json, remote_token and the certificate: at start, and when Settings → Phone picks a route. A file
        that cannot be read raises, and changes nothing but marking it seen: the listener keeps the route it had."""
        state_dir = self.state_dir
        seen = self._on_disk()  # before reading: a change while it reads shows as a change next time
        config = state_dir / "remote.json"
        try:
            settings = json.loads(config.read_text()) if config.exists() else {}
            if not isinstance(settings, dict):
                raise ValueError("not an object")
            host = str(settings["host"]).lower() if settings.get("host") else None
            # Every route's name answers (pair.route_list): a tunnel's arrives as this machine's loopback.
            routes = settings.get("routes") if isinstance(settings.get("routes"), list) else []
            hosts = {host} - {None} | {str(r.get("host", "")).lower() for r in routes
                                       if isinstance(r, dict) and r.get("kind") != "ssh" and r.get("host")}
            if any(isinstance(r, dict) and r.get("kind") == "ssh" for r in routes) or settings.get("kind") == "ssh":
                hosts |= {LOOPBACK, "localhost"}
            # 127.0.0.1 for a connector on this machine (Twingate, cloudflared); a Tailscale or Wi-Fi address from `pointe pair`
            listen = settings.get("listen") or [LOOPBACK]
            if not isinstance(listen, list) or not all(isinstance(a, str) for a in listen):
                raise ValueError("listen is not a list of addresses")
        except UNREADABLE:
            self._seen = seen  # tried once per change: a damaged file is not read again every round
            raise
        self._seen, self.host, self.hosts, self.listen = seen, host, hosts, listen
        self._token_seen, self.token = None, None
        self._fresh_token()
        self.cert, self.key = state_dir / "tls" / "cert.pem", state_dir / "tls" / "key.pem"

    def _on_disk(self) -> list:
        found = []
        for path in (self.state_dir / "remote.json", self.state_dir / "remote_token",
                     self.state_dir / "tls" / "cert.pem", self.state_dir / "tls" / "key.pem"):
            try:
                st = path.stat()
                found.append((st.st_ino, st.st_mtime_ns, st.st_size))
            except OSError:
                found.append(None)
        return found

    def _fresh_token(self) -> None:
        """remote_token as on disk now, re-read when it changed: `pointe pair rotate` or `off` signs a browser out at its
        next request, as phones.json does for a phone, not at the next liveness round. Only the token: load() would also
        mark the route and certificate seen, and the listener would never restart on them."""
        path = self.state_dir / "remote_token"
        try:
            st = path.stat()
            seen = (st.st_ino, st.st_mtime_ns, st.st_size)
        except OSError:
            seen = None
        if seen != self._token_seen:
            self._token_seen = seen
            try:
                self.token = path.read_text().strip() or None
            except OSError:
                self.token = None

    def changed(self) -> bool:
        """The route, the pairing secret or the certificate changed since load(): `pointe pair` ran in a terminal."""
        return self._on_disk() != self._seen

    @property
    def enabled(self) -> bool:
        return bool(self.host and self.token and self.cert.exists() and self.key.exists())

    def _remote_request(self, request: Request) -> bool:
        """Over HTTPS, addressed to the configured name, and from a page of that name if from a page."""
        if not self.enabled:
            return False
        return self._own_host(request.headers) and self._own_origin(request.headers.get("origin"))

    def _own_host(self, headers) -> bool:
        name = (urlparse(f"//{headers.get('host', '')}").hostname or "").lower()
        return bool(name) and (name == self.host or name in getattr(self, "hosts", set()))

    def _own_origin(self, origin: str | None) -> bool:
        """No Origin (the app, a script), or exactly this listener's under one of its route names: scheme, name and
        port. Cookies and SameSite ignore ports, so a page on another port of this name (a dev server, `tailscale
        serve`) is same-site and gets the pairing cookie; WebSockets have no same-origin rule, so this compare is all
        that keeps such a page out."""
        if origin is None:
            return True
        names = {self.host} - {None} | getattr(self, "hosts", set())
        own = {f"https://{name}:{TLS_PORT}" for name in names} | ({f"https://{name}" for name in names} if TLS_PORT == 443 else set())
        return origin.lower() in own

    @property
    def app_key(self) -> str:
        """For the Home Screen app's saved address: derived, so the pairing secret itself never sits in a URL. It still
        sets the pairing cookie, so an address with it is as strong as the secret (SECURITY.md)."""
        return hmac.new(self.token.encode(), b"pointe home screen app", hashlib.sha256).hexdigest()[:32]

    def _set_cookie(self, response) -> None:
        response.set_cookie(COOKIE, self.token, max_age=365 * 86400, secure=True, httponly=True, samesite="strict")

    def _paired(self, request: Request) -> bool:
        return hmac.compare_digest(request.cookies.get(COOKIE, "").encode(), self.token.encode())

    @staticmethod
    def on_tls_listener(scope) -> bool:
        """By the port that accepted the connection. A Host or X-Forwarded-Proto header is the caller's to forge. The
        door (door.py) is a TLS listener too: what it lets through is checked as this one's is."""
        return (scope.get("server") or (None, 0))[1] in (TLS_PORT, DOOR_PORT)

    def websocket_allowed(self, connection) -> bool:
        self._fresh_token()
        origin = connection.headers.get("origin")
        return (self.enabled and hmac.compare_digest(connection.cookies.get(COOKIE, "").encode(), self.token.encode())
                and self._own_host(connection.headers) and self._own_origin(origin))

    async def guard(self, request: Request, call_next):
        state = request.scope.get("state", {})
        if state.get("pointe_phone") or state.get("pointe_node"):  # LocalAuth passed the phone key, or a node route
            return await call_next(request)
        if not self.on_tls_listener(request.scope):
            return await call_next(request) if is_local_request(request) else PlainTextResponse("forbidden", status_code=403)
        if (request.scope.get("server") or (None, 0))[1] == DOOR_PORT:  # no cookie and no page through the door
            return PlainTextResponse("forbidden", status_code=403)
        self._fresh_token()  # before the pairing link, the app key and the cookie are checked against it
        if not self._remote_request(request):
            return PlainTextResponse("forbidden", status_code=403)
        offered = request.query_params.get("pair")
        if offered is not None and request.url.path == "/voice":
            if not hmac.compare_digest(offered.encode(), self.token.encode()):
                return PlainTextResponse("forbidden", status_code=403)
            # Land on an address that carries the app key: "Add to Home Screen" saves the current address, and a
            # Home Screen app may not share Safari's cookies.
            response = RedirectResponse(f"/voice?k={self.app_key}", status_code=303)
            self._set_cookie(response)
            return response
        app_key = request.query_params.get("k")
        if app_key is not None and request.url.path == "/voice":
            if not hmac.compare_digest(app_key.encode(), self.app_key.encode()):
                return PlainTextResponse("forbidden", status_code=403)
            response = await call_next(request)
            self._set_cookie(response)
            return response
        if not self._paired(request):
            return PlainTextResponse(f"This browser is no longer paired with the {_here()}. On the {_here()}, run: "
                                     "pointe pair link. Then open the link it prints once on this phone.", status_code=403)
        return await call_next(request)

    @property
    def listening(self) -> list[str]:
        """The addresses a phone can reach the listener at now."""
        return [address for address, server in self._servers.items() if server.started]

    async def serve(self, app, fatal: bool = True) -> None:
        """The HTTPS listener: loopback for a connector on this machine, or the private address `pointe pair` chose. One
        server per address: one that cannot listen (Docker's bridge down at boot) leaves the others serving, and is tried
        again at each liveness round (retry). `fatal`: loopback that cannot listen ends the daemon, as it always did."""
        if not self.enabled:
            return
        self._app = app
        for address in self.listen:
            self._open(address)
        if fatal and LOOPBACK in self.problems:
            raise SystemExit(self.problems[LOOPBACK])

    def _open(self, address: str) -> None:
        import contextlib

        import uvicorn

        from pointe.listener import ClosedOnce

        class Quiet(uvicorn.Server):
            def capture_signals(self):  # the main server owns Ctrl-C and SIGTERM
                return contextlib.nullcontext()

        # lifespan off: the main server already ran the app's startup, and running it again would recurse here
        config = uvicorn.Config(self._app, host=address, port=TLS_PORT, log_level="warning", lifespan="off",
                                ws=ClosedOnce, proxy_headers=False, access_log=False, ssl_certfile=str(self.cert), ssl_keyfile=str(self.key),
                                # buffered whole before any handler; /voice/node reads one before any proof
                                ws_max_size=nodelink.MAX_FRAME_BYTES)
        try:
            config.load()
            sock = _bind(address)
        except (OSError, ssl.SSLError) as e:
            why = _why(address, e)
            if self.problems.get(address) != why:
                logger.warning(f"phone listener: {why}")
            self.problems[address] = why
            return
        if self.problems.pop(address, None):
            logger.info(f"phone listener: listening on {address} port {TLS_PORT} now")
        server = Quiet(config)
        self._servers[address] = server
        self._tasks[address] = asyncio.create_task(self._run(address, server, sock))

    async def _run(self, address: str, server, sock: socket.socket) -> None:
        try:
            await server.serve(sockets=[sock])
        except (Exception, SystemExit) as e:  # noqa: BLE001  one address ending never ends the others
            self.problems[address] = _why(address, e)
            logger.warning(f"phone listener: {self.problems[address]}")
        finally:
            sock.close()
            if self._servers.get(address) is server:
                del self._servers[address]
                self._tasks.pop(address, None)

    def start(self, app, fatal: bool = True) -> None:
        """`fatal`: loopback that cannot listen ends the daemon (at start); otherwise the listener says why."""
        self._app = app
        self._task = asyncio.create_task(self.serve(app) if fatal else self.serve(app, False)) if self.enabled else None

    async def stop(self) -> None:
        """Close the sockets, not just the tasks: a cancelled uvicorn server keeps its port bound."""
        for server in self._servers.values():
            server.should_exit = True
        tasks = [t for t in (*self._tasks.values(), self._task) if t is not None]
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=5)
            for task in pending:
                task.cancel()
        self._task, self._servers, self._tasks, self.problems = None, {}, {}, {}

    def cancel(self) -> None:
        """At the daemon's exit."""
        for task in (*self._tasks.values(), self._task):
            if task is not None:
                task.cancel()

    async def restart(self, only_if_changed: bool = False) -> str | None:
        """Serve what remote.json says now, without a daemon restart. None once every address listens, else why not.
        One at a time: the page choosing a route and the daemon following `pointe pair` must not both bind the port."""
        self._restarting = self._restarting or asyncio.Lock()
        async with self._restarting:
            if only_if_changed and not self.changed():
                return None
            return await self._restart()

    async def retry(self) -> None:
        """Each liveness round: an address that could not listen is tried again, and the others are left serving."""
        self._restarting = self._restarting or asyncio.Lock()
        async with self._restarting:
            if self._app is not None and self.enabled:
                for address in [a for a in self.listen if a not in self._servers]:
                    self._open(address)

    async def _restart(self) -> str | None:
        try:
            self.load()  # before the stop: a damaged remote.json leaves the listener serving the route it had
        except UNREADABLE as e:
            return f"{self.state_dir / 'remote.json'} cannot be read ({type(e).__name__}): the listener keeps the route it had"
        await self.stop()
        if self._app is None or not self.enabled:
            return None if self._app is None else "the listener is not set up"
        await self.serve(self._app, fatal=False)
        for _ in range(50):
            if all(server.started for server in self._servers.values()):
                break
            await asyncio.sleep(0.1)
        return "; ".join(self.problems.values()) or None


def install(remote: Remote, app) -> None:
    """Guard every request, and run the HTTPS listener for the life of the main server."""
    from contextlib import asynccontextmanager

    app.middleware("http")(remote.guard)

    previous = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(_app):
        remote.start(app)
        try:
            async with previous(_app):
                yield
        finally:
            remote.cancel()

    app.router.lifespan_context = lifespan  # the runner later combines its own lifespan with this one
