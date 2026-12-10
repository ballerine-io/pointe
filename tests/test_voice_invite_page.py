"""The voice invite on the page (ui_voice_invite.html), in headless Chrome against the stub Mac of tests/page_rig.py.

The daemon decides when it shows (tests/test_voice_invite.py); the page draws `voice_invite`, says it was seen once,
and sends the answer: Skip and Not now hide it at once, Teach my voice starts enrolment and opens Settings, Voice lock.

uv run --locked pytest -q tests/test_voice_invite_page.py
"""

import asyncio
import os
import sys
from pathlib import Path

import pytest
from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

COPY = {
    "title": "Teach Pointe your voice?",
    "body": "Pointe can then quote you back and keep what you ask it to remember, by voice. A spoken yes then counts only in your voice.",
    "how": "You read a few short lines aloud: about a minute. Your voiceprint stays on this Mac.",
    "fallback": "That went to the screen: Pointe does not know your voice yet. Teach it? About a minute, and it stays on this Mac.",
}
CARD = "(() => { const c = document.getElementById('voiceinvite'); return c.offsetHeight > 0 ? c.innerText : ''; })()"


class InviteMac(StubMac):
    """The stub Mac with the invite's route as daemon.voice_invite_action answers it, and enrolment as the voiceprint
    route starts it (`refuse`: the detail it refuses with instead)."""

    refuse = ""

    async def _post(self, request):
        path, s = request.path, self.status
        if path != "/voice/voiceprint":
            r = await super()._post(request)
            if path == "/voice/voice-invite" and self.posts[-1][1].get("action") != "seen":
                s["voice_invite"] = None
            return r
        body = await request.json()
        self.posts.append((path, body, 0.0))
        if self.refuse:
            return web.json_response({"detail": self.refuse}, status=409)
        if body.get("action") == "enrol":
            s["voice_invite"] = None
            s["voice_lock"]["enrolling"] = {"device": body.get("device"), "progress": 0, "line": 0, "text": "The quick brown fox.",
                                            "seconds": 0, "segments": 0, "rejected": 0, "last_reason": ""}
        return web.json_response({"voice_lock": s["voice_lock"]})


async def opened(kind: str | None, width: int = 1440):
    stub = await InviteMac().start()
    stub.status = fixture(sessions=2, connected=True)
    stub.status["voice_invite"] = {"kind": kind} if kind else None
    browser = await Browser().__aenter__()
    page = await browser.open(stub.url)
    await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": width < 600})
    await page.wait_for_page()
    await page.eval("(async () => { call.state = 'live'; await __fresh(); render(); return true; })()")
    return stub, browser, page


async def closed(stub, browser):
    await browser.__aexit__(None, None, None)
    await stub.stop()


def invite_posts(stub):
    return [b for p, b, _ in stub.posts if p == "/voice/voice-invite"]


@pytest.mark.parametrize("width", [390, 1440])
def test_the_first_invite_says_what_it_unlocks_how_long_where_it_stays_and_skip(width):
    async def run():
        stub, browser, page = await opened("first", width)
        try:
            shown = await until(page, CARD)
            names = await page.eval("[...document.querySelectorAll('#voiceinvite .answer button')].map(b => b.textContent)")
            names.append(await page.eval("(b => b && !b.closest('.answer') && b.textContent)(document.getElementById('invite-skip'))"))
            fits = await page.eval("(() => { const c = document.getElementById('voiceinvite'); return c.scrollWidth <= c.clientWidth; })()")
            await stub.posted("/voice/voice-invite", 1)
            stub.status["voice_invite"] = None  # a meeting came and went: the card leaves, and comes back
            await until(page, f"!{CARD}")
            stub.status["voice_invite"] = {"kind": "first"}
            await until(page, CARD)
            await stub.polled(3)
            return shown, names, fits, invite_posts(stub)
        finally:
            await closed(stub, browser)

    shown, names, fits, posts = asyncio.run(run())
    for words in (COPY["title"], COPY["body"], COPY["how"]):
        assert words in shown
    # two buttons a new user can tell apart, and a quiet way to never be asked (Not now and Skip read as one)
    assert names == ["Teach my voice", "Not now", "Don't ask again"] and fits
    assert posts == [{"action": "seen", "kind": "first"}], "seen once, however often the status is drawn"


@pytest.mark.parametrize("button, action", [("invite-skip", "skip"), ("invite-later", "not_now")])
def test_skip_and_not_now_hide_it_at_once_and_tell_the_mac(button, action):
    async def run():
        stub, browser, page = await opened("first")
        try:
            await until(page, CARD)
            stub.delay = 1.0  # the Mac slow to answer: the card goes on the click, not on the next status
            await page.eval(f"document.getElementById('{button}').click(), true")
            gone_at_once = await page.eval(CARD) == ""
            await stub.posted("/voice/voice-invite", 2)
            stub.delay = 0.0
            await stub.polled(3)
            return gone_at_once, await page.eval(CARD), invite_posts(stub)
        finally:
            await closed(stub, browser)

    gone_at_once, later, posts = asyncio.run(run())
    assert gone_at_once and later == ""
    assert posts[-1] == {"action": action, "kind": "first"}


def test_teach_starts_enrolment_and_opens_the_voice_lock_settings():
    async def run():
        stub, browser, page = await opened("first")
        try:
            await until(page, CARD)
            await page.eval("document.getElementById('invite-teach').click(), true")
            enrol = await stub.posted("/voice/voiceprint", 1)
            await stub.posted("/voice/voice-invite", 2)
            opened_at = await until(page, "document.getElementById('settingssheet').classList.contains('open') && "
                                          "!document.getElementById('voicelock').hidden && !document.getElementById('vl-enrol').hidden")
            return enrol, invite_posts(stub), opened_at, await page.eval(CARD)
        finally:
            await closed(stub, browser)

    enrol, posts, opened_at, card = asyncio.run(run())
    assert enrol[0]["action"] == "enrol" and enrol[0]["device"]
    assert posts[-1] == {"action": "teach", "kind": "first"}
    assert opened_at, "Settings, Voice lock, with the line to read"
    assert card == ""


def test_an_enrolment_the_mac_refuses_says_why_on_the_card_and_answers_nothing():
    async def run():
        stub, browser, page = await opened("first")
        stub.refuse = "Not during a meeting: the room's audio does not reach the lock."
        try:
            await until(page, CARD)
            await page.eval("document.getElementById('invite-teach').click(), true")
            said = await until(page, "document.getElementById('voiceinvite').innerText.includes('Not during a meeting')")
            return said, invite_posts(stub)
        finally:
            await closed(stub, browser)

    said, posts = asyncio.run(run())
    assert said and posts == [{"action": "seen", "kind": "first"}]


def test_the_fallback_is_one_line():
    async def run():
        stub, browser, page = await opened("fallback")
        try:
            shown = await until(page, CARD)
            await stub.posted("/voice/voice-invite", 1)
            return shown, invite_posts(stub)
        finally:
            await closed(stub, browser)

    shown, posts = asyncio.run(run())
    assert COPY["fallback"] in shown and COPY["title"] not in shown and COPY["body"] not in shown
    assert posts == [{"action": "seen", "kind": "fallback"}]


def test_nothing_when_the_mac_offers_nothing():
    """Enrolled, a setup the lock cannot work with, a skip: the Mac sends no invite, and the page says nothing."""
    async def run():
        stub, browser, page = await opened(None)
        try:
            await stub.polled(3)
            return await page.eval(CARD), invite_posts(stub)
        finally:
            await closed(stub, browser)

    assert asyncio.run(run()) == ("", [])
