"""What the daemon's listener does with a request a client got wrong: an answer, never an exception.

The listener fuzzer (r1-prep, tests/fuzz) found a query string that is not UTF-8 raised in LocalAuth: a 500 in process
(uvicorn's h11 parser answers 400 before the app on a socket). The app answers 400 itself now.

    uv run pytest -q tests/test_listener_client_errors.py
"""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]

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
