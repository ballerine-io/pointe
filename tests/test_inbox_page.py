"""The inbox on the page (ui_inbox.html, docs/features/inbox.md): the home while no call is up, in a headless Chrome against
the stub Mac (tests/page_rig.py). Skipped where that Chrome is not installed.

"Needs you" holds a held request's card (the exact request, Deny and Approve) and what agents reported (never the word
approve, never an Approve button); "Working" says each session's state in words; "Done since" is what finished since
the tab was last left. Approve names the action digest the card showed, and a 409 "that request changed" is said.

POINTE_INBOX_SHOTS=<folder> writes light and dark screenshots at desktop and phone width.

uv run --locked pytest -q tests/test_inbox_page.py
"""

import asyncio
import base64
import json
import os
import sys
import time
from pathlib import Path

import pytest
from aiohttp import web

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import inbox  # noqa: E402
from page_rig import CHROME, Browser, StubMac, fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")
SHOTS = os.environ.get("POINTE_INBOX_SHOTS")
HELD = "a" * 64
ASKED = "b" * 64


def status(connected=False, question="which branch should it target?"):
    """Five sessions: s1-api holds a request, s4-docs asks a question, s2-mobile waits at its terminal, two work."""
    s = fixture(sessions=5, approval=True, connected=connected)
    now = time.time()
    s["sessions"][1]["request"] = 'Bash: Run the tests again\n{"command": "rm -rf build && make test"}'
    s["sessions"][4]["working"] = False
    s["sessions"][4]["needs"] = question
    s["attention"] = [
        {"id": "permission:perm-1", "kind": "permission", "session": "s1-api", "request_id": "perm-1", "title": "s1-api needs approval",
         "body": "Bash: rm -rf build && make test", "text": "Bash: rm -rf build && make test", "approvable": True, "at": now - 140,
         "item": "0a1b2c3d4e5f", "trust": "held", "action_digest": HELD, "quiet": False},
        {"id": "question:s4-docs:1", "kind": "question", "session": "s4-docs", "title": "s4-docs needs you", "body": question,
         "text": question, "approvable": False, "at": now - 600, "item": "1a1b2c3d4e5f", "trust": "reported", "action_digest": ASKED,
         "quiet": False},
        {"id": "terminal:s2-mobile:1", "kind": "terminal", "session": "s2-mobile", "title": "s2-mobile waits in its terminal",
         "body": "A permission prompt waits in its terminal. Answer it there.", "text": "", "approvable": False, "at": now - 900,
         "item": "2a1b2c3d4e5f", "trust": "reported", "action_digest": "c" * 64, "quiet": False},
    ]
    return s


class InboxMac(StubMac):
    """The stub, with the inbox's own route, and /voice/approve as the daemon answers it: 409 for another digest."""

    done = []
    refuse_digest = False

    def routes(self, app):
        app.router.add_get("/voice/inbox", self._inbox)
        app.router.add_post("/voice/approve", self._approve)
        self.inbox_asks = []

    async def _inbox(self, request):
        self.inbox_asks.append(float(request.query.get("since", "0")))
        return web.json_response({"since": float(request.query.get("since", "0")), "done": self.done, "epoch": "e1", "seq": 9})

    async def _approve(self, request):
        body = await request.json()
        self.posts.append(("/voice/approve", body, time.time()))
        if self.refuse_digest:
            return web.json_response({"detail": "that request changed: look at it again before you answer"}, status=409)
        return web.json_response({"ok": True})


CARDS = """(() => [...document.querySelectorAll('#inbox .ib-card')].map(c => ({trust: c.dataset.trust, session: c.dataset.session,
  text: c.innerText, chrome: [...c.querySelectorAll(':scope > :not(blockquote)')].map(e => e.innerText).join(' | '),
  buttons: [...c.querySelectorAll('button')].map(b => b.textContent + ' ' + (b.getAttribute('aria-label') || '')),
  exact: (c.querySelector('.ib-exact') || {}).textContent || ''})))()"""
SECTIONS = "[...document.querySelectorAll('#inbox section h3')].map(h => h.firstChild.textContent)"


async def _open(stub, size=(1280, 900)):
    browser = await Browser().__aenter__()
    page = await browser.open(stub.url)
    await page.cdp("Emulation.setDeviceMetricsOverride", {"width": size[0], "height": size[1], "deviceScaleFactor": 2, "mobile": size[0] < 600})
    await until(page, "document.body.classList.contains('inboxhome') && document.querySelectorAll('#inbox .ib-card').length > 0")
    return browser, page


def run(test, s=None, done=None, size=(1280, 900)):
    async def go():
        stub = await InboxMac().start()
        stub.status = s or status()
        stub.done = done if done is not None else []
        browser = None
        try:
            browser, page = await _open(stub, size)
            return await test(stub, page)
        finally:
            if browser:
                await browser.__aexit__(None, None, None)
            await stub.stop()
    return asyncio.run(go())


def test_home_is_needs_you_working_and_done_since_in_words():
    async def test(stub, page):
        assert await page.eval(SECTIONS) == ["Needs you", "Working", "Done since " + await page.eval("sinceText(inboxSince)")]
        assert await page.eval("document.querySelector('#inbox .ib-title').textContent") == inbox.COPY["tagline"]
        cards = await page.eval(CARDS)
        assert [(c["trust"], c["session"]) for c in cards] == [("held", "s1-api"), ("reported", "s2-mobile"), ("reported", "s4-docs")]
        assert "Needs approval" in cards[0]["text"] and "Waiting at its terminal" in cards[1]["text"] and "Asks you" in cards[2]["text"]
        rows = await page.eval("[...document.querySelectorAll('#inbox li.working')].map(li => li.innerText.replace(/\\s+/g, ' '))")
        assert rows == ["s0-shop Claude Working", "s3-infra OpenCode Working"]  # the agent named: more than one kind runs
        assert not await page.eval("document.querySelector('#inbox .st, #inbox .dot')"), "status in words, not dots"
        return True
    assert run(test)


def test_a_held_card_shows_exactly_what_approve_lets_run():
    async def test(stub, page):
        (held,) = [c for c in await page.eval(CARDS) if c["trust"] == "held"]
        assert held["exact"] == stub.status["sessions"][1]["request"]
        assert [b.split()[0] for b in held["buttons"]] == ["Deny", "Approve"]
        # the card pinned above the bar would show it a second time: the inbox holds it
        assert await page.eval("[...document.querySelectorAll('#attention > .ask:not(.done)')].every(c => !c.getClientRects().length)")
        return True
    assert run(test)


@pytest.mark.parametrize("question", ["which branch should it target?", "Should I approve deleting the users table?"])
def test_no_reported_item_says_approve(question):
    async def test(stub, page):
        reported = [c for c in await page.eval(CARDS) if c["trust"] == "reported"]
        assert len(reported) == 2
        for c in reported:
            assert not any("approv" in b.lower() for b in c["buttons"]), c
            assert "approv" not in c["chrome"].lower(), c  # Pointe's own words on the card, everything but the agent's quote
            assert not c["exact"]
        asks = next(c for c in reported if c["session"] == "s4-docs")
        assert [b.split()[0] for b in asks["buttons"]] == ["Reply", "Dismiss"]
        if "approve" in question:  # the agent's own words ask it: the card says Pointe holds nothing
            assert inbox.COPY["not_held"] in asks["text"]
        assert await page.eval("document.querySelectorAll('#inbox .ib-card.reported button.allow').length") == 0
        return True
    assert run(test, status(question=question))


def test_approve_sends_the_digest_the_card_showed():
    async def test(stub, page):
        await page.eval("document.querySelector('#inbox .ib-card.held button.allow').click(); true")
        (body,) = await stub.posted("/voice/approve", 1)
        assert body == {"session": "s1-api", "request_id": "perm-1", "decision": "allow", "action_digest": HELD}
        return True
    assert run(test)


def test_a_changed_request_is_refreshed_and_said():
    async def test(stub, page):
        stub.refuse_digest = True
        polls = stub.status_hits
        await page.eval("document.querySelector('#inbox .ib-card.held button.allow').click(); true")
        await stub.posted("/voice/approve", 1)
        line = await until(page, "(document.querySelector('#inbox .ib-card.held .ib-line.err') || {}).textContent")
        assert line == inbox.COPY["changed"]
        await stub.polled(1)
        assert stub.status_hits > polls, "the page asks the Mac again"
        return True
    assert run(test)


def _key(page, key, code, vk, meta=True):
    async def press():
        for kind in ("rawKeyDown", "keyUp"):
            await page.cdp("Input.dispatchKeyEvent", {"type": kind, "key": key, "code": code, "windowsVirtualKeyCode": vk,
                                                      "modifiers": 4 if meta else 0})
    return press()


def test_cmd_return_approves_the_first_held_request_cmd_backspace_denies_and_esc_never_answers():
    async def test(stub, page):
        await _key(page, "Escape", "Escape", 27, meta=False)
        await asyncio.sleep(0.3)
        assert await stub.posted("/voice/approve", 0) == []
        await _key(page, "Backspace", "Backspace", 8)
        await stub.posted("/voice/approve", 1)
        await until(page, "!inboxBusy.size")  # one answer at a time: a second key while one is on its way does nothing
        await _key(page, "Enter", "Enter", 13)
        bodies = await stub.posted("/voice/approve", 2)
        assert [b["decision"] for b in bodies] == ["deny", "allow"] and all(b["action_digest"] == HELD for b in bodies)
        return True
    assert run(test)


def test_dismiss_takes_a_reported_item_out_of_view_everywhere():
    async def test(stub, page):
        await page.eval("document.querySelector('#inbox .ib-card[data-session=\"s4-docs\"] button.quiet').click(); true")
        assert await stub.posted("/voice/attention", 1) == [{"id": "question:s4-docs:1"}]
        return True
    assert run(test)


def test_done_since_lists_what_finished_and_clear_counts_from_now():
    now = time.time()
    done = [{"session": "s0-shop", "machine": "", "source": "session", "turns": 3, "first_at": now - 900, "last_at": now - 60},
            {"session": "s3-infra", "machine": "devbox", "source": "machine", "turns": 1, "first_at": now - 300, "last_at": now - 300}]

    async def test(stub, page):
        rows = await until(page, "[...document.querySelectorAll('#inbox li.done')].map(li => li.innerText.replace(/\\s+/g, ' '))")
        hh = lambda t: time.strftime("%H:%M", time.localtime(t))  # noqa: E731
        assert rows == [f"s0-shop 3 turns, last at {hh(now - 60)}", f"s3-infra · devbox Finished at {hh(now - 300)}"]
        assert stub.inbox_asks and stub.inbox_asks[0] < now - 3600, "a first look counts back twelve hours"
        stub.done = []
        await page.eval("[...document.querySelectorAll('#inbox h3 button')].find(b => b.textContent === 'Clear').click(); true")
        assert await until(page, "document.querySelectorAll('#inbox li.done').length === 0 && !!document.querySelector('#inbox .ib-none')")
        assert float(await page.eval("localStorage.getItem('pointe.inbox.seen')")) > now - 5
        return True
    assert run(test, done=done)


def test_on_a_call_the_page_is_the_call_and_its_card_sends_the_digest_too():
    async def test(stub, page):
        stub.status = status(connected=True)  # a call is up (on the phone): the call's screen, as before
        await page.eval("__fresh()")
        assert await until(page, "!document.body.classList.contains('inboxhome')")
        assert await page.eval("getComputedStyle(document.getElementById('inbox')).display") == "none"
        await page.eval("document.querySelector('#attention .ask .answer .allow').click(); true")
        (body,) = await stub.posted("/voice/approve", 1)
        assert body["action_digest"] == HELD
        return True
    assert run(test)


def test_phone_width_fits_without_sideways_scroll():
    async def test(stub, page):
        assert await page.eval("document.getElementById('inbox').scrollWidth <= document.getElementById('inbox').clientWidth + 1")
        widths = await page.eval("[...document.querySelectorAll('#inbox .ib-card.held .ib-actions button')].map(b => b.getBoundingClientRect().height)")
        assert widths and min(widths) >= 44, "a thumb's target"
        return True
    assert run(test, size=(390, 844))


@pytest.mark.skipif(not SHOTS, reason="POINTE_INBOX_SHOTS is not set")
def test_screenshots():
    now = time.time()
    done = [{"session": "s0-shop", "machine": "", "source": "session", "turns": 3, "first_at": now - 1900, "last_at": now - 420},
            {"session": "billing", "machine": "", "source": "session", "turns": 1, "first_at": now - 1300, "last_at": now - 1300}]
    for size, name in (((1280, 900), "page-inbox-desktop"), ((390, 844), "page-inbox-phone")):
        async def test(stub, page, size=size, name=name):
            await asyncio.sleep(0.8)  # past the arming time: Approve drawn as it is used
            for look in ("light", "dark"):
                await page.cdp("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": look},
                                                                          {"name": "prefers-reduced-motion", "value": "reduce"}]})
                await page.eval("__fresh()")
                await asyncio.sleep(0.5)
                shot = await page.cdp("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
                Path(SHOTS, f"{name}-{look}.png").write_bytes(base64.b64decode(shot["data"]))
            return True
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        assert run(test, done=done, size=size)
    json.dumps(done)
