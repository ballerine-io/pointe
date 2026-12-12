"""A listener that stops (pointe pair, a new route, the relay off) closes every connection on it, also while one of them
is on its way out: a phone that hung up and whose network is slow to finish the TLS goodbye. uvicorn sent that one a
second close frame, which raises, and the stop ended there with every other phone and machine still connected."""

import asyncio
import json
import socket
import ssl
import time

import pytest
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from loguru import logger

from pointe import door
from pointe import relay_server
from pointe import remote
from ports import free_port

OPEN_REQUEST = (b"GET /ws HTTP/1.1\r\nHost: x\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\n"
                b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n")
HANG_UP = b"\x88\x82\x00\x00\x00\x00" + (1000).to_bytes(2, "big")  # a close frame, masked as a client's must be
OTHERS = 6


def _no_check() -> ssl.SSLContext:
    context = ssl.create_default_context()
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    return context


def _slow_phone(port: int) -> ssl.SSLSocket:
    """A blocking socket nobody reads: it never answers the TLS goodbye."""
    phone = _no_check().wrap_socket(socket.create_connection(("127.0.0.1", port), timeout=10))
    phone.sendall(OPEN_REQUEST)
    assert b" 101 " in phone.recv(4096)
    return phone


async def _other(port: int):
    reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=_no_check())
    writer.write(OPEN_REQUEST)
    assert b" 101 " in await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
    return reader, writer


def _app() -> FastAPI:
    app = FastAPI()

    @app.websocket("/ws")
    async def ws(socket: WebSocket):
        await socket.accept()
        try:
            while True:
                await socket.receive_text()
        except WebSocketDisconnect:
            pass

    return app


def _phone_listener(tmp_path, monkeypatch, port):
    monkeypatch.setattr(remote, "TLS_PORT", port)
    listener = remote.Remote(tmp_path)
    relay_server.make_certificate(listener.cert, listener.key, "pointe")
    listener._app = _app()
    return listener, lambda: listener._open("127.0.0.1"), lambda: bool(listener.listening)


def _door_listener(tmp_path, monkeypatch, port):
    monkeypatch.setattr(door, "DOOR_PORT", port)
    door.ensure_certificate(tmp_path)
    (tmp_path / "link.json").write_text(json.dumps({"relay": {"host": "relay.example.net", "port": 443, "fp": "ab" * 32}}))
    relay_server._write_private(tmp_path / "door" / "relay_admit", b"cd" * 16)
    listener = door.Door(tmp_path)
    return listener, lambda: listener.start(_app()), lambda: listener._server is not None and listener._server.started


@pytest.mark.parametrize("make", [_phone_listener, _door_listener], ids=["the phone's", "the relay's"])
def test_a_listener_stops_whole_while_a_phone_is_still_hanging_up(tmp_path, monkeypatch, make):
    port = free_port()
    warned: list[str] = []
    sink = logger.add(lambda m: warned.append(m.record["message"]), level="WARNING")

    async def go():
        listener, start, up = make(tmp_path, monkeypatch, port)
        start()
        for _ in range(250):
            if up():
                break
            await asyncio.sleep(0.02)
        others = [await _other(port) for _ in range(OTHERS)]
        phone = await asyncio.to_thread(_slow_phone, port)
        try:
            await asyncio.to_thread(phone.sendall, HANG_UP)
            await asyncio.sleep(0.3)  # read, and answered; the TLS goodbye is still out
            began = time.monotonic()
            await listener.stop()
            took = time.monotonic() - began
            ends = await asyncio.gather(*(asyncio.wait_for(reader.read(), 3) for reader, _ in others), return_exceptions=True)
        finally:
            phone.close()
            for _, writer in others:
                writer.close()
        still_open = [e for e in ends if isinstance(e, Exception)]
        assert not still_open, f"{len(still_open)} of {OTHERS} others are still connected"
        assert not warned, warned
        assert took < 8, f"the stop took {took:.1f} s: 5 is all it waits for a slow phone"

    try:
        asyncio.run(go())
    finally:
        logger.remove(sink)
