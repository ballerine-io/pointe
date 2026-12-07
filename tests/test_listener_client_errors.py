"""What the daemon's listener does with a request a client got wrong: an answer, and one line in the log.

The listener fuzzer (r1-prep, tests/fuzz) found two: a query string that is not UTF-8 raised in LocalAuth (a 500 in
process; uvicorn's h11 parser answers 400 before the app on a socket), and a malformed body after a good request
head made uvicorn log "Exception in ASGI application" with a ~30-line traceback (162 in ten minutes, unauthenticated):
h11 answered the bad body 400 and closed, then the app's own answer (LocalAuth's 403) raised LocalProtocolError. A client's
fault now logs one line (status, path, reason); a fault of the daemon's own code still logs its traceback.

    uv run pytest -q tests/test_listener_client_errors.py
"""

import asyncio
import logging
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
import uvicorn  # noqa: E402
from loguru import logger  # noqa: E402

LOCAL = [(b"host", b"localhost:7860")]


@pytest.fixture
def app():
    import daemon

    return daemon.app


async def _call(app, scope: dict) -> tuple[int | None, list]:
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False} if scope["type"] == "http" \
            else {"type": "websocket.connect"}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    status = next((m["status"] for m in sent if m["type"] == "http.response.start"), None)
    return status, sent


def _scope(kind: str, path: str, query: bytes) -> dict:
    scope = {"type": kind, "path": path, "raw_path": path.encode(), "query_string": query, "headers": LOCAL,
             "client": ("127.0.0.1", 50000), "server": ("127.0.0.1", 7860), "scheme": "http" if kind == "http" else "ws",
             "root_path": "", "http_version": "1.1", "asgi": {"version": "3.0"}}
    if kind == "http":
        scope["method"] = "GET"
    return scope


@pytest.mark.parametrize("path", ["/voice", "/voice/status", "/voice/health/"])
def test_a_query_that_is_not_utf8_is_answered_400(app, path):
    status, _ = asyncio.run(_call(app, _scope("http", path, b"key=\xff")))
    assert status == 400


def test_a_websocket_with_a_query_that_is_not_utf8_is_closed(app):
    _, sent = asyncio.run(_call(app, _scope("websocket", "/voice/call", b"key=\xff")))
    assert [m["type"] for m in sent] == ["websocket.close"]


class Served:
    """An app on a real uvicorn listener in this process, h11 as the daemon runs it, its logs kept."""

    def __init__(self, app):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.server = uvicorn.Server(uvicorn.Config(app, http="h11", log_config=None, access_log=False,
                                                    proxy_headers=False, lifespan="off"))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [self.sock]}, daemon=True)

    def __enter__(self):
        self.thread.start()
        deadline = time.time() + 10
        while not self.server.started and time.time() < deadline:
            time.sleep(0.02)
        assert self.server.started
        return self

    def __exit__(self, *_):
        self.server.should_exit = True
        self.thread.join(10)
        self.sock.close()

    def send(self, raw: bytes) -> bytes:
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as conn:
            conn.sendall(raw)
            got = b""
            try:
                while chunk := conn.recv(65536):
                    got += chunk
            except TimeoutError:
                pass
        time.sleep(0.3)  # the app's own answer, and its log line, come after h11's
        return got


@pytest.fixture
def logs(caplog):
    caplog.set_level(logging.INFO)
    lines: list[str] = []
    sink = logger.add(lambda m: lines.append(str(m)), level="INFO", format="{level} {message}")
    yield caplog, lines
    logger.remove(sink)


# A head h11 takes, then a body it cannot read: it answers 400 and closes before the app's own answer goes
BAD_BODY = b"POST /voice/status HTTP/1.1\r\nHost: localhost:7860\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\n"


def test_a_request_with_a_malformed_body_logs_one_line_and_no_traceback(app, logs):
    caplog, lines = logs
    with Served(app) as served:
        for _ in range(3):
            assert served.send(BAD_BODY).startswith(b"HTTP/1.1 400")
    texts = [r.getMessage() for r in caplog.records]
    assert not [r for r in caplog.records if r.exc_info], "a client's malformed request logged a traceback"
    assert not [t for t in texts if "Exception in ASGI application" in t or "without completing" in t], texts
    ours = [line for line in lines if "/voice/status" in line]
    assert len(ours) == 3 and all("403" in line and "client" in line for line in ours), lines


def test_a_fault_in_the_daemons_own_code_still_logs_its_traceback(logs):
    import guards

    async def broken(scope, receive, send):
        if scope["type"] == "http":
            raise RuntimeError("a bug of ours")

    caplog, _ = logs
    with Served(guards.ClientErrors(broken)) as served:
        assert served.send(b"GET /x HTTP/1.1\r\nHost: localhost\r\n\r\n").startswith(b"HTTP/1.1 500")
    bugs = [r for r in caplog.records if "Exception in ASGI application" in r.getMessage()]
    assert len(bugs) == 1 and bugs[0].exc_info and "a bug of ours" in str(bugs[0].exc_info[1])


def test_a_query_that_is_not_utf8_logs_one_line(app, logs):
    _, lines = logs
    asyncio.run(_call(app, _scope("http", "/voice/status", b"key=\xff")))
    ours = [line for line in lines if "/voice/status" in line]
    assert len(ours) == 1 and "400" in ours[0] and "UTF-8" in ours[0], lines


def test_a_nodes_listener_logs_one_line_for_a_malformed_body(tmp_path, logs):
    """A node (node.py) runs a listener of its own on this machine: the same client fault is one line there too."""
    import node

    caplog, lines = logs
    raw = BAD_BODY.replace(b"/voice/status", b"/voice/register")
    with Served(node.Node(tmp_path / "state", port=0).app()) as served:
        assert served.send(raw).startswith(b"HTTP/1.1 400")
    texts = [r.getMessage() for r in caplog.records]
    assert not [r for r in caplog.records if r.exc_info], "a client's malformed request logged a traceback"
    assert not [t for t in texts if "Exception in ASGI application" in t or "without completing" in t], texts
    ours = [line for line in lines if "/voice/register" in line]
    assert len(ours) == 1 and "403" in ours[0] and "client" in ours[0], lines
