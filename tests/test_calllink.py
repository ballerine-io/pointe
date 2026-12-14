"""The call's link (calllink.py, phone.py protocol 5): a call that outlives a dropped socket, and a pipeline that never
waits on a slow client. The app's side of the same rules: apps/PointeKit/Tests/PointeUIUnitTests/LinkMachineTests.swift."""

import asyncio
import json
import sys
from pathlib import Path

sys.path[0:0] = [str(Path(__file__).resolve().parent.parent)]

from pointe import calllink  # noqa: E402
from pointe import phone  # noqa: E402
from test_orchestrator import d  # noqa: E402,F401  (a fixture)

RESUMABLE = json.dumps({"type": "hello", "protocol": 5, "device": "iPhone", "capabilities": ["ptt", "resume", "adpcm"]})
OLD = json.dumps({"type": "hello", "protocol": 4, "device": "iPhone", "capabilities": ["ptt"]})


class Socket:
    """A client socket: what it is told, and what it says."""

    def __init__(self, port=7443, phone_id=None):
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.sent: list = []
        self.closed: int | None = None
        self.stuck = asyncio.Event()  # cleared: a send waits, as on a client that stopped reading
        self.stuck.set()
        self.headers = {}
        self.query_params = {}
        self.scope = {"server": ("127.0.0.1", port), "state": {"pointe_phone_id": phone_id} if phone_id else {}}

    def say(self, text):
        self.inbox.put_nowait({"type": "websocket.receive", "text": text})

    def drop(self, code=1006):
        self.inbox.put_nowait({"type": "websocket.disconnect", "code": code})

    async def receive(self):
        return await self.inbox.get()

    async def send_text(self, text):
        await self.stuck.wait()
        self.sent.append(text)

    async def send_bytes(self, data):
        await self.stuck.wait()
        self.sent.append(data)

    async def close(self, code=1000, reason=""):
        self.closed = code

    def texts(self, kind=None):
        out = [json.loads(m) for m in self.sent if isinstance(m, str)]
        return [m for m in out if kind is None or m.get("type") == kind]


def link_on(socket, grace=5.0, **kw):
    beat = phone.Heartbeat()
    return calllink.CallLink(socket, "phone", beat, phone.PhoneSerializer(beat), grace=grace, **kw)


async def until(check, secs=5.0):
    """A loaded machine starts the transport slowly: wait for the outcome, not a fixed time."""
    for _ in range(int(secs / 0.01)):
        if check():
            return
        await asyncio.sleep(0.01)
    assert check()


async def settle():
    for _ in range(5):
        await asyncio.sleep(0)


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 10))


def test_the_hello_is_answered_with_the_calls_token_and_codec():
    async def go():
        a = Socket()
        link = link_on(a)
        a.say(RESUMABLE)
        assert json.loads((await link.receive())["text"])["type"] == "hello"  # the pipeline still sees the hello
        await settle()
        [answer] = a.texts("call")
        assert answer == {"type": "call", "resume": link.token, "resumed": False, "codec": "adpcm", "grace": 5.0}
        assert link.serializer.down == phone.ADPCM and link.resumable
        assert len(link.token) >= 20
    run(go())


def test_the_hello_is_answered_as_it_arrives_not_when_the_pipeline_first_reads():
    """The answer waited for the pipeline (seconds, on a Linux hub): a link that dropped meanwhile had no token to come
    back with. Held (the daemon, until its ears are built), it goes once the call is ready or the pipeline reads."""
    async def go():
        a = Socket()
        link = link_on(a)
        a.say(RESUMABLE)
        await until(lambda: a.texts("call"))
        assert link.resumable
        b = Socket()
        held = link_on(b, held=True)
        b.say(RESUMABLE)
        await asyncio.sleep(0.05)
        assert not b.texts("call") and held.resumable
        held.ready()
        await until(lambda: b.texts("call"))
        c = Socket()
        other = link_on(c, held=True)
        c.say(RESUMABLE)
        await other.receive()  # the pipeline reads: the call is up
        await until(lambda: c.texts("call"))
        assert len(c.texts("call")) == 1
    run(go())


def test_an_old_client_gets_pcm_and_no_grace():
    async def go():
        a = Socket()
        link = link_on(a)
        a.say(OLD)
        await link.receive()
        await settle()
        assert a.texts("call")[0]["codec"] == "pcm16" and a.texts("call")[0]["grace"] == 0
        a.drop(1006)
        assert (await link.receive())["type"] == "websocket.disconnect"  # as before protocol 5: the call ends
        assert link.ended
    run(go())


def test_a_dropped_link_holds_the_call_and_the_same_client_takes_it_back():
    async def go():
        a = Socket()
        link = link_on(a)
        a.say(RESUMABLE)
        await link.receive()
        a.drop(1006)  # Wi-Fi gone: no close frame
        waiting = asyncio.create_task(link.receive())
        await asyncio.sleep(0.05)
        assert not waiting.done() and not link.ended, "the pipeline waits for the client, the call goes on"
        b = Socket()
        hello = json.dumps({**json.loads(RESUMABLE), "resume": link.token})
        assert link.takes(calllink.resume_token(hello), "phone", None)
        carrying = asyncio.create_task(link.resume(b, hello))
        await settle()
        assert b.texts("call")[0]["resumed"] is True
        b.say('{"type": "pong", "id": 1}')
        assert (await waiting)["text"] == '{"type": "pong", "id": 1}'  # the next message comes from the new socket
        assert link.stats["resumes"] == 1 and link.stats["outages"] == 1
        b.drop(1000)  # hung up on the new link
        assert (await link.receive())["type"] == "websocket.disconnect"
        await carrying  # the handler that owns the new socket returns once it no longer carries the call
    run(go())


def test_a_new_link_replaces_one_the_mac_still_thinks_is_up():
    """A network switch: the old socket shows nothing, the phone dials on the new network. No 12 s wait for a 4409."""
    async def go():
        a = Socket()
        link = link_on(a)
        a.say(RESUMABLE)
        await link.receive()
        b = Socket()
        carrying = asyncio.create_task(link.resume(b, json.dumps({**json.loads(RESUMABLE), "resume": link.token})))
        await settle()
        assert a.closed == 4410 and link.socket is b
        a.say('{"type": "pong", "id": 9}')  # the old socket's last words are not the call's
        b.say('{"type": "pong", "id": 2}')
        assert (await link.receive())["text"] == '{"type": "pong", "id": 2}'
        await link.close(4401)
        await carrying
        assert b.closed == 4401
    run(go())


def test_nobody_back_within_the_grace_ends_the_call():
    async def go():
        a = Socket()
        link = link_on(a, grace=0.2)
        a.say(RESUMABLE)
        await link.receive()
        a.drop(1006)
        assert (await link.receive())["type"] == "websocket.disconnect"
        assert link.ended and not link.takes(link.token, "phone", None)
    run(go())


def test_only_this_calls_token_from_the_same_kind_of_client_and_phone_takes_it():
    async def go():
        link = link_on(Socket(), phone_id="p1")
        token = link.token
        assert link.takes(token, "phone", "p1")
        assert not link.takes(token + "x", "phone", "p1")
        assert not link.takes(token, "page", "p1")
        assert not link.takes(token, "phone", "p2"), "another paired phone cannot take this phone's call"
        assert not link.takes(None, "phone", "p1") and not link.takes(7, "phone", "p1")
    run(go())


def test_a_slow_reader_never_holds_up_the_pipeline_and_its_backlog_is_dropped_not_queued():
    async def go():
        a = Socket()
        link = link_on(a)
        a.say(RESUMABLE)
        await link.receive()
        await settle()
        a.stuck.clear()  # the client stopped reading: its socket's sends wait
        chunk = b"\x00" * 480  # 40 ms of 24 kHz ADPCM
        for _ in range(100):  # 4 s of the bot's voice, written as fast as the pipeline writes it
            await asyncio.wait_for(link.send_bytes(chunk), 0.05)
        queued = sum(len(c) for c in link._audio)
        assert queued <= calllink.QUEUE_SECS * phone.OUT_RATE / 2 + len(chunk)
        assert link.stats["dropped_bytes"] >= 80 * len(chunk)
        await link.send_text('{"type": "interrupt"}')  # the user cut in: what waits is stale
        assert not link._audio and link._text[-1] == '{"type": "interrupt"}'
        a.stuck.set()
        await settle()
        assert a.texts("interrupt"), "goes out before any of the stale audio"
    run(go())


def test_bot_audio_is_shed_while_the_client_is_far_behind_and_nearly_dry(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(phone.time, "monotonic", lambda: clock[0])

    async def go():
        a = Socket()
        link = link_on(a)
        beat = link.heartbeat
        first = json.loads(beat.ping())
        clock[0] += 0.2
        beat.pong(first["id"], 0)  # 200 ms round trip at best
        beat.ping()
        clock[0] += 4.0  # that ping waits behind 4 s of audio, and the client said it has nothing left to play
        await link.send_bytes(b"\x00" * 480)
        assert link.stats["shed_bytes"] == 480
        beat.pong(first["id"], 3000)  # it holds 3 s: plays on in time, nothing to drop
        beat.shedding = False
        await link.send_bytes(b"\x00" * 480)
        assert link.stats["shed_bytes"] == 480
    run(go())


def test_the_daemon_takes_the_call_back_on_a_new_socket_and_turns_away_a_stranger(d, monkeypatch):
    """socket_call: one call, one pipeline, over two sockets; a third without the token is told a call is up."""
    calls = []

    async def run_call(transport):
        calls.append(transport)
        d.state.conn = object()
        try:
            while True:
                if (await transport._client._websocket.receive())["type"] == "websocket.disconnect":
                    return
        finally:
            d.state.conn = None

    async def nothing(*_a, **_k):
        return None

    monkeypatch.setattr(d, "run_call", run_call)
    monkeypatch.setattr(d.KEEP_AWAKE, "update", nothing)

    async def go():
        a = Accepting()
        a.say(RESUMABLE)
        first = asyncio.create_task(d.socket_call(a, "phone"))
        await until(lambda: a.texts("call"))
        token = a.texts("call")[0]["resume"]
        stranger = Accepting()
        stranger.say(RESUMABLE)
        await d.socket_call(stranger, "phone")
        assert stranger.closed == 4409
        a.drop(1006)
        b = Accepting()
        b.say(json.dumps({**json.loads(RESUMABLE), "resume": token}))
        second = asyncio.create_task(d.socket_call(b, "phone"))
        await until(lambda: b.texts("call") and d.state.call_link.socket is b)
        assert len(calls) == 1 and b.texts("call")[0]["resumed"] is True and d.state.call_link.socket is b
        assert d.state.phone_socket is d.state.call_link  # Unpair ends the call, whichever socket carries it
        b.drop(1000)
        await asyncio.wait_for(asyncio.gather(first, second), 5)
        assert len(calls) == 1 and d.state.call_link is None
    run(go())


class Accepting(Socket):
    async def accept(self):
        pass


async def _nothing(*_a, **_k):
    return None


def test_hanging_up_during_an_outage_ends_the_held_call(d):
    """The hang-up reached the Mac over HTTP while the call's link was down: the call went on held, and a Connect within
    the grace was turned away as "a call is already up" (4409)."""
    async def go():
        a = Socket()
        link = link_on(a)
        a.say(RESUMABLE)
        await link.receive()
        link.lost(a, "closed 1006")
        d.state.call_link = link
        await d.hang_up(link.token)
        assert link.ended
    run(go())


def test_a_hang_up_from_a_client_not_on_the_call_changes_nothing(d, monkeypatch):
    """A page redialling against the phone's call (4409 each time) pressed Cancel: its hang-up ended drive mode, gave the
    phone call's prompts back to the terminal, and closed the phone's call while its link was in the resume grace."""
    handed = []
    monkeypatch.setattr(d, "_hand_prompts_back", lambda: handed.append(1))

    async def go():
        a = Socket()
        link = link_on(a)
        a.say(RESUMABLE)
        await link.receive()
        link.lost(a, "closed 1006")
        d.state.call_link = link
        await d.hang_up("a stale token")
        await d.hang_up(None)
        assert not link.ended and handed == []
        await d.hang_up(link.token)
        assert link.ended and handed == [1]
    run(go())


def test_a_call_that_cannot_start_closes_with_a_reason_and_no_answer(d, monkeypatch):
    """Ears that could not be built (no key, an old library) closed the link with 1000 and no reason: the phone showed
    "code 1000". Not answered first, so the app takes it as a failed dial and shows the reason, never redials."""
    async def run_call(transport):
        raise ValueError("Missing key inputs argument!")

    monkeypatch.setattr(d, "run_call", run_call)
    monkeypatch.setattr(d.KEEP_AWAKE, "update", _nothing)
    monkeypatch.setattr(d, "_setup", d.vendors.Setup(brain="gemini:b", reader="gemini:r", checker="gemini:c",
                                                     ears="gemini", mouth="elevenlabs:m"))
    monkeypatch.setattr(d.vendors, "has", lambda vendor: vendor != "gemini")
    reasons = []

    class Closing(Accepting):
        async def close(self, code=1000, reason=""):
            self.closed = code
            reasons.append(reason)

    async def go():
        a = Closing()
        a.say(RESUMABLE)
        await d.socket_call(a, "phone")
        assert a.closed == 4500 and not a.texts("call")
        assert "Gemini key" in reasons[0] and len(reasons[0].encode()) <= 123
    run(go())


def test_a_call_with_no_audio_from_the_phone_says_so_once(d, monkeypatch):
    """A Linux hub's call heard nothing for minutes ("0 bytes of microphone audio passed") and said nothing about it."""
    said = []

    async def say(line, tag, readback=False):
        said.append(line)

    async def run_call(transport):
        d.state.conn = object()
        try:
            while True:
                message = await transport._client._websocket.receive()
                if message["type"] == "websocket.disconnect":
                    return
                await d.state.call_client.deserialize(message.get("text") or message.get("bytes"))
        finally:
            d.state.conn = None

    d.PREFS.update({"microphone": "always"})
    monkeypatch.setattr(d, "run_call", run_call)
    monkeypatch.setattr(d, "_say_exactly", say)
    monkeypatch.setattr(d.KEEP_AWAKE, "update", _nothing)
    monkeypatch.setattr(d.phone, "PING_SECS", 0.02)
    monkeypatch.setattr(d, "NO_AUDIO_SECS", 0.1)

    async def go():
        a = Accepting()
        a.say(RESUMABLE)
        call = asyncio.create_task(d.socket_call(a, "phone"))
        await until(lambda: said)
        await asyncio.sleep(0.2)
        assert said == ["I'm not getting any audio from your phone."]
        assert d.current_problem() == said[0]
        a.inbox.put_nowait({"type": "websocket.receive", "bytes": b"\x00\x00" * 160})
        await until(lambda: d.current_problem() is None)
        a.drop(1000)
        await asyncio.wait_for(call, 5)
    run(go())


def test_the_status_is_gzipped_for_a_phone_and_not_on_the_mac(d):
    """Polled twice a second during a call: a few kilobytes each time is as much as the voice on a weak path."""
    import gzip

    from fastapi.testclient import TestClient

    for n in range(8):  # a conversation on screen, as during a call
        d.state.conversation.append(("user" if n % 2 else "assistant", f"the rollout plan, step {n}: " + "details " * 40))
    key = d.phone.phone_key(d.STATE_DIR)
    client = TestClient(d.app, base_url="http://127.0.0.1:7860")
    phone_status = client.get("/voice/status", headers={"authorization": f"Bearer {key}", "accept-encoding": "gzip"})
    assert phone_status.status_code == 200 and phone_status.headers.get("content-encoding") == "gzip"
    assert phone_status.json()["talk"][-1]["text"].startswith("the rollout plan, step 7")  # the client unzips it
    raw = gzip.compress(phone_status.content)  # what crossed the wire, about
    assert len(raw) < len(phone_status.content) / 3
    page = TestClient(d.app, base_url="http://127.0.0.1:7860", cookies={"pointe_local": d.PAGE_KEY})
    on_the_mac = page.get("/voice/status", headers={"accept-encoding": "gzip"})
    assert on_the_mac.status_code == 200 and "content-encoding" not in on_the_mac.headers


def test_a_phone_signed_out_while_its_call_connected_never_starts_it(d, monkeypatch):
    """Unpair (and `pointe pair`) end the call of state.phone_socket: one signed out after its key was checked and before
    the call was set there was missed, and talked on until the liveness round. The call checks its pairing as it starts."""
    calls = []

    async def run_call(transport):
        calls.append(transport)

    monkeypatch.setattr(d, "run_call", run_call)
    monkeypatch.setattr(d.KEEP_AWAKE, "update", _nothing)
    monkeypatch.setattr(d.PHONES, "holds", lambda phone_id: phone_id == "kept")

    async def go():
        gone, kept = Accepting(phone_id="gone"), Accepting(phone_id="kept")
        await d.socket_call(gone, "phone")
        assert (gone.closed, calls, d.state.phone_socket) == (4401, [], None)
        await d.socket_call(kept, "phone")
        assert len(calls) == 1 and kept.closed != 4401
    run(go())


def test_a_phones_browser_signed_out_while_its_call_connected_never_starts_it(d, monkeypatch):
    calls = []

    async def run_call(transport):
        calls.append(transport)

    monkeypatch.setattr(d, "run_call", run_call)
    monkeypatch.setattr(d.KEEP_AWAKE, "update", _nothing)
    allowed = [False]
    monkeypatch.setattr(d.REMOTE, "websocket_allowed", lambda connection: allowed[0])

    def page_on(port):
        page = Accepting(port=port)
        page.scope["type"] = "websocket"
        return page

    async def go():
        page = page_on(d.remote.TLS_PORT)
        await d.socket_call(page, "page")
        assert (page.closed, calls, d.state.call_socket) == (4401, [], None)
        allowed[0] = True
        await d.socket_call(page_on(d.remote.TLS_PORT), "page")
        here = page_on(1)  # the page on this Mac: no browser pairing to check
        allowed[0] = False
        await d.socket_call(here, "page")
        assert len(calls) == 2 and here.closed != 4401
    run(go())
