"""Signing out (`pointe pair rotate` and `off`, Unpair all) ends what is connected now, not only what connects next: a
call from a phone's browser and an invited person's link check their own pairing, so they end whatever the phone
listener does. Over the daemon's own TLS listener, here one whose stop fails."""

import asyncio
import contextlib
import hashlib
import json
import shutil
import time

import aiohttp
import httpx
import pytest
from test_guests import MACHINE_FRAMES
from test_orchestrator import d  # noqa: F401  (a fixture)
from uvicorn.protocols.websockets.websockets_sansio_impl import WebSocketsSansIOProtocol

from pointe import listener
from pointe import nodelink
from pointe import pair
from pointe import phone_pairing
from pointe import remote
from ports import free_port

SOON = 3.0  # a check that ran has closed the connection by then


class StopFails(WebSocketsSansIOProtocol):
    def shutdown(self) -> None:
        raise RuntimeError("this listener does not stop")


@pytest.fixture
def served(d, monkeypatch):  # noqa: F811
    """The daemon's app on its phone listener, 127.0.0.1 and a port of its own."""
    for module in (pair, remote):
        monkeypatch.setattr(module, "TLS_PORT", free_port() if module is pair else pair.TLS_PORT)
    monkeypatch.setattr(pair, "STATE", d.STATE_DIR)
    for name, fresh in (("_servers", {}), ("_tasks", {}), ("problems", {}), ("_task", None), ("_restarting", None)):
        monkeypatch.setattr(d.REMOTE, name, fresh)  # a test before this one left its own, of a loop now closed
    monkeypatch.setattr(listener, "ClosedOnce", StopFails)
    monkeypatch.setenv("POINTE_CERT_NAMES_HERE", "0")

    async def nothing(*_a, **_k):
        return None

    async def run_call(transport):
        while (await transport._client._websocket.receive())["type"] != "websocket.disconnect":
            pass

    monkeypatch.setattr(d, "run_call", run_call)
    monkeypatch.setattr(d.KEEP_AWAKE, "update", nothing)
    monkeypatch.setattr(d.door, "follow", nothing)
    with contextlib.redirect_stdout(None):
        pair.setup("127.0.0.1", "127.0.0.1")
    d.REMOTE.load()
    yield d
    d.PEOPLE.live.clear()
    for person in list(d.PEOPLE.people.people):
        d.PEOPLE.people.remove(person)
    for invites in (d.HUB.invites, d.PEOPLE.invites):
        invites.cancel()
    for name in ("remote.json", "remote_token", "people.json", "phones.json", "nodes.json", "phone-code.json"):
        (d.STATE_DIR / name).unlink(missing_ok=True)
    shutil.rmtree(d.STATE_DIR / "tls", ignore_errors=True)
    d.REMOTE.load()


async def until(probe, secs: float = 10.0) -> None:
    end = time.monotonic() + secs
    while not probe():
        assert time.monotonic() < end, "timed out"
        await asyncio.sleep(0.02)


@contextlib.asynccontextmanager
async def listening(d):  # noqa: F811
    d.REMOTE._app = d.app
    d.REMOTE._open("127.0.0.1")
    await until(lambda: d.REMOTE.listening)
    try:
        async with aiohttp.ClientSession() as http:
            yield http
    finally:
        if d.state.call_socket is not None:
            await d.state.call_socket.close()
        await d.REMOTE.stop()
        others = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        for task in others:
            task.cancel()
        await asyncio.gather(*others, return_exceptions=True)


def wss(path: str) -> str:
    return f"wss://127.0.0.1:{remote.TLS_PORT}{path}"


async def browser_call(d, http):  # noqa: F811
    ws = await http.ws_connect(wss("/voice/call"), ssl=False, headers={"Cookie": f"{remote.COOKIE}={d.REMOTE.token}"})
    await until(lambda: d.state.call_socket is not None)
    return ws


async def linked_person(d, http):  # noqa: F811
    """Dana's voice, linked as a machine's guest is: her key answers the nonce, then a welcome each way."""
    dana = d.PEOPLE.people.add("Dana", "send", "127.0.0.1", [], time.time())
    ws = await http.ws_connect(wss(nodelink.HOST_PATH), ssl=False)
    challenge = nodelink.decode(await ws.receive_str(), {**MACHINE_FRAMES, **nodelink.NODE_FRAMES})
    await ws.send_str(nodelink.encode(
        "voice.hello", auth=nodelink.answer(dana["key"], challenge["nonce"], challenge["host"]["id"]), person=dana["id"],
        protocol=nodelink.PROTOCOL, protocol_min=2, features=["people"], voice={"name": "laptop", "version": "0"}, vendors=[]))
    await ws.receive_str()
    await ws.send_str(nodelink.encode("welcome", protocol=2, call_up=False, approvals_terminal=False, vendors=[], resume={}))
    await until(lambda: dana["id"] in d.PEOPLE.live)
    return ws


async def closed(ws, secs: float = SOON) -> int | None:
    """The code this connection was closed with, or None while it is open."""
    with contextlib.suppress(asyncio.TimeoutError):
        async with asyncio.timeout(secs):
            while (message := await ws.receive()).type in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                pass
            return message.data if message.type is aiohttp.WSMsgType.CLOSE else ws.close_code or 1006
    return None


def sign_out(how: str) -> None:
    with contextlib.redirect_stdout(None):
        {"rotate": pair.rotate, "off": pair.off}[how]()


@pytest.mark.parametrize("restart", ["whose stop fails", "whose restart raises"])
@pytest.mark.parametrize("how", ["rotate", "off"])
@pytest.mark.parametrize("who", [browser_call, linked_person], ids=["a browser's call", "an invited person"])
def test_signing_everyone_out_ends_what_is_connected(served, monkeypatch, who, how, restart):
    async def raises(**_k):
        raise RuntimeError("the listener did not restart")

    async def go():
        async with listening(served) as http:
            ws = await who(served, http)
            if "raises" in restart:
                monkeypatch.setattr(served.REMOTE, "restart", raises)
            sign_out(how)
            await served._follow_pairing()
            assert await closed(ws) == 4401

    asyncio.run(go())


def test_unpair_all_ends_a_browsers_call(served):
    async def go():
        async with listening(served) as http:
            ws = await browser_call(served, http)
            transport = httpx.ASGITransport(app=served.app, client=("127.0.0.1", 50000))
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:7860",
                                         cookies={"pointe_local": served.PAGE_KEY}) as page:
                assert (await page.post("/voice/phone/unpair", json={"all": True}, timeout=20)).status_code == 200
            assert await closed(ws) == 4401

    asyncio.run(go())


def test_a_browser_still_paired_keeps_its_call(served):
    """A round of housekeeping with nothing changed, and the unpairing of one phone app."""
    async def go():
        async with listening(served) as http:
            ws = await browser_call(served, http)
            await served._follow_pairing()
            await served._end_phone_call({"another phone"})
            assert await closed(ws, 0.5) is None

    asyncio.run(go())


def test_signing_phones_out_leaves_the_call_of_the_page_on_this_computer(served):
    ended = []

    class Here:
        who, scope = "page", {"type": "websocket", "server": ("127.0.0.1", 7860), "headers": []}

        async def close(self, *args):
            ended.append(args)

    async def go():
        served.state.call_socket = Here()
        sign_out("off")
        await served._follow_pairing()

    asyncio.run(go())
    assert ended == []


# ---------- a code nobody has used yet ----------

def phone_code(d):  # noqa: F811
    phones = phone_pairing.PhoneLink(d.STATE_DIR, d.PHONES)
    code = phones.invites.make()
    return lambda: phones.redeem({"code": code, "device": "Mira's iPhone"}, "10.0.0.9")[0]


def terminal_code(d):  # noqa: F811
    """`pointe add phone` leaves its code's SHA-256 for the daemon."""
    phones = phone_pairing.PhoneLink(d.STATE_DIR, d.PHONES)
    (d.STATE_DIR / "phone-code.json").write_text(json.dumps(
        {"hash": hashlib.sha256(b"ABCD2345").hexdigest(), "until": time.time() + 200}))

    def redeem():
        phones.take_terminal_code()
        return phones.redeem({"code": "ABCD-2345", "device": "Mira's iPhone"}, "10.0.0.9")[0]

    return redeem


def machine_code(d):  # noqa: F811
    code = d.HUB.invites.make()
    return lambda: d.HUB.pair({"code": code, "name": "devbox", "os": "linux"}, "10.0.0.9")[0]


def person_code(d):  # noqa: F811
    code = d.PEOPLE.invite("Erin", "send", lambda code, here: "line")["code"]
    return lambda: d.PEOPLE.pair({"code": code}, "10.0.0.9")[0]


CODES = [phone_code, terminal_code, machine_code, person_code]


@pytest.mark.parametrize("made", CODES, ids=lambda f: f.__name__)
@pytest.mark.parametrize("how", ["rotate", "off", "unpair all"])
def test_a_code_made_before_a_sign_out_pairs_nothing_after_it(served, monkeypatch, how, made):
    monkeypatch.setattr(served.PEOPLE, "labs_refusal", lambda: None)
    redeem = made(served)
    served.PHONES.unpair_all() if how == "unpair all" else sign_out(how)
    assert redeem() == 403
    served.PEOPLE.people.refresh()  # as the daemon does before every lookup: an earlier test may have left someone in memory
    assert not served.PHONES.status()["paired"] and not served.PEOPLE.people.people
    assert served.HUB.nodes.by_name("devbox") is None


@pytest.mark.parametrize("how", ["rotate", "off"])
def test_codes_end_before_the_keys_do(served, monkeypatch, how):
    """In that order, so a device that pairs in the same moment is signed out too."""
    code, outstanding = served.HUB.invites.make(), []
    everyone = pair._sign_everyone_out
    monkeypatch.setattr(pair, "_sign_everyone_out", lambda: outstanding.append(served.HUB.invites.outstanding) or everyone())
    sign_out(how)
    assert code and outstanding == [False]


def test_rotate_ends_a_terminal_code_before_the_new_mark_exists(served, monkeypatch):
    """A phone that pairs while rotate runs: were `pointe add phone`'s code still on disk when the new mark is
    written, the daemon would adopt it under that mark and the code would outlive the rotate."""
    terminal_code(served)
    write, seen = pair._write_private, []
    monkeypatch.setattr(pair, "_write_private", lambda path, text: (
        seen.append((served.STATE_DIR / "phone-code.json").exists()) if path.name == "remote_token" else None,
        write(path, text))[1])
    sign_out("rotate")
    assert seen == [False]


@pytest.mark.parametrize("made", CODES, ids=lambda f: f.__name__)
def test_a_code_works_once_when_nothing_was_signed_out(served, monkeypatch, made):
    monkeypatch.setattr(served.PEOPLE, "labs_refusal", lambda: None)
    redeem = made(served)
    assert (redeem(), redeem()) == (200, 403)


@pytest.mark.parametrize("how", ["rotate", "unpair all"])
def test_the_screens_say_why_a_code_ended_and_no_more(served, how):
    """Unpair all signs out phones only, and ends every code not used yet with them: the reason says what changed,
    never that every machine and person was signed out."""
    served.HUB.invites.make()
    served.PHONES.unpair_all() if how == "unpair all" else sign_out(how)
    assert served.HUB.invites.status() is None
    ended = served.HUB.invites.ended
    assert "pairing secret changed" in ended and "Unpair all" in ended, ended
    assert "everything" not in ended and "signed out" not in ended


def test_unpair_all_replaces_the_pairing_secret_whole_and_private(served):
    """A new file moved into place, 0600 from its first byte: never the old one cut and written over, which a reader
    (the listener, a code's check) could find empty or half written."""
    token = served.STATE_DIR / "remote_token"
    before = (token.stat().st_ino, token.read_text())
    assert served.PHONES.unpair_all()
    assert token.stat().st_ino != before[0] and token.read_text() != before[1]
    assert oct(token.stat().st_mode)[-3:] == "600" and len(token.read_text()) == 64
