"""What the page says when a tap or a typed line does not reach the Mac (ui.html, against the stub Mac in
tests/page_rig.py): Approve after a network drop says it was not sent and works on the next tap, a refusal's reason
stays on the card, and a typed line that was not sent stays in the box with the reason under it. Skipped where that
Chrome is not installed.
"""

import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from aiohttp import web  # noqa: E402
from page_rig import CHROME, Browser, StubMac, fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

LIVE = "call.state = 'live'; call.rtt = 23; render();"
# The next POST to `path` fails as a dropped network does (`drop`), or is answered with `status` and `detail`.
FAIL = """window.__fail = {}; window.__rejections = 0; addEventListener('unhandledrejection', () => window.__rejections++);
  const real = window.fetch;
  window.fetch = async (u, o) => { const f = window.__fail[String(u)];
    if (f && o && o.method === 'POST') { delete window.__fail[String(u)];
      if (f.drop) throw new TypeError('Failed to fetch');
      return new Response(JSON.stringify({detail: f.detail}), {status: f.status, headers: {'content-type': 'application/json'}}); }
    return real(u, o); };"""
CARD = """(() => { const c = document.querySelector('#attention .ask'); const b = c && c.querySelector('button.allow');
  return {card: !!c, text: c ? c.textContent : '', disabled: b ? b.disabled : null, rejections: window.__rejections}; })()"""


async def _page(status):
    stub = await StubMac().start()
    stub.status = status
    browser = Browser()
    await browser.__aenter__()
    page = await browser.open(stub.url)
    await page.eval(f"(async () => {{ {FAIL} {LIVE} await __fresh(); return true; }})()")
    await asyncio.sleep(0.8)
    return stub, browser, page


def test_approve_after_a_network_drop_says_so_and_the_next_tap_is_sent():
    async def run():
        stub, browser, page = await _page(fixture(sessions=3, approval=True, connected=True))
        try:
            await page.eval("window.__fail['/voice/approve'] = {drop: true}; document.querySelector('#attention .ask button.allow').click(); true")
            await asyncio.sleep(1.6)  # two polls: the card is not rebuilt, the line must stay
            dropped = await page.eval(CARD)
            await page.eval("document.querySelector('#attention .ask button.allow').click(); true")
            await asyncio.sleep(0.6)
            sent = [b for p, b, _ in stub.posts if p == "/voice/approve"]
            return dropped, sent
        finally:
            await browser.__aexit__(None, None, None)
            await stub.stop()
    dropped, sent = asyncio.run(run())
    assert dropped["card"] and dropped["disabled"] is False and dropped["rejections"] == 0, dropped
    assert "Not sent" in dropped["text"], dropped
    assert sent == [{"session": "s1-api", "request_id": "perm-1", "decision": "allow"}], sent


def test_a_refused_approve_keeps_the_macs_reason_on_the_card():
    async def run():
        stub, browser, page = await _page(fixture(sessions=3, approval=True, connected=True))
        try:
            await page.eval("window.__fail['/voice/approve'] = {status: 409, detail: 'studio is offline: answer it in its terminal'};"
                            "document.querySelector('#attention .ask button.allow').click(); true")
            await asyncio.sleep(0.3)
            soon = await page.eval(CARD)
            await asyncio.sleep(6)
            later = await page.eval(CARD)
            return soon, later
        finally:
            await browser.__aexit__(None, None, None)
            await stub.stop()
    for got in asyncio.run(run()):
        assert "studio is offline: answer it in its terminal" in got["text"] and got["disabled"] is False, got


TYPED = """(() => ({value: document.getElementById('typed').value, err: document.getElementById('typed-err').textContent,
  rejections: window.__rejections}))()"""


def test_a_typed_line_that_was_not_sent_stays_in_the_box_with_the_reason():
    async def run():
        stub, browser, page = await _page(fixture(sessions=2, talk=2, connected=True))
        out = []
        try:
            for fail in ("{drop: true}", "{status: 503, detail: 'The voice is restarting.'}"):
                await page.eval(f"{{ window.__fail['/voice/say'] = {fail}; const t = document.getElementById('typed'); t.disabled = false;"
                                "t.value = 'check the coupon test'; document.getElementById('compose').requestSubmit(); } true")
                await asyncio.sleep(1.5)
                out.append(await page.eval(TYPED))
            await page.eval("document.getElementById('compose').requestSubmit(); true")
            await asyncio.sleep(0.5)
            out.append(await page.eval(TYPED))
        finally:
            await browser.__aexit__(None, None, None)
            await stub.stop()
        return out, [b for p, b, _ in stub.posts if p == "/voice/say"]
    (dropped, refused, sent), posts = asyncio.run(run())
    # One dropped request: the line is sent again with its id after half a second, and arrives.
    assert dropped["value"] == "" and dropped["err"] == "" and dropped["rejections"] == 0, dropped
    assert refused["value"] == "check the coupon test" and "The voice is restarting." in refused["err"], refused
    assert sent["value"] == "" and sent["err"] == "", sent
    assert [p["text"] for p in posts] == ["check the coupon test"] * 2, posts
    assert posts[0]["client_id"] != posts[1]["client_id"], "typed again after it arrived: a line of its own"


KEY = """(() => { const m = getComputedStyle(document.getElementById('mic')), f = document.getElementById('fixkey').getBoundingClientRect();
  return {state: document.body.dataset.state, micBg: m.backgroundColor, fix: [Math.round(f.width), Math.round(f.height)],
          readbacks: ['#shiftask', '#startask'].map(id => { const e = document.querySelector(id + ' .ask > .need'), cs = e && getComputedStyle(e);
            return cs ? [cs.fontFamily.toLowerCase().includes('mono') || cs.fontFamily.toLowerCase().includes('menlo'), cs.backgroundColor] : null; })}; })()"""


def test_a_refused_key_does_not_look_like_a_live_mic_and_its_fix_is_a_button_and_a_read_back_is_prose():
    status = fixture(sessions=2, talk=2, connected=True)
    status["key_refused"] = {"vendor": "gemini", "ears": True}
    status["shift_pending"] = {"id": "p9", "expires_in": 50, "items": [], "line": "Night shift. docs: update the changelog. Start? Say yes or tap."}
    status["start_pending"] = {"id": "n3", "line": "Claude Code in shop, on studio. Start it? Say yes or tap."}

    async def run():
        stub, browser, page = await _page(status)
        try:
            return await page.eval(KEY), await page.eval("getComputedStyle(document.body).getPropertyValue('--orange').trim()")
        finally:
            await browser.__aexit__(None, None, None)
            await stub.stop()
    got, orange = asyncio.run(run())
    assert got["state"] == "broken", got
    assert got["micBg"] not in ("rgb(255, 90, 1)",), got  # the live orange
    assert got["fix"][1] >= 36, got
    # both read-backs are sentences, alike, as the app's StartCard: no monospace, no code box (QA round 5)
    assert got["readbacks"] == [[False, "rgba(0, 0, 0, 0)"]] * 2, got


class Hanging(StubMac):
    """The stub Mac, whose next status answer (after `hang_next` is set) waits until `release` is set: a Mac whose
    event loop stalled, or a network that holds the request without failing it."""

    hang_next = False

    async def _status(self, request):
        if self.hang_next:
            self.hang_next = False
            self.status_hits += 1
            await self.release.wait()
            return web.json_response(self.status)
        return await super()._status(request)


def test_a_status_poll_that_hangs_is_given_up_and_the_next_one_draws_the_mac_as_it_is():
    """One poll at a time: a request that never came back held every later poll, and the page stayed on its last state
    for as long as the request hung."""
    async def run():
        stub = Hanging()
        stub.release = asyncio.Event()
        await stub.start()
        stub.status = fixture(sessions=2, connected=True)
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await until(page, "document.getElementById('sub').textContent.includes('2 sessions')")
                hits = stub.status_hits
                stub.hang_next = True
                while stub.status_hits == hits:  # the hung request has reached the Mac
                    await asyncio.sleep(0.02)
                stub.status = fixture(sessions=3, connected=True)
                return await until(page, "document.getElementById('sub').textContent.includes('3 sessions')", timeout=12)
        finally:
            stub.release.set()
            await stub.stop()
    assert asyncio.run(run())


CALL = """(() => ({state: call.state, want: wantCall, retry: !!retry, title: document.getElementById('state').textContent,
  why: document.getElementById('connect-why').textContent + ' ' + document.getElementById('problem').textContent}))()"""


async def _dial(answer):
    stub = await StubMac().start()
    stub.status = fixture(sessions=2)
    stub.call_answer = answer
    browser = Browser()
    await browser.__aenter__()
    page = await browser.open(stub.url)
    await page.eval("startCall(); true")
    return stub, browser, page


def test_a_call_the_mac_cannot_start_says_its_reason_and_is_not_dialled_again():
    """The Mac closes a call it cannot start with 4500 and the reason (phone.py). The page went live when the socket
    opened, so the close read as a dropped call: "Reconnecting…", dialled again for ever, the reason never shown."""
    async def run():
        stub, browser, page = await _dial("the ears refused the Soniox key")
        try:
            said = await until(page, f"(c => c.why.includes('the ears refused the Soniox key') && c)({CALL})")
            await stub.polled(4)  # time for a redial, had one been due
            return said, await page.eval(CALL), list(stub.calls)
        finally:
            await browser.__aexit__(None, None, None)
            await stub.stop()
    said, later, calls = asyncio.run(run())
    assert "The call did not connect: the ears refused the Soniox key." in said["why"], said
    assert later["state"] == "off" and not later["want"] and not later["retry"] and "Reconnecting" not in later["title"], later
    assert len(calls) == 1, calls


def test_the_call_is_live_when_the_mac_answers_not_when_the_socket_opens():
    async def run():
        stub, browser, page = await _dial(None)  # the socket opens; the Mac has not answered yet
        try:
            while not stub.calls:
                await asyncio.sleep(0.02)
            await stub.polled(2)
            waiting = await page.eval(CALL)
            await stub.call_ws.send_str('{"type": "call", "resume": "call-1", "resumed": false, "codec": "pcm16", "grace": 30}')
            live = await until(page, f"(c => c.state === 'live' && c)({CALL})")
            return waiting, live
        finally:
            await browser.__aexit__(None, None, None)
            await stub.stop()
    waiting, live = asyncio.run(run())
    assert waiting["state"] == "connecting" and waiting["title"].startswith("Connecting to"), waiting
    assert live["want"], live


def test_a_dial_the_mac_never_answers_ends_after_15_s_and_says_so():
    """"Connecting…" had no end: a Mac that took the socket and never answered left the page dialling for ever."""
    async def run():
        stub, browser, page = await _dial(None)
        try:
            said = await until(page, f"(c => c.state === 'off' && c)({CALL})", timeout=25)
            await stub.polled(3)
            return said, list(stub.calls)
        finally:
            await browser.__aexit__(None, None, None)
            await stub.stop()
    said, calls = asyncio.run(run())
    assert "The call did not connect: Pointe did not answer in 15 s." in said["why"] and not said["want"], said
    assert len(calls) == 1, calls


SOUND = "document.getElementById('problem').textContent"


def test_sound_the_browser_stopped_during_a_call_is_said_and_a_tap_starts_it_again():
    """An AudioContext the browser suspends or interrupts (another app took the audio, a phone call on iOS) left the
    call looking live with no sound either way."""
    async def run():
        stub, browser, page = await _dial("call")
        try:
            await until(page, "call.state === 'live' && call.ctx.state === 'running'")
            await page.eval("call.ctx.resume = () => Promise.resolve(); call.ctx.suspend(); true")  # it stays stopped
            stopped = await until(page, f"(t => t.includes('stopped the call') && t)({SOUND})")
            await page.eval("delete call.ctx.resume; true")
            await page.cdp("Input.dispatchMouseEvent", {"type": "mousePressed", "x": 5, "y": 300, "button": "left", "clickCount": 1})
            await page.cdp("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": 5, "y": 300, "button": "left", "clickCount": 1})
            back = await until(page, f"call.ctx.state === 'running' && !{SOUND}.includes('stopped the call') && 'running'")
            return stopped, back
        finally:
            await browser.__aexit__(None, None, None)
            await stub.stop()
    stopped, back = asyncio.run(run())
    assert stopped == "The browser stopped the call's sound: tap or click the page to start it again.", stopped
    assert back == "running"


def test_a_redial_the_mac_refuses_stops_and_says_its_reason():
    """A live call whose link dropped is dialled again; the Mac, restarted meanwhile with no usable key, closes the redial
    with 4500 and the reason. A redial met that close as one more drop: "Reconnecting…" for ever, the reason never shown.
    A first dial's 4500 reads the same as any failed first dial, so only a redial tells the two apart."""
    async def run():
        stub, browser, page = await _dial("call")
        try:
            await until(page, "call.state === 'live'")
            stub.call_answer = "Gemini refused the key: Fix the key (pointe key gemini)"
            lost = stub.call_ws
            await lost.close(code=1011)  # the link drops; the page dials again
            said = await until(page, f"(c => c.state === 'off' && !c.want && c)({CALL})", timeout=15)
            dials = len(stub.calls)
            await stub.polled(4)  # time for another redial, had one been due
            return said, dials, list(stub.calls)
        finally:
            await browser.__aexit__(None, None, None)
            await stub.stop()
    said, dials, calls = asyncio.run(run())
    assert "The call did not connect: Gemini refused the key: Fix the key (pointe key gemini)." in said["why"], said
    assert not said["retry"] and "Reconnecting" not in said["title"], said
    assert dials == 2 and len(calls) == 2, calls


class Unreachable(StubMac):
    """The stub Mac, whose call socket refuses every dial once `down` is set: a Mac that went away mid-call."""

    down = False

    async def _call(self, request):
        if self.down:
            self.calls.append(request.query_string)
            return web.Response(status=503)
        return await super()._call(request)


GAVE_UP = """(() => ({state: call.state, want: wantCall, retry: !!retry, mic: !!call.stream && window.__track.readyState,
  why: document.getElementById('connect-why').textContent + ' ' + document.getElementById('problem').textContent,
  box: document.getElementById('typed').disabled, send: document.getElementById('typed-send').disabled}))()"""


def test_a_link_that_stays_down_ends_the_call_stops_the_microphone_and_says_so():
    """The apps give a dropped call up (the iPhone after 2 minutes, the Mac's own loopback after 30 s); the page kept
    "Reconnecting… attempt N" for ever with the microphone open, and its type box took lines no call would answer."""
    async def run():
        stub = await Unreachable().start()
        stub.status = fixture(sessions=2, connected=True)  # the Mac holds the call meanwhile: its status says connected
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.eval("LINK_GIVE_UP.here = 3; startCall(); true")  # the 30 s, shortened for the test
                await until(page, "call.state === 'live'")
                await page.eval("window.__track = call.stream.getAudioTracks()[0]; true")
                stub.down = True
                await stub.call_ws.close(code=1011)
                redialling = await until(page, f"(c => c.want && c.state !== 'live' && c)({GAVE_UP})")
                gave_up = await until(page, f"(c => !c.want && c)({GAVE_UP})", timeout=20)
                gave_up["track"] = await page.eval("window.__track.readyState")
                dials = len(stub.calls)
                await stub.polled(4)
                return redialling, gave_up, dials, len(stub.calls)
        finally:
            await stub.stop()
    redialling, gave_up, dials, later = asyncio.run(run())
    # nothing typed goes to a call this page is not on; the box keeps its words and the focus
    assert redialling["send"] and not redialling["box"], redialling
    assert "Pointe on this Mac did not come back in 30 seconds, so the call ended and the microphone is off. " \
           "Press Connect to call again." in gave_up["why"], gave_up
    assert gave_up["state"] == "off" and not gave_up["retry"] and not gave_up["mic"] and gave_up["track"] == "ended", gave_up
    assert later == dials, (dials, later)


def test_send_is_off_in_the_same_draw_that_says_the_link_dropped():
    """The state line and the type bar change together when this page's own link drops: Send off while the call is
    dialled again, not at the next status. Read inside showState, so a later poll cannot do the work for it."""
    async def run():
        stub = await Unreachable().start()
        stub.status = fixture(sessions=2, connected=True)
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.eval("startCall(); true")
                await until(page, "call.state === 'live'")
                assert not await page.eval("document.getElementById('typed-send').disabled"), "Send is on during the call"
                await page.eval("""(() => { const drawn = showState; window.__first = null;
                  showState = function () { drawn(); if (!window.__first && wantCall && call.state !== 'live')
                    window.__first = {state: call.state, send: document.getElementById('typed-send').disabled}; };
                  return true; })()""")
                stub.down = True
                await stub.call_ws.close(code=1011)
                return await until(page, "window.__first")
        finally:
            await stub.stop()
    first = asyncio.run(run())
    assert first["send"], first


def test_the_give_up_lines_are_the_apps():
    page = (Path(__file__).resolve().parents[1] / "pointe" / "ui.html").read_text()
    for line in ("The connection did not come back in 2 minutes, so the call ended. Tap Connect to call again.",
                 "Pointe on this Mac did not come back in 30 seconds, so the call ended and the microphone is off. "
                 "Press Connect to call again."):
        assert line in page, line
    assert "LINK_GIVE_UP = {here: 30, away: 120}" in page


SILENT = """(() => { const dst = call.ctx.createMediaStreamDestination();  // a source that delivers only zeros
  call.source.disconnect(); call.source = call.ctx.createMediaStreamSource(dst.stream); call.source.connect(call.capture); return true; })()"""
LOUD = """(() => { call.source.disconnect(); call.source = call.ctx.createMediaStreamSource(call.stream); call.source.connect(call.capture);
  return true; })()"""
PROBLEM = "document.getElementById('problem').textContent"


def test_a_microphone_that_gives_only_silence_is_said_in_always_on_and_the_line_goes_with_sound():
    """The apps say a microphone whose every sample is silence (the wrong input, its volume at 0); the page, where most
    first calls start in Always on, said nothing and showed Listening to a dead microphone."""
    async def run():
        stub, browser, page = await _dial("call")
        try:
            await until(page, "call.state === 'live'")
            await page.eval("MIC_FLAT.secs = 1; true")  # the 5 s, shortened for the test
            await page.eval(SILENT)
            said = await until(page, f"(t => t.includes('only silence') && t)({PROBLEM})")
            await page.eval(LOUD)  # the fake device's beeps
            gone = await until(page, f"!{PROBLEM}.includes('only silence')")
            return said, gone
        finally:
            await browser.__aexit__(None, None, None)
            await stub.stop()
    said, gone = asyncio.run(run())
    assert said.startswith("The microphone gives only silence") and said.endswith("Check the input and its volume."), said
    assert gone


def test_silence_between_presses_in_push_to_talk_is_not_a_silent_microphone():
    async def run():
        stub, browser, page = await _dial("call")
        stub.status["ptt"]["mode"] = "ptt"
        try:
            await until(page, "call.state === 'live' && pttMode()")
            await page.eval("MIC_FLAT.secs = 1; true")
            await page.eval(SILENT)
            await stub.polled(3)  # well past the shortened wait
            return await page.eval(PROBLEM)
        finally:
            await browser.__aexit__(None, None, None)
            await stub.stop()
    assert "only silence" not in asyncio.run(run())


ONCE = """(() => { const seen = e => !!e && !e.hidden && !e.classList.contains('vacant') && e.getClientRects().length > 0
    && getComputedStyle(e).visibility !== 'hidden';
  const why = document.getElementById('connect-why'), problem = document.getElementById('problem');
  return {stage: seen(why) ? why.textContent : '', bar: seen(problem) ? problem.textContent : '',
          buttons: [document.getElementById('connectbtn'), document.getElementById('topconnect')].filter(seen).map(b => b.textContent.trim())}; })()"""


@pytest.mark.parametrize("width", [390, 1440])
def test_a_mac_that_stops_answering_is_said_once_with_one_button(width):
    """"Pointe is not answering": the long line stood under the top bar's title and again under the stage's, and Try
    again was in both; at 390 px the top bar grew to five lines and pushed the page down."""
    async def run():
        stub = await StubMac().start()
        stub.status = fixture(sessions=3)
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 844 if width < 500 else 900,
                                                                       "deviceScaleFactor": 1, "mobile": False})
                await until(page, "!!status")
                await page.eval("window.fetch = () => Promise.reject(new TypeError('Failed to fetch')); true")
                await until(page, "fails >= 3 && document.getElementById('connect-why').textContent.includes('not running')", timeout=20)
                await until(page, "document.getElementById('connectbtn-label').textContent === 'Try again'")
                return await page.eval(ONCE)
        finally:
            await stub.stop()
    got = asyncio.run(run())
    assert got["stage"].startswith("Pointe on this Mac is not running.") and got["bar"] == "", got
    assert got["buttons"] == ["Try again"], got


class RefusingMac(StubMac):
    """The stub Mac, refusing this page's key at once (403) once `refusing` is set, while its other answers stall."""

    refusing = False

    async def _status(self, request):
        if not self.refusing:
            return await super()._status(request)
        self.status_hits += 1
        return web.json_response({"detail": "not paired"}, status=403)


@pytest.mark.parametrize("mac", [StubMac, RefusingMac], ids=["stalled", "refused"])
def test_a_mac_with_no_status_is_drawn_without_waiting_for_its_lists(mac):
    """The first draw waits for the home's lists only once there is a status, so a home: with every request stalled,
    the page left its waiting state after the status gave up (4 s) and then the lists' wait (4 s more); a refused key
    stayed on "Connecting to Pointe…" while the lists hung. Timed from the page's own first status request."""
    drawn_at = """window.__statusAt = null;
      const real = window.fetch; window.fetch = (u, o) => {
        if (window.__statusAt == null && String(u).startsWith('/voice/status')) window.__statusAt = performance.now();
        return real(u, o); };
      new MutationObserver(() => { const b = document.body;
        if (b && window.__drawnAt == null && b.dataset.seen && !b.classList.contains('waiting')) window.__drawnAt = performance.now();
        if (b && b.classList.contains('waiting')) b.dataset.seen = '1'; })
        .observe(document, {attributes: true, childList: true, subtree: true, attributeFilter: ['class']});"""

    async def run():
        stub = await mac().start()
        stub.status = fixture(sessions=2)
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Page.addScriptToEvaluateOnNewDocument", {"source": drawn_at})
                stub.delay = 30  # every answer stalls from here; the page itself is served at once
                stub.refusing = True
                await page.cdp("Page.navigate", {"url": stub.url})
                return await until(page, "window.__drawnAt != null && [fails, denied, Math.round(window.__drawnAt - window.__statusAt)]",
                                   timeout=15)
        finally:
            await stub.stop()
    fails, denied, ms = asyncio.run(run())
    if mac is RefusingMac:
        assert denied and ms < 2000, (denied, ms)  # drawn as refused at once, not after the lists' 4 s
    else:
        assert fails >= 1 and ms < 6000, (fails, ms)  # the status's own 4 s, not 4 s more for the lists
