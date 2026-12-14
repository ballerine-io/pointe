"""A request's Deny and Approve take a tap 0.7 s after they are on screen, live, and where they are; never sooner, and
not later for being drawn again. On the call screen's card and on the home's. In a headless Chrome against the stub Mac
(tests/page_rig.py); skipped where that Chrome is not installed."""

import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

CARD = {True: "#attention .ask", False: "#inbox .ib-card.held"}
ROW = {True: "#attention .ask:not(.done) .answer button", False: "#inbox .ib-card.held .ib-actions button:is(.deny, .allow)"}
PLACES = pytest.mark.parametrize("on_a_call", [True, False], ids=["call", "home"])
LOW, HIGH = 650, 1400  # the wait, and how late a busy runner may draw its end


def _status(on_a_call, **row):
    s = fixture(sessions=3, approval=True, connected=on_a_call)
    s["sessions"][1].update(row)
    s["attention"][0].update(kind="permission", session=s["sessions"][1]["name"], request_id="perm-1", action_digest="a" * 64)
    return s


def _run(act, on_a_call, **row):
    async def run():
        stub = await StubMac().start()
        stub.status = _status(on_a_call, **row)
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await until(page, f"!!document.querySelector('{CARD[on_a_call]}')")
                return await act(page, stub)
        finally:
            await stub.stop()
    return asyncio.run(run())


async def _watch(page, on_a_call, redraws=()):
    """Follows the row's buttons from now: __live[i] is when button i took a tap, in ms from when the row came."""
    await page.eval("""((sel, redraws) => {
      window.__live = {}; window.__first = null; let at = 0;
      const again = () => { attentionShown = ''; inboxShown = ''; render(); };
      const look = () => { const row = [...document.querySelectorAll(sel)]; if (!row.length) return;
        if (!at) { at = performance.now(); window.__first = row.map(b => b.disabled); redraws.forEach(ms => setTimeout(again, ms)); }
        row.forEach((b, i) => { if (!b.disabled && !(i in __live)) __live[i] = Math.round(performance.now() - at); }); };
      new MutationObserver(look).observe(document.body, {childList: true, subtree: true, attributes: true, attributeFilter: ['disabled']});
      look(); return true; })(%r, %s)""" % (ROW[on_a_call], list(redraws)))


async def _waits(page):
    await until(page, "Object.keys(window.__live).length >= 2")
    return await page.eval("window.__first"), sorted((await page.eval("window.__live")).values())


def _in_time(got):
    first, live = got
    assert first == [True, True], first
    assert all(LOW <= ms <= HIGH for ms in live), live


@PLACES
def test_a_request_the_page_opens_on(on_a_call):
    async def act(page, stub):
        return await page.eval("""new Promise(done => { const at = performance.now(), t = setInterval(() => {
            const row = [...document.querySelectorAll(%r)]; if (row.length && row.every(b => !b.disabled)) { clearInterval(t); done(performance.now()); }
            }, 10); })""" % ROW[on_a_call])

    assert _run(act, on_a_call) >= LOW  # since the page began, so no sooner than that after it drew the card


@PLACES
@pytest.mark.parametrize("redraws", [(), (100, 250, 400, 550)], ids=["once", "drawn-again"])
def test_a_request_that_becomes_yours_to_answer(on_a_call, redraws):
    async def act(page, stub):
        await _watch(page, on_a_call, redraws)
        stub.status["sessions"][1]["can_answer"] = True
        return await _waits(page)

    _in_time(_run(act, on_a_call, can_answer=False))


@PLACES
def test_a_request_whose_machine_comes_back(on_a_call):
    async def act(page, stub):
        await until(page, f"[...document.querySelectorAll('{ROW[on_a_call]}')].filter(b => !b.disabled).length === 2")
        stub.status["sessions"][1]["online"] = False
        await until(page, f"!document.querySelector('{ROW[on_a_call]}')")
        await _watch(page, on_a_call, (200, 450))
        stub.status["sessions"][1]["online"] = True
        return await _waits(page)

    _in_time(_run(act, on_a_call))


@PLACES
def test_another_request_in_its_place(on_a_call):
    async def act(page, stub):
        await until(page, f"[...document.querySelectorAll('{ROW[on_a_call]}')].filter(b => !b.disabled).length === 2")
        await page.eval("window.__was = %r; true" % ROW[on_a_call])
        stub.status["sessions"][1].update(request_id="perm-9", request="Bash(make deploy)")
        stub.status["attention"][0].update(request_id="perm-9", action_digest="b" * 64)
        await until(page, f"document.querySelector('{CARD[on_a_call]}').textContent.includes('make deploy')")
        held = await page.eval(f"[...document.querySelectorAll('{ROW[on_a_call]}')].map(b => b.disabled)")
        for _ in range(3):
            await page.eval("attentionShown = ''; inboxShown = ''; render(); true")
            held += await page.eval(f"[...document.querySelectorAll('{ROW[on_a_call]}')].map(b => b.disabled)")
        await until(page, f"[...document.querySelectorAll('{ROW[on_a_call]}')].every(b => !b.disabled)", 3)
        return held

    assert all(_run(act, on_a_call))


@PLACES
def test_a_card_that_moves(on_a_call):
    """What is above or under it came or went: its buttons stand where something else was."""
    async def act(page, stub):
        ready = f"[...document.querySelectorAll('{ROW[on_a_call]}')].every(b => !b.disabled)"
        await until(page, ready)
        rows = stub.status["sessions"]
        if on_a_call:
            rows[0]["approving_again"] = [{"id": "v1", "uses": 0, "what": "make test", "text": "make test"}]
            await until(page, "document.querySelectorAll('#attention > *').length > 1")
        else:  # an older request, above it
            rows[0].update(waiting=True, request_id="perm-0", request="Bash(ls)", voice_can_approve=True, working=False)
            stub.status["attention"].insert(0, {**stub.status["attention"][0], "id": "perm-0", "session": rows[0]["name"], "request_id": "perm-0", "at": 1.0})
            await until(page, "document.querySelectorAll('#inbox .ib-card.held').length > 1")
        held = await page.eval(f"[...document.querySelectorAll('{ROW[on_a_call]}')].map(b => b.disabled)")
        await until(page, ready, 3)
        return held

    assert all(_run(act, on_a_call))


@PLACES
def test_a_tap_on_a_card_that_has_just_moved(on_a_call):
    """Moved with nothing drawn: the tap itself sees it."""
    async def act(page, stub):
        await until(page, f"[...document.querySelectorAll('{ROW[on_a_call]}')].every(b => !b.disabled)")
        await page.eval(f"(() => {{ const c = document.querySelector('{CARD[on_a_call]}'); c.style.position = 'relative'; c.style.top = '-60px'; return true; }})()")
        x, y = await page.eval(f"(() => {{ const r = document.querySelector('{ROW[on_a_call]}.allow').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()")

        async def tap():
            for kind in ("mousePressed", "mouseReleased"):
                await page.cdp("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1})
        await tap()
        await asyncio.sleep(0.2)
        early = [p for p, _, _ in stub.posts if p == "/voice/approve"]
        await asyncio.sleep(1.0)
        await tap()
        return early, len(await stub.posted("/voice/approve", 1))

    assert _run(act, on_a_call) == ([], 1)


@PLACES
def test_a_tab_come_back_to(on_a_call):
    async def act(page, stub):
        ready = f"[...document.querySelectorAll('{ROW[on_a_call]}')].every(b => !b.disabled)"
        await until(page, ready)
        await page.eval("""(() => { window.__hidden = true; Object.defineProperty(document, 'hidden', {get: () => __hidden, configurable: true});
            document.dispatchEvent(new Event('visibilitychange')); window.__hidden = false; document.dispatchEvent(new Event('visibilitychange')); return true; })()""")
        held = await page.eval(f"[...document.querySelectorAll('{ROW[on_a_call]}')].map(b => b.disabled)")
        await until(page, ready, 3)
        return held

    assert _run(act, on_a_call) == [True, True]


@PLACES
def test_a_card_that_stays_put_stays_live(on_a_call):
    async def act(page, stub):
        await until(page, f"[...document.querySelectorAll('{ROW[on_a_call]}')].every(b => !b.disabled)")
        for _ in range(4):
            await page.eval("attentionShown = ''; inboxShown = ''; render(); true")
            if await page.eval(f"[...document.querySelectorAll('{ROW[on_a_call]}')].some(b => b.disabled)"):
                return False
        return True

    assert _run(act, on_a_call)


@PLACES
def test_the_button_in_focus_keeps_it_through_the_wait(on_a_call):
    async def act(page, stub):
        await until(page, f"[...document.querySelectorAll('{ROW[on_a_call]}')].every(b => !b.disabled)")
        await page.eval(f"document.querySelector('{ROW[on_a_call]}').focus(); true")
        await page.eval(f"document.querySelector('{CARD[on_a_call]}').style.marginTop = '-50px'; render(); true")
        await page.eval(f"document.querySelector('{CARD[on_a_call]}').style.cssText = 'position: relative; top: -50px'; render(); true")
        assert await page.eval(f"document.querySelector('{ROW[on_a_call]}').disabled")
        await until(page, f"!document.querySelector('{ROW[on_a_call]}').disabled", 3)
        return await page.eval(f"document.activeElement === document.querySelector('{ROW[on_a_call]}')")

    assert _run(act, on_a_call)
