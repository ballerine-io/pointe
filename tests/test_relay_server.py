"""The Pointe relay (pointe/relay_server.py) and the hub's link to it (pointe/relay_client.py), in one process on
loopback: who may register and attach, how a client is routed, that the bytes pass unchanged and the TLS inside is the
hub's own, the limits, the health answer, and a hub that comes back after the relay restarts.

The "door" here is a stand-in for the hub's door listener: a TLS echo server with a certificate of its own.
"""

import asyncio
import hashlib
import json
import os
import secrets
import socket
import ssl
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[1] / "tests")]
from pointe import relay_client  # noqa: E402
from pointe import relay_server as rs  # noqa: E402
from door_rig import self_signed  # noqa: E402

FAST = dict(hello_secs=2.0, attach_secs=2.0, ping_secs=0.2, dead_secs=1.0)


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 30))


async def until(what, probe, timeout: float = 5.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        got = probe()
        if got:
            return got
        await asyncio.sleep(0.02)
    raise AssertionError(f"timed out: {what}")


class Door:
    """The hub's door listener, stood in: TLS with its own certificate; it echoes, and keeps what it read."""

    def __init__(self, folder: Path, tls: bool = True):
        self.tls = tls
        self.cert, self.key = self_signed(folder, "pointe")
        self.fp = hashlib.sha256(ssl.PEM_cert_to_DER_cert(self.cert.read_text())).hexdigest()
        self.got = bytearray()
        self.port = 0

    async def start(self):
        context = None
        if self.tls:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(self.cert, self.key)
        self.server_ssl = context
        self.server = await asyncio.start_server(self._echo, "127.0.0.1", 0, ssl=context)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def _echo(self, reader, writer):
        try:
            while data := await reader.read(65536):
                self.got += data
                writer.write(data)
                await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            writer.close()


def hub_state(folder: Path, relay: rs.Relay, fp: str | None = None, admit: str | None = None) -> Path:
    """A hub's state folder that points at `relay`, as `pointe link on --relay` leaves it."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "door").mkdir(mode=0o700, exist_ok=True)
    (folder / "link.json").write_text(json.dumps({"relay": {"host": "127.0.0.1", "port": relay.port,
                                                            "fp": fp or relay.identity.fingerprint}}))
    (folder / "door" / "relay_admit").write_text(admit or relay.identity.admit)
    return folder


async def world(tmp: Path, limits: rs.Limits | None = None, door_tls: bool = True):
    relay = await rs.Relay(rs.Identity(tmp / "relay"), limits or rs.Limits(**FAST), host="127.0.0.1", port=0).start()
    door = await Door(tmp, door_tls).start()
    link = relay_client.RelayLink(hub_state(tmp / "hub", relay), door.port)
    link.backoff = lambda attempt: 0.05
    link.start()
    return relay, door, link


async def teardown(relay, door, *links):
    for link in links:
        await link.stop()
    door.server.close()
    await relay.stop()


def client_context() -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE  # pinned by fingerprint, as the apps do
    return context


async def tls_client(port: int, name: str | None = None):
    return await asyncio.open_connection("127.0.0.1", port, ssl=client_context(), server_hostname=name or "")


def peer_fp(writer) -> str:
    return hashlib.sha256(writer.get_extra_info("ssl_object").getpeercert(binary_form=True)).hexdigest()


async def closed(reader, timeout: float = 3.0) -> bool:
    """The other side ended the connection (EOF or reset) within `timeout`."""
    try:
        return await asyncio.wait_for(reader.read(1), timeout) == b""
    except (ConnectionError, OSError, ssl.SSLError):
        return True


def client_hello(name: str | None = None) -> bytes:
    """A real ClientHello, made by Python's own TLS without a socket."""
    incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
    tls = client_context().wrap_bio(incoming, outgoing, server_hostname=name)
    with pytest.raises(ssl.SSLWantReadError):
        tls.do_handshake()
    return outgoing.read()


# ---------- the path ----------

def test_a_client_reaches_the_hub_through_the_relay_and_sees_the_hubs_own_certificate(tmp_path):
    async def go():
        relay, door, link = await world(tmp_path)
        try:
            await until("the hub registers", lambda: link.state == "online")
            assert link.channel == rs.channel_id(relay_client.public_bytes(relay_client.channel_key(tmp_path / "hub")))
            reader, writer = await tls_client(relay.port)
            assert peer_fp(writer) == door.fp != relay.identity.fingerprint, "the TLS inside is the hub's door's"
            writer.write(b"hello through the relay")
            assert await reader.readexactly(23) == b"hello through the relay"
            assert relay.streams == 1 and link.streams == 1
            writer.close()
            await until("the stream ends on both sides", lambda: relay.streams == 0 and link.streams == 0)
        finally:
            await teardown(relay, door, link)

    run(go())


def test_the_relay_copies_every_byte_unchanged_both_ways(tmp_path):
    """The door here is plain TCP, so what it reads is exactly what the relay wrote: the client's first message, then
    every byte after it. The relay adds, drops and changes nothing in either direction."""
    async def go():
        relay, door, link = await world(tmp_path, door_tls=False)
        try:
            await until("the hub registers", lambda: link.state == "online")
            hello, rest = client_hello(), os.urandom(300_000)
            reader, writer = await asyncio.open_connection("127.0.0.1", relay.port)
            writer.write(hello + rest)
            await writer.drain()
            back = await reader.readexactly(len(hello) + len(rest))
            assert back == hello + rest and bytes(door.got) == hello + rest
            writer.close()
        finally:
            await teardown(relay, door, link)

    run(go())


def test_a_second_hub_is_refused_and_says_why_and_the_first_keeps_its_devices(tmp_path):
    """Devices dial a relay by its address, never by a hub's channel: with two hubs on it, neither hub's devices would
    know where to go. The first hub keeps the relay; the second is refused, and its link says why."""
    async def go():
        relay, door, link = await world(tmp_path)
        other_door = await Door(tmp_path / "other").start() if (tmp_path / "other").mkdir() is None else None
        other = relay_client.RelayLink(hub_state(tmp_path / "hub2", relay), other_door.port)
        other.backoff = lambda attempt: 0.05
        try:
            await until("the first hub registers", lambda: link.state == "online")
            other.start()
            await until("the second hub is refused", lambda: other.state == "offline" and other.error)
            assert "another hub already uses this relay" in other.error, other.error
            assert list(relay.channels) == [link.channel]
            _, writer = await tls_client(relay.port)  # by the relay's address, as every device dials it
            assert peer_fp(writer) == door.fp, "the first hub's devices still reach it"
            writer.close()
        finally:
            await other.stop()
            other_door.server.close()
            await teardown(relay, door, link)

    run(go())


def test_the_name_in_the_first_message_picks_the_hub_and_an_unknown_one_is_closed_when_several_hubs_share_it(tmp_path):
    async def go():
        relay, door, link = await world(tmp_path, rs.Limits(**FAST, channels=2))
        other_door = await Door(tmp_path / "other").start() if (tmp_path / "other").mkdir() is None else None
        other = relay_client.RelayLink(hub_state(tmp_path / "hub2", relay), other_door.port)
        other.backoff = lambda attempt: 0.05
        other.start()
        try:
            await until("both hubs register", lambda: link.state == other.state == "online")
            assert link.channel != other.channel and len(relay.channels) == 2
            for channel, fp in ((link.channel, door.fp), (other.channel, other_door.fp)):
                _, writer = await tls_client(relay.port, f"{channel}.relay.example")
                assert peer_fp(writer) == fp
                writer.close()
            reader, writer = await asyncio.open_connection("127.0.0.1", relay.port)
            writer.write(client_hello("nobody.relay.example"))
            assert await closed(reader), "a name no hub holds goes nowhere"
        finally:
            await other.stop()
            other_door.server.close()
            await teardown(relay, door, link)

    run(go())


def test_with_one_hub_any_name_or_none_reaches_it(tmp_path):
    async def go():
        relay, door, link = await world(tmp_path)
        try:
            await until("the hub registers", lambda: link.state == "online")
            for name in (None, "203.0.113.7.example", "anything"):
                _, writer = await tls_client(relay.port, name)
                assert peer_fp(writer) == door.fp
                writer.close()
        finally:
            await teardown(relay, door, link)

    run(go())


# ---------- who may register and attach ----------

def test_a_hub_with_the_wrong_admission_secret_is_refused(tmp_path):
    async def go():
        relay = await rs.Relay(rs.Identity(tmp_path / "relay"), rs.Limits(**FAST), host="127.0.0.1", port=0).start()
        link = relay_client.RelayLink(hub_state(tmp_path / "hub", relay, admit=secrets.token_hex(32)), 1)
        link.backoff = lambda attempt: 0.05
        link.start()
        try:
            await until("the hub is refused", lambda: link.error == relay_client.REFUSALS["admission"])
            assert link.state == "offline" and relay.channels == {}
        finally:
            await link.stop()
            await relay.stop()

    run(go())


async def raw_hub(relay: rs.Relay):
    """A hand-built hub connection: the relay's challenge read, nothing sent yet."""
    reader, writer = await relay_client.dial("127.0.0.1", relay.port, relay.identity.fingerprint)
    challenge = await rs._frame(reader, 5)
    assert challenge["t"] == "challenge"
    return reader, writer, challenge["nonce"]


def test_a_register_whose_signature_is_not_its_keys_is_refused_and_a_live_channel_cannot_be_taken(tmp_path):
    async def go():
        relay, door, link = await world(tmp_path)
        try:
            await until("the hub registers", lambda: link.state == "online")
            theirs = relay_client.public_bytes(relay_client.channel_key(tmp_path / "hub"))
            mine = relay_client.channel_key(tmp_path / "stranger")
            reader, writer, nonce = await raw_hub(relay)
            # The live hub's public key, signed by another key: refused, and the channel stays the hub's.
            await rs._send(writer, "register", pub=theirs.hex(), sig=mine.sign(rs.REGISTER + bytes.fromhex(nonce)).hex(),
                           admit=rs.admit_mac(relay.identity.admit, nonce))
            assert (await rs._frame(reader, 5)) == {"t": "refused", "why": "signature"}
            assert relay.channels[link.channel].public == theirs and link.state == "online"
            writer.close()
            # A signature over another nonce (a replayed register) is refused too.
            reader, writer, nonce = await raw_hub(relay)
            await rs._send(writer, "register", pub=relay_client.public_bytes(mine).hex(),
                           sig=mine.sign(rs.REGISTER + os.urandom(32)).hex(), admit=rs.admit_mac(relay.identity.admit, nonce))
            assert (await rs._frame(reader, 5))["why"] == "signature"
            writer.close()
        finally:
            await teardown(relay, door, link)

    run(go())


def test_only_the_channels_own_key_can_attach_to_its_client(tmp_path):
    async def go():
        relay, door, link = await world(tmp_path)
        try:
            await until("the hub registers", lambda: link.state == "online")
            stranger = relay_client.channel_key(tmp_path / "stranger")
            # A stranger takes the hub's `open` from the relay's table and races to attach with its own key.
            link_task = link._task
            link_task.cancel()  # the real hub stops answering opens, so the stranger is the only one to try
            await asyncio.gather(link_task, return_exceptions=True)
            reader, writer, nonce = await raw_hub(relay)
            await rs._send(writer, "register", pub=relay_client.public_bytes(relay_client.channel_key(tmp_path / "hub")).hex(),
                           sig=relay_client.channel_key(tmp_path / "hub").sign(rs.REGISTER + bytes.fromhex(nonce)).hex(),
                           admit=rs.admit_mac(relay.identity.admit, nonce))
            assert (await rs._frame(reader, 5))["t"] == "registered"
            c_reader, c_writer = await asyncio.open_connection("127.0.0.1", relay.port)
            c_writer.write(client_hello())
            opened = await rs._frame(reader, 5)
            assert opened["t"] == "open"
            a_reader, a_writer, a_nonce = await raw_hub(relay)
            await rs._send(a_writer, "attach", pub=relay_client.public_bytes(stranger).hex(), sid=opened["sid"],
                           sig=stranger.sign(rs.ATTACH + bytes.fromhex(a_nonce) + opened["sid"].encode()).hex())
            assert (await rs._frame(a_reader, 5)) == {"t": "refused", "why": "attach"}
            assert await closed(c_reader), "no one attached: the client is closed when the wait ends"
            writer.close()
        finally:
            await teardown(relay, door, link)

    run(go())


def test_the_hub_refuses_a_relay_whose_certificate_is_not_the_one_in_its_line_and_sends_it_nothing(tmp_path):
    async def go():
        relay = await rs.Relay(rs.Identity(tmp_path / "relay"), rs.Limits(**FAST), host="127.0.0.1", port=0).start()
        link = relay_client.RelayLink(hub_state(tmp_path / "hub", relay, fp="0" * 64), 1)
        link.backoff = lambda attempt: 0.05
        link.start()
        try:
            await until("the hub refuses the relay", lambda: "another certificate" in link.error)
            assert link.state == "offline" and relay.channels == {}
        finally:
            await link.stop()
            await relay.stop()

    run(go())


# ---------- limits and timeouts ----------

def test_a_slow_first_message_is_closed(tmp_path):
    async def go():
        relay = await rs.Relay(rs.Identity(tmp_path / "relay"), rs.Limits(**{**FAST, "hello_secs": 0.3}),
                               host="127.0.0.1", port=0).start()
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", relay.port)
            writer.write(client_hello()[:20])  # most of a record header, then nothing
            assert await closed(reader, 2.0)
            assert relay.open == 0
        finally:
            await relay.stop()

    run(go())


def test_a_client_over_the_channels_limit_is_closed_and_the_others_keep_going(tmp_path):
    async def go():
        relay, door, link = await world(tmp_path, rs.Limits(**{**FAST, "clients_per_channel": 1}))
        try:
            await until("the hub registers", lambda: link.state == "online")
            reader, writer = await tls_client(relay.port)
            second_reader, second_writer = await asyncio.open_connection("127.0.0.1", relay.port)
            second_writer.write(client_hello())
            assert await closed(second_reader)
            writer.write(b"still here")
            assert await reader.readexactly(10) == b"still here"
            writer.close()
        finally:
            await teardown(relay, door, link)

    run(go())


def test_one_address_over_its_share_of_sockets_is_closed(tmp_path):
    async def go():
        relay = await rs.Relay(rs.Identity(tmp_path / "relay"), rs.Limits(**{**FAST, "per_source": 2}),
                               host="127.0.0.1", port=0).start()
        try:
            held = [await asyncio.open_connection("127.0.0.1", relay.port) for _ in range(2)]
            await until("the two are held", lambda: relay.open == 2)
            reader, _ = await asyncio.open_connection("127.0.0.1", relay.port)
            assert await closed(reader, 2.0)
            for _, w in held:
                w.close()
        finally:
            await relay.stop()

    run(go())


def test_new_connections_from_one_address_are_rate_limited(tmp_path):
    async def go():
        relay = await rs.Relay(rs.Identity(tmp_path / "relay"), rs.Limits(**{**FAST, "new_per_minute": 3}),
                               host="127.0.0.1", port=0).start()
        try:
            for _ in range(3):
                _, w = await asyncio.open_connection("127.0.0.1", relay.port)
                w.close()
            reader, _ = await asyncio.open_connection("127.0.0.1", relay.port)
            assert await closed(reader, 2.0)
        finally:
            await relay.stop()

    run(go())


def test_a_stream_with_no_bytes_either_way_is_closed_after_the_idle_time(tmp_path):
    async def go():
        relay, door, link = await world(tmp_path, rs.Limits(**{**FAST, "idle_secs": 0.5}))
        try:
            await until("the hub registers", lambda: link.state == "online")
            reader, writer = await tls_client(relay.port)
            writer.write(b"x")
            assert await reader.readexactly(1) == b"x"
            assert await closed(reader, 3.0)
            await until("the stream is gone on both sides", lambda: relay.streams == 0 and link.streams == 0)
        finally:
            await teardown(relay, door, link)

    run(go())


def test_each_direction_is_held_to_the_rate_limit(tmp_path):
    async def go():
        relay, door, link = await world(tmp_path, rs.Limits(**{**FAST, "bytes_per_sec": 200_000, "burst_bytes": 20_000}),
                                        door_tls=False)
        try:
            await until("the hub registers", lambda: link.state == "online")
            reader, writer = await asyncio.open_connection("127.0.0.1", relay.port)
            loop = asyncio.get_running_loop()
            started = loop.time()
            payload = client_hello() + os.urandom(100_000)
            writer.write(payload)
            await reader.readexactly(len(payload))
            assert loop.time() - started >= 0.35, "100 kB at 200 kB/s, after a 20 kB burst, takes about 0.4 s"
            writer.close()
        finally:
            await teardown(relay, door, link)

    run(go())


def test_a_hub_that_stops_answering_pings_is_dropped_with_its_waiting_clients(tmp_path):
    async def go():
        relay = await rs.Relay(rs.Identity(tmp_path / "relay"), rs.Limits(**FAST), host="127.0.0.1", port=0).start()
        try:
            key = relay_client.channel_key(tmp_path / "hub")
            reader, writer, nonce = await raw_hub(relay)
            await rs._send(writer, "register", pub=relay_client.public_bytes(key).hex(),
                           sig=key.sign(rs.REGISTER + bytes.fromhex(nonce)).hex(),
                           admit=rs.admit_mac(relay.identity.admit, nonce))
            assert (await rs._frame(reader, 5))["t"] == "registered"
            assert len(relay.channels) == 1
            await until("the silent hub is dropped", lambda: not relay.channels, timeout=5)
            writer.close()
        finally:
            await relay.stop()

    run(go())


# ---------- the relay restarts ----------

def test_the_hub_dials_again_after_the_relay_restarts_and_clients_reach_it(tmp_path):
    async def go():
        relay, door, link = await world(tmp_path)
        port = relay.port
        try:
            await until("the hub registers", lambda: link.state == "online")
            first = link.channel
            await relay.stop()
            await until("the hub sees the relay go", lambda: link.state == "offline")
            relay = await rs.Relay(rs.Identity(tmp_path / "relay"), rs.Limits(**FAST), host="127.0.0.1", port=port).start()
            await until("the hub registers again", lambda: link.state == "online", timeout=10)
            assert link.channel == first, "the channel is the hub's key's: the same after a restart"
            _, writer = await tls_client(relay.port)
            assert peer_fp(writer) == door.fp
            writer.close()
        finally:
            await teardown(relay, door, link)

    run(go())


# ---------- what it answers and holds ----------

def test_health_answers_counts_only_and_anything_else_plain_is_closed(tmp_path):
    async def go():
        relay, door, link = await world(tmp_path)
        try:
            await until("the hub registers", lambda: link.state == "online")
            reader, writer = await asyncio.open_connection("127.0.0.1", relay.port)
            writer.write(b"GET /health HTTP/1.1\r\nHost: relay\r\n\r\n")
            answer = (await reader.read()).decode()
            assert answer.startswith("HTTP/1.1 200")
            body = json.loads(answer.split("\r\n\r\n", 1)[1])
            assert body == {"ok": True, "channels": 1, "streams": 0}
            assert link.channel not in answer
            reader, writer = await asyncio.open_connection("127.0.0.1", relay.port)
            writer.write(b"GET /channels HTTP/1.1\r\n\r\n")
            assert await reader.read() == b""
        finally:
            await teardown(relay, door, link)

    run(go())
    assert rs._health(1) == 1  # nothing listens there


class Kept:
    """A writer that keeps what it is given."""

    def __init__(self):
        self.got = bytearray()

    def write(self, data: bytes) -> None:
        self.got += data

    async def drain(self) -> None:
        pass


@pytest.mark.parametrize("peer", ["203.0.113.9", "2001:db8::9", "::ffff:203.0.113.9", "not an address"])
def test_health_from_another_machine_says_ok_and_no_counts(tmp_path, peer):
    """The counts show when a device or a call is live: only the relay's own machine (the container's health check)
    hears them."""
    async def go():
        relay = rs.Relay(rs.Identity(tmp_path / "relay"), rs.Limits(**FAST))
        relay.channels["c" * 26] = rs._Channel("c" * 26, b"k" * 32, None, "198.51.100.7")
        answers = {}
        for who in (peer, "127.0.0.1", "::1", "::ffff:127.0.0.1"):
            reader, writer = asyncio.StreamReader(), Kept()
            reader.feed_data(b"ET /health HTTP/1.1\r\n")
            await relay._plain(b"G", reader, writer, who)
            answers[who] = json.loads(bytes(writer.got).split(b"\r\n\r\n", 1)[1])
        assert answers.pop(peer) == {"ok": True}
        assert all(body == {"ok": True, "channels": 1, "streams": 0} for body in answers.values()), answers

    run(go())


def test_the_relay_keeps_only_its_certificate_and_admission_secret_and_logs_no_secret(tmp_path, caplog):
    async def go():
        relay, door, link = await world(tmp_path)
        try:
            await until("the hub registers", lambda: link.state == "online")
            reader, writer = await tls_client(relay.port)
            writer.write(b"payload-never-logged")
            await reader.readexactly(20)
            writer.close()
        finally:
            await teardown(relay, door, link)

    with caplog.at_level("DEBUG", logger="pointe.relay"):
        run(go())
    assert sorted(p.name for p in (tmp_path / "relay").iterdir()) == ["admit", "cert.pem", "key.pem"]
    assert oct((tmp_path / "relay" / "admit").stat().st_mode)[-3:] == "600"
    admit = (tmp_path / "relay" / "admit").read_text().strip()
    assert admit not in caplog.text and "payload-never-logged" not in caplog.text


def test_the_line_round_trips_and_a_damaged_line_is_refused(tmp_path):
    identity = rs.Identity(tmp_path)
    line = identity.line("203.0.113.7", 443)
    assert rs.parse_line(line) == {"host": "203.0.113.7", "port": 443, "fp": identity.fingerprint, "admit": identity.admit}
    assert rs.parse_line(identity.line(None, 8443))["host"] is None
    for bad in ("pointe://relay?v=2&port=443", line.replace("fp=", "fp=zz"), line.replace("port=443", "port=0"),
                line.replace("pointe://relay", "pointe://hub"), line.replace("admit=", "admit=1"),
                line.replace("203.0.113.7", "evil;rm"), "https://example.com"):
        with pytest.raises(ValueError):
            rs.parse_line(bad)
    assert rs.Identity(tmp_path).fingerprint == identity.fingerprint, "made once: the hub's pin outlives a restart"


def test_an_admission_secret_in_capitals_still_works_as_it_did(tmp_path):
    """hex in capitals reads as the same bytes, and a hub's line is read in either case: a hand-made file keeps working."""
    rs.Identity(tmp_path)
    (tmp_path / "admit").write_text("AB" * 32 + "\n")
    assert rs.Identity(tmp_path).admit == "ab" * 32


@pytest.mark.parametrize("held", ["", "\n", "zz" * 32, "ab" * 31, "ab" * 33])
def test_an_admission_file_that_is_not_a_secret_stops_serve_and_line_with_one_line(tmp_path, monkeypatch, capsys, held):
    """An empty file would make the admission key empty (anyone could answer the challenge); anything else not 64
    lowercase hex characters would fail each hub's register. The relay says so and does not start, and never makes a new
    secret on its own: the hub's line would stop working without a word."""
    rs.Identity(tmp_path)
    (tmp_path / "admit").write_text(held)

    def served(*args, **kwargs):
        raise AssertionError("the relay started")

    monkeypatch.setattr(rs, "Relay", served)
    for command in (["serve", "--port", "1"], ["line", "--host", "203.0.113.7"]):
        assert rs.main([*command, "--state", str(tmp_path)]) == 1
        out, err = capsys.readouterr()
        assert out == "" and len(err.strip().splitlines()) == 1, err
        assert str(tmp_path / "admit") in err and "delete it" in err and "pointe relay line" in err
    assert (tmp_path / "admit").read_text() == held


def test_the_client_hello_parser_reads_the_name_and_the_alpn_list():
    incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
    context = client_context()
    context.set_alpn_protocols(["h2", rs.ALPN])
    tls = context.wrap_bio(incoming, outgoing, server_hostname="abc.relay.example")
    with pytest.raises(ssl.SSLWantReadError):
        tls.do_handshake()
    record = outgoing.read()
    assert rs.parse_client_hello(record[5:]) == ("abc.relay.example", ["h2", rs.ALPN])
    with pytest.raises((ValueError, IndexError)):
        rs.parse_client_hello(b"\x02\x00\x00\x01\x00")


# ---------- review ----------

def test_a_name_for_another_hubs_channel_never_reaches_the_one_hub_that_is_online(tmp_path):
    """Hub A is down and hub B is the only one on the relay: A's phone must not be handed B's certificate (its pin
    would refuse it, and the app would say the certificate changed). Any other name still reaches the one hub."""
    async def go():
        relay, door, link = await world(tmp_path)
        try:
            await until("the hub registers", lambda: link.state == "online")
            other = rs.channel_id(b"\x01" * 32)
            reader, writer = await asyncio.open_connection("127.0.0.1", relay.port)
            writer.write(client_hello(f"{other}.relay.example"))
            assert await closed(reader), "a channel id that is not here goes nowhere"
            _, writer = await tls_client(relay.port, "relay.example")
            assert peer_fp(writer) == door.fp
            writer.close()
        finally:
            await teardown(relay, door, link)

    run(go())


def test_one_address_cannot_hold_every_device_slot_of_a_hub(tmp_path):
    limits = rs.Limits()
    assert limits.per_source * 2 <= limits.clients_per_channel and limits.per_source >= 16


def test_the_hubs_own_address_is_not_held_to_a_strangers_limits(tmp_path):
    """The hub dials the relay once per client: strangers from the same address as the hub (here, loopback) must not
    use up its budget, or its attaches and its next register are refused."""
    async def go():
        relay, door, link = await world(tmp_path, rs.Limits(**{**FAST, "new_per_minute": 4, "per_source": 3}))
        try:
            await until("the hub registers", lambda: link.state == "online")
            for _ in range(3):  # the hub's own address now has more clients than a stranger may open
                reader, writer = await tls_client(relay.port)
                writer.write(b"y")
                assert await reader.readexactly(1) == b"y"
                writer.close()
        finally:
            await teardown(relay, door, link)

    run(go())


def test_the_hub_opens_no_more_streams_than_a_hub_may_have(tmp_path):
    """A relay that sends open after open gets at most the relay's device limit of dials back."""
    async def go():
        relay = await rs.Relay(rs.Identity(tmp_path / "relay"), rs.Limits(**FAST), host="127.0.0.1", port=0).start()
        link = relay_client.RelayLink(hub_state(tmp_path / "hub", relay), 1)
        link.backoff = lambda attempt: 0.05
        dials = []

        async def counted(config, key, sid, peer=None):
            dials.append(sid)
            await asyncio.sleep(5)

        link._stream = counted
        link.start()
        try:
            await until("the hub registers", lambda: link.state == "online")
            channel = relay.channels[link.channel]
            for n in range(relay_client.MAX_STREAMS + 10):
                await rs._send(channel.writer, "open", sid=f"{n:032x}")
            await until("the opens are read", lambda: len(dials) >= relay_client.MAX_STREAMS)
            await asyncio.sleep(0.2)
            assert len(dials) == relay_client.MAX_STREAMS
        finally:
            await link.stop()
            await relay.stop()

    run(go())


def test_the_limiter_forgets_addresses_that_have_been_quiet(tmp_path):
    clock = [0.0]
    relay = rs.Relay(rs.Identity(tmp_path / "relay"), rs.Limits(), clock=lambda: clock[0])
    for n in range(10):
        assert relay._admit_source(f"203.0.113.{n}")
    clock[0] += 3600
    relay._forget_quiet()
    assert relay._buckets == {}


def test_the_hubs_own_address_has_a_cap_of_its_own_not_none(tmp_path):
    """Strangers can share the hub's address (a carrier NAT, an office): it gets room for every device's dial back,
    and no more."""
    async def go():
        relay = await rs.Relay(rs.Identity(tmp_path / "relay"), rs.Limits(**FAST), host="127.0.0.1", port=0).start()
        try:
            relay.channels["c" * 26] = rs._Channel("c" * 26, b"k" * 32, None, "198.51.100.7")
            relay._per_source["198.51.100.7"] = relay.limits.clients_per_channel + rs.HUB_SPARE - 1
            assert relay._admit_source("198.51.100.7")
            relay._per_source["198.51.100.7"] += 1
            assert not relay._admit_source("198.51.100.7")
            admitted = sum(relay._admit_source("198.51.100.8") for _ in range(5000))
            assert admitted <= relay.limits.new_per_minute, "a stranger's address keeps its rate"
        finally:
            relay.channels.clear()
            await relay.stop()

    run(go())


# ---------- a stranger cannot hold the route ----------

async def to_the_end(reader, timeout: float = 3.0) -> bytes:
    """Everything the other side sends until it closes; TimeoutError if it does not close within `timeout`."""
    got = bytearray()
    while data := await asyncio.wait_for(reader.read(65536), timeout):
        got += data
    return bytes(got)


def test_a_client_that_says_nothing_after_its_first_message_is_closed_after_the_handshake_time(tmp_path):
    """The hub answers the ClientHello; a real client then sends its Finished within a round trip. One that stays quiet
    only holds a place, and loses it long before the idle time."""
    async def go():
        relay, door, link = await world(tmp_path, rs.Limits(**{**FAST, "handshake_secs": 0.3}))
        try:
            await until("the hub registers", lambda: link.state == "online")
            reader, writer = await asyncio.open_connection("127.0.0.1", relay.port)
            writer.write(client_hello())
            assert await to_the_end(reader), "the hub's answer came, then the close"
            await until("the stream is gone on both sides", lambda: relay.streams == 0 and link.streams == 0)
        finally:
            await teardown(relay, door, link)

    run(go())


def test_a_client_that_sends_only_a_change_cipher_spec_is_still_setting_up(tmp_path):
    """Any byte is not a finished handshake: TLS 1.3's compatibility ChangeCipherSpec is six bytes a stranger can send
    for free. Only a record of application data (the Finished travels in one) counts as spoken."""
    async def go():
        relay, door, link = await world(tmp_path, rs.Limits(**{**FAST, "handshake_secs": 0.3}))
        try:
            await until("the hub registers", lambda: link.state == "online")
            reader, writer = await asyncio.open_connection("127.0.0.1", relay.port)
            writer.write(client_hello() + b"\x14\x03\x03\x00\x01\x01")
            assert await asyncio.wait_for(to_the_end(reader), 5), "the hub's answer came, then the close"
            await until("the stream is gone on both sides", lambda: relay.streams == 0 and link.streams == 0)
        finally:
            await teardown(relay, door, link)

    run(go())


def test_a_client_that_sends_only_the_header_of_application_data_is_still_setting_up(tmp_path):
    async def go():
        relay, door, link = await world(tmp_path, rs.Limits(**{**FAST, "handshake_secs": 0.3}))
        try:
            await until("the hub registers", lambda: link.state == "online")
            reader, writer = await asyncio.open_connection("127.0.0.1", relay.port)
            writer.write(client_hello() + b"\x17\x03\x03\x40\x00")
            assert await asyncio.wait_for(to_the_end(reader), 5), "the hub's answer came, then the close"
            await until("the stream is gone on both sides", lambda: relay.streams == 0 and link.streams == 0)
        finally:
            await teardown(relay, door, link)

    run(go())


def test_records_are_read_by_their_headers_across_reads():
    records = rs._Records()
    ccs, app = b"\x14\x03\x03\x00\x01\x01", b"\x17\x03\x03\x00\x03abc"
    assert not records.feed(ccs[:2]) and not records.feed(ccs[2:] + app[:4]) and not records.feed(app[4:7])
    assert records.feed(app[7:])
    assert not rs._Records().feed(b"\x17\x03\x03\x40\x00"), "a header alone: the record never comes whole"
    assert not rs._Records().feed(b"\x16\x03\x03\x00\x02\x17\x17")  # a 0x17 inside a record is not a header


def test_a_client_that_finishes_its_handshake_outlasts_the_handshake_time(tmp_path):
    async def go():
        relay, door, link = await world(tmp_path, rs.Limits(**{**FAST, "handshake_secs": 0.3}))
        try:
            await until("the hub registers", lambda: link.state == "online")
            reader, writer = await tls_client(relay.port)
            await asyncio.sleep(0.6)
            writer.write(b"still here")
            assert await reader.readexactly(10) == b"still here"
            writer.close()
        finally:
            await teardown(relay, door, link)

    run(go())


def test_one_source_holds_few_connections_still_being_set_up_and_another_source_is_not_held_to_its_count(tmp_path):
    """Connections waiting for the hub, or joined but silent since their first message, count against their source;
    over the cap a new one is closed before the hub hears of it. Connections that have spoken do not count."""
    async def go():
        limits = rs.Limits(**{**FAST, "handshakes_per_source": 2, "handshake_secs": 10})
        relay, door, link = await world(tmp_path, limits)
        held = []
        try:
            await until("the hub registers", lambda: link.state == "online")
            for _ in range(2):  # spoken: not counted
                reader, writer = await tls_client(relay.port)
                writer.write(b"x")
                assert await reader.readexactly(1) == b"x"
                held.append(writer)
            for _ in range(2):  # silent since the first message: counted
                reader, writer = await asyncio.open_connection("127.0.0.1", relay.port)
                writer.write(client_hello())
                assert await reader.read(1), "the hub answers"
                held.append(writer)
            assert relay.streams == 4
            reader, writer = await asyncio.open_connection("127.0.0.1", relay.port)
            writer.write(client_hello())
            assert await to_the_end(reader) == b"", "closed, with no answer from the hub"
            assert relay.streams == link.streams == 4
            ours, theirs = socket.socketpair()  # another source: the relay is handed a socket as if it came from there
            c_reader, c_writer = await asyncio.open_connection(sock=ours)
            r_reader, r_writer = await asyncio.open_connection(sock=theirs)
            other = asyncio.create_task(relay._client(client_hello(), None, r_reader, r_writer, "198.51.100.9"))
            assert await asyncio.wait_for(c_reader.read(1), 3), "the hub answers the other source"
            c_writer.close()
            await asyncio.wait_for(other, 3)
            held.append(writer)
        finally:
            for writer in held:
                writer.close()
            await teardown(relay, door, link)

    run(go())


def test_an_ipv6_address_counts_as_its_64_and_a_mapped_ipv4_one_as_its_ipv4():
    assert rs._source("2001:db8:1:2::a") == rs._source("2001:db8:1:2:ffff:ffff:ffff:ffff") == "2001:db8:1:2::/64"
    assert rs._source("2001:db8:1:3::a") != rs._source("2001:db8:1:2::a")
    assert rs._source("::ffff:203.0.113.9") == rs._source("203.0.113.9") == "203.0.113.9"
    assert rs._source("fe80::1%en0") == "fe80::/64"
    assert rs._source("not an address") == "not an address"


class Silent:
    """A socket's far end as `_accepted` sees it: an address, and nothing written back."""

    def __init__(self, address: str):
        self.address, self.closed = address, False

    def get_extra_info(self, name):
        return (self.address, 40000, 0, 0) if name == "peername" else None

    def close(self) -> None:
        self.closed = True


def test_addresses_in_one_ipv6_64_share_one_count_and_one_rate(tmp_path):
    async def go():
        relay = rs.Relay(rs.Identity(tmp_path / "relay"), rs.Limits(**{**FAST, "per_source": 2, "new_per_minute": 3}))
        readers, tasks = [], []

        def connect(address):
            readers.append(asyncio.StreamReader())
            tasks.append(asyncio.create_task(relay._accepted(readers[-1], Silent(address))))
            return tasks[-1]

        try:
            connect("2001:db8:1:2::a"), connect("2001:db8:1:2::b"), connect("2001:db8:1:3::a")
            await asyncio.sleep(0.05)
            assert relay._per_source == {"2001:db8:1:2::/64": 2, "2001:db8:1:3::/64": 1}
            refused = connect("2001:db8:1:2::c")
            await asyncio.wait_for(refused, 1)
            assert relay._per_source["2001:db8:1:2::/64"] == 2, "a third address in the /64 is over its count"
            for reader in readers:
                reader.feed_eof()
            await asyncio.gather(*tasks)
            assert relay._per_source == {}
            assert relay._admit_source(rs._source("2001:db8:1:2::d")), "the /64's third new connection this minute"
            assert not relay._admit_source(rs._source("2001:db8:1:2::e")), "and its rate is spent: 3 a minute"
            assert relay._admit_source(rs._source("2001:db8:1:3::d"))
            # A hub's /64 is the hub's: a stranger beside it shares the hub's cap and has no rate.
            relay.channels["c" * 26] = rs._Channel("c" * 26, b"k" * 32, None, "2001:db8:5:6::1")
            relay._per_source["2001:db8:5:6::/64"] = relay.limits.per_source + 1
            assert all(relay._admit_source(rs._source("2001:db8:5:6::2")) for _ in range(10))
        finally:
            for reader in readers:
                reader.feed_eof()
            await asyncio.gather(*tasks, return_exceptions=True)

    run(go())


# ---------- each client's own address reaches the hub ----------

def test_the_relay_names_each_clients_address_to_the_hub_on_its_own_link(tmp_path):
    """Said by the relay on the hub's authenticated control link, never taken from the client: the hub learns which
    address each joined stream came from, by the loopback port of its own connection to the door."""
    async def go():
        relay, door, link = await world(tmp_path)
        seen = []
        original = door._echo

        async def echo(reader, writer):
            seen.append(link.peers.get(tuple(writer.get_extra_info("peername")[:2])))
            await original(reader, writer)

        door.server.close()
        door.server = await asyncio.start_server(echo, "127.0.0.1", door.port, ssl=door.server_ssl)
        try:
            await until("the hub registers", lambda: link.state == "online")
            reader, writer = await tls_client(relay.port)
            writer.write(b"x")
            await reader.readexactly(1)
            assert seen == ["127.0.0.1"]
            writer.close()
            await until("the mapping goes with the stream", lambda: link.peers == {})
        finally:
            await teardown(relay, door, link)

    run(go())


def test_an_address_the_relay_names_must_be_an_address(tmp_path):
    assert relay_client.peer_address("203.0.113.9") == "203.0.113.9"
    assert relay_client.peer_address("2001:db8::7") == "2001:db8::7"
    for bad in ("evil.example", "", None, 7, "203.0.113.9; drop"):
        assert relay_client.peer_address(bad) is None
