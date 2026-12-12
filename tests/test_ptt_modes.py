"""Push to talk, held or tapped (docs/design/push-to-talk-modes.md). Offline.

Parity: the page and the iPhone app offer the same two styles with the same words, from the sources. The page's logic runs
in a headless Chrome against the stub Mac (tests/page_rig.py) with the microphone set to push to talk and the call marked
live (no socket: the control message is skipped, the model is the same); skipped where that Chrome is not installed.

uv run --locked pytest -q tests/test_ptt_modes.py
"""

import asyncio
import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, ROOT, Browser, StubMac, fixture, until  # noqa: E402

PAGE = (ROOT / "pointe" / "ui.html").read_text()
SWIFT = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "PushToTalk.swift").read_text()
needs_chrome = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

STYLES = {"hold": "Hold to talk", "tap": "Tap to talk"}


# ---------- parity, from the sources ----------

def test_both_surfaces_offer_the_same_two_styles_with_the_same_words():
    select = re.search(r'<select id="pref-style">(.*?)</select>', PAGE, re.S).group(1)
    assert dict(re.findall(r'<option value="(\w+)">([^<]+)</option>', select)) == STYLES
    assert re.search(r"const PTT_STYLES = \{hold: 'Hold to talk', tap: 'Tap to talk'\};", PAGE)
    assert re.search(r"enum TalkStyle: String, CaseIterable \{\s*case hold, tap", SWIFT)
    assert 'self == .tap ? "Tap to talk" : "Hold to talk"' in SWIFT


def test_the_lines_are_the_same_on_both_surfaces():
    for line in ("Talking · tap to send", "Hold to talk · or choose Tap to talk in Settings", "Talk closed: no audio reached the Mac"):
        assert line in PAGE and line in SWIFT, line
    assert "'Sent'" in PAGE and 'sentLine = "Sent"' in SWIFT
    assert "Talk closed after 90 s: ${pttTap() ? 'tap' : 'press'} again" in PAGE
    assert 'Talk closed after 90 s: \\(style == .tap ? "tap" : "press") again' in SWIFT
    assert "PTT_SHORT_MS = 250" in PAGE and "shortPress: TimeInterval = 0.25" in SWIFT


def test_the_choice_is_kept_per_device_and_defaults_to_hold():
    assert "localStorage.getItem('pointe.pttStyle')" in PAGE and "localStorage.setItem('pointe.pttStyle', style)" in PAGE
    assert re.search(r"style: PTT_STYLES\[localStorage\.getItem\('pointe\.pttStyle'\)\] \? .* : 'hold'", PAGE)
    assert 'static let key = "talkStyle"' in SWIFT and "?? .hold" in SWIFT
    assert "Settings → Microphone → Talk button" in SWIFT


def test_the_daemon_is_not_involved():
    """One daemon setting, "microphone"; the style never reaches it."""
    sys.path.insert(0, str(ROOT))
    from pointe import prefs
    assert "microphone" in prefs.SCHEMA and not [k for k in prefs.SCHEMA if "style" in k or "tap" in k]
    assert "pttStyle" not in (ROOT / "pointe" / "daemon.py").read_text()


# ---------- the page's logic ----------

LIVE_PTT = "(() => { call.state = 'live'; status.ptt.mode = 'ptt'; pttFollow(status); showState(); return true; })()"
STATE = "document.getElementById('state').textContent"
RING = "(() => { const r = document.getElementById('mic').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()"


async def _page(style: str):
    status = fixture(connected=True)
    status["ptt"]["mode"] = "ptt"
    stub = await StubMac().start()
    stub.status = status
    browser = Browser()
    await browser.__aenter__()
    page = await browser.open(stub.url)
    await page.eval(f"localStorage.setItem('pointe.pttStyle', '{style}'); true")
    await page.cdp("Page.reload")
    await page.wait_for_page()
    await page.cdp("Emulation.setFocusEmulationEnabled", {"enabled": True})
    await page.eval(LIVE_PTT)
    return stub, browser, page


async def _close(stub, browser):
    await browser.__aexit__(None, None, None)
    await stub.stop()


async def mouse(page, kind: str):
    x, y = await page.eval(RING)
    await page.cdp("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1})


async def key(page, kind: str, code: str = "Space", key_: str = " ", vk: int = 32):
    await page.cdp("Input.dispatchKeyEvent", {"type": kind, "key": key_, "code": code, "windowsVirtualKeyCode": vk})


@needs_chrome
def test_tap_to_talk_opens_on_one_press_and_sends_on_the_next_with_the_ring_and_the_key():
    async def run():
        stub, browser, page = await _page("tap")
        try:
            out = {"idle": await page.eval(STATE), "label": await page.eval("$('mic').getAttribute('aria-label')"),
                   "hint": await page.eval("$('keyhint').textContent"), "dock": await page.eval("$('micmode-ptt').textContent")}
            await mouse(page, "mousePressed")
            out["after_down"] = (await page.eval("pttOpen()"), await page.eval(STATE))
            await mouse(page, "mouseReleased")
            await asyncio.sleep(0.3)
            out["after_up"] = (await page.eval("pttOpen()"), await page.eval(STATE))  # still open: the lift is nothing
            await mouse(page, "mousePressed")
            out["second_down"] = (await page.eval("pttOpen()"), await page.eval(STATE))
            await mouse(page, "mouseReleased")
            await asyncio.sleep(0.8)
            out["settled"] = await page.eval(STATE)
            await key(page, "keyDown")
            out["key_down"] = await page.eval("pttOpen()")
            await key(page, "keyUp")
            await asyncio.sleep(0.1)
            out["key_up"] = await page.eval("pttOpen()")
            await key(page, "keyDown")
            await key(page, "keyUp")
            out["key_again"] = await page.eval("pttOpen()")
            out["muted"] = await page.eval("muted")
            return out
        finally:
            await _close(stub, browser)

    out = asyncio.run(run())
    assert out["idle"] == "Tap to talk" and out["label"] == "Tap to talk" and out["dock"] == "Tap to talk"
    assert out["hint"] == "Tap Space to talk, again to send · Caps Lock toggles"
    assert out["after_down"] == (True, "Talking · tap to send")
    assert out["after_up"] == (True, "Talking · tap to send")
    assert out["second_down"] == (False, "Sent")
    assert out["settled"] == "Tap to talk"
    assert out["key_down"] is True and out["key_up"] is True and out["key_again"] is False
    assert out["muted"] is False


@needs_chrome
def test_hold_to_talk_opens_at_the_press_and_a_tap_points_at_tap_to_talk():
    async def run():
        stub, browser, page = await _page("hold")
        try:
            out = {"idle": await page.eval(STATE), "hint": await page.eval("$('keyhint').textContent")}
            await mouse(page, "mousePressed")
            out["down"] = (await page.eval("pttOpen()"), await page.eval(STATE))
            await asyncio.sleep(0.4)
            await mouse(page, "mouseReleased")
            out["up"] = (await page.eval("pttOpen()"), await page.eval(STATE))
            await asyncio.sleep(0.8)
            out["settled"] = await page.eval(STATE)
            await mouse(page, "mousePressed")
            await mouse(page, "mouseReleased")
            out["tap"] = (await page.eval("pttOpen()"), await page.eval(STATE))
            await asyncio.sleep(2.2)
            out["tap_settled"] = await page.eval(STATE)
            await key(page, "keyDown")
            out["key_down"] = await page.eval("pttOpen()")
            await key(page, "keyUp")
            out["key_up"] = await page.eval("pttOpen()")
            return out
        finally:
            await _close(stub, browser)

    out = asyncio.run(run())
    assert out["idle"] == "Hold to talk" and out["hint"] == "Hold Space to talk · Caps Lock toggles"
    assert out["down"] == (True, "Talking")
    assert out["up"] == (False, "Sent")
    assert out["settled"] == "Hold to talk"
    assert out["tap"] == (False, "Hold to talk · or choose Tap to talk in Settings")
    assert out["tap_settled"] == "Hold to talk"
    assert out["key_down"] is True and out["key_up"] is False


@needs_chrome
def test_settings_shows_the_choice_and_saves_it_for_this_browser():
    async def run():
        stub, browser, page = await _page("hold")
        try:
            await page.eval("openSettings()")
            shown = await page.eval("$('pref-style').value")
            await page.eval("$('pref-style').value = 'tap'; saveSettings()")
            await asyncio.sleep(0.8)
            saved = (await page.eval("ptt.style"), await page.eval("localStorage.getItem('pointe.pttStyle')"), await page.eval(STATE))
            posted = [b for p, b, _ in stub.posts if p == "/voice/prefs"]
            return shown, saved, posted
        finally:
            await _close(stub, browser)

    shown, saved, posted = asyncio.run(run())
    assert shown == "hold"
    assert saved == ("tap", "tap", "Tap to talk")
    assert posted and all("style" not in k and "tap" not in str(v) for b in posted for k, v in b.items())  # the daemon is not told


# ---------- media keys: an AirPods press toggles, the system's own play/pause does not ----------

# The page's media-session handlers, kept so the test can fire them as Chrome would.
CAPTURE_MEDIA = """(() => { window.__media = {}; const set = navigator.mediaSession.setActionHandler.bind(navigator.mediaSession);
  navigator.mediaSession.setActionHandler = (a, h) => { window.__media[a] = h; return set(a, h); }; })()"""
WATCH_OPEN = "(() => { window.__opened = 0; setInterval(() => { if (pttOpen()) window.__opened++; }, 5); return true; })()"
# As seen from a headless Chrome on a Mac (tests/e2e/page_ptt.py, a failed run): bursts of pause right after the call
# connected and when the greeting began, each toggling the gate.
BURSTS = {"on connect": [0, 47, 87, 466], "at the greeting": [0, 105, 112, 475]}


async def _media_page(mode: str):
    status = fixture(connected=True)
    status["ptt"]["mode"] = mode
    stub = await StubMac().start()
    stub.status = status
    browser = Browser()
    await browser.__aenter__()
    page = await browser.open(stub.url)
    await page.cdp("Page.addScriptToEvaluateOnNewDocument", {"source": CAPTURE_MEDIA})
    await page.eval("localStorage.setItem('pointe.pttStyle', 'hold'); true")
    await page.cdp("Page.reload")
    await page.wait_for_page()
    await page.eval(f"(() => {{ call.state = 'live'; status.ptt.mode = '{mode}'; pttFollow(status); showState(); return true; }})()")
    return stub, browser, page


async def _fire(page, action: str, at_ms: list[int]):
    for i, t in enumerate(at_ms):
        await asyncio.sleep((t - (at_ms[i - 1] if i else 0)) / 1000)
        await page.eval(f"window.__media['{action}']({{action: '{action}'}}); true")


@needs_chrome
def test_a_lone_media_key_press_toggles_talking_and_the_system_s_bursts_never_open_the_gate():
    async def run():
        stub, browser, page = await _media_page("ptt")
        out = {}
        try:
            assert await page.eval("Object.keys(window.__media).sort().join(',')") == "nexttrack,pause,play,previoustrack,stop,togglemicrophone"
            await page.eval(WATCH_OPEN)
            await page.eval("media.quietUntil = 0; true")  # the call has been up a while
            await _fire(page, "pause", [0])
            out["at_once"] = await page.eval("pttOpen()")  # waits a moment, to see that it is a press
            await asyncio.sleep(0.45)
            out["press"] = await page.eval("pttOpen()")
            await asyncio.sleep(1.7)
            await _fire(page, "play", [0])
            await asyncio.sleep(0.45)
            out["press_again"] = await page.eval("pttOpen()")
            for name, burst in BURSTS.items():
                await asyncio.sleep(2)
                await page.eval("window.__opened = 0; true")
                await _fire(page, "pause", burst)
                await asyncio.sleep(0.6)
                out[name] = (await page.eval("window.__opened"), await page.eval("pttOpen()"))
            await asyncio.sleep(2)
            await page.eval("mediaQuiet(); window.__opened = 0; true")  # as the call connecting does (ws.onopen)
            await _fire(page, "pause", [200])
            await asyncio.sleep(0.5)
            out["after connect"] = await page.eval("window.__opened")
            await asyncio.sleep(2)
            await page.eval("navigator.mediaDevices.dispatchEvent(new Event('devicechange')); window.__opened = 0; true")
            await _fire(page, "pause", [100])  # an AirPod came out: the route changed
            await asyncio.sleep(0.5)
            out["after a route change"] = await page.eval("window.__opened")
            await asyncio.sleep(2)
            await _fire(page, "pause", [0])
            await asyncio.sleep(0.45)
            out["still a press"] = await page.eval("pttOpen()")
            return out
        finally:
            await _close(stub, browser)

    out = asyncio.run(run())
    assert out["at_once"] is False and out["press"] is True and out["press_again"] is False
    for name in BURSTS:
        assert out[name] == (0, False), name
    assert out["after connect"] == 0 and out["after a route change"] == 0
    assert out["still a press"] is True


@needs_chrome
def test_always_on_a_lone_media_key_mutes_and_a_burst_does_not():
    async def run():
        stub, browser, page = await _media_page("always")
        out = {}
        try:
            await page.eval("media.quietUntil = 0; window.__muted = 0; setInterval(() => { if (muted) window.__muted++; }, 5); true")
            await _fire(page, "pause", BURSTS["on connect"])
            await asyncio.sleep(0.6)
            out["burst"] = (await page.eval("window.__muted"), await page.eval("muted"))
            await asyncio.sleep(2)
            await _fire(page, "pause", [0])
            await asyncio.sleep(0.45)
            out["press"] = await page.eval("muted")
            return out
        finally:
            await _close(stub, browser)

    out = asyncio.run(run())
    assert out == {"burst": (0, False), "press": True}  # never muted, not even for a moment


def test_the_call_connecting_opens_the_media_key_quiet_window():
    assert re.search(r"ws\.onopen = \(\) => \{[^}]*mediaQuiet\(\)", PAGE)


# ---------- what became of a press (the status's ptt.last) ----------

def _last(at: float, why: str) -> dict:
    return {"at": at, "sent": why == "sent", "why": why, "bytes": 0 if why == "no_audio" else 32000}


@needs_chrome
@pytest.mark.parametrize("style", ["hold", "tap"])
def test_a_press_says_sending_until_the_mac_says_what_became_of_it(style):
    """The page said "Sent" at the release, before the ears answered, so a press that heard nothing said "Sent" and
    then nothing. With a Mac that tells (`last` in its ptt status) the line says "Sending…" until the outcome comes."""
    async def run():
        stub, browser, page = await _page(style)
        stub.status["ptt"]["last"] = _last(100.0, "sent")  # an earlier press: never this one's outcome
        await stub.polled(2)
        out = []
        try:
            for at, why in ((101.0, "nothing_heard"), (102.0, "no_audio"), (103.0, "ears_reconnecting"), (104.0, "sent")):
                await mouse(page, "mousePressed")
                if style == "hold":
                    await until(page, "pttOpen()")
                    await asyncio.sleep(0.3)  # longer than a tap, which points at Tap to talk instead
                    await mouse(page, "mouseReleased")
                else:
                    await mouse(page, "mouseReleased")
                    await until(page, "pttOpen()")
                    await mouse(page, "mousePressed")
                    await mouse(page, "mouseReleased")
                sending = await until(page, f"!pttOpen() && {STATE}")
                await stub.polled(2)
                still = await page.eval(STATE)  # the Mac's last is the earlier press's: still sending
                stub.status["ptt"]["last"] = _last(at, why)
                said = await until(page, f"(t => t !== 'Sending…' && t)({STATE})")
                out.append((sending, still, said))
                await until(page, f"{STATE} === '{'Tap to talk' if style == 'tap' else 'Hold to talk'}'")
            return out
        finally:
            await _close(stub, browser)

    heard = "Nothing heard: tap, speak, then tap again" if style == "tap" else "Nothing heard: hold, speak, then let go"
    assert asyncio.run(run()) == [("Sending…", "Sending…", heard),
                                  ("Sending…", "Sending…", "No sound reached Pointe: check the microphone"),
                                  ("Sending…", "Sending…", "The ears were reconnecting: say it again"),
                                  ("Sending…", "Sending…", "Sent")]


def test_the_press_lines_are_the_apps():
    for line in ("Nothing heard: hold, speak, then let go", "Nothing heard: tap, speak, then tap again",
                 "No sound reached Pointe: check the microphone", "The ears were reconnecting: say it again", "Sending…"):
        assert line in PAGE, line


# ---------- a press before the call's link is up, and one the link dropped ----------

@needs_chrome
@pytest.mark.parametrize("dialling", ["connecting", "reconnecting"])
def test_a_press_while_the_call_is_dialled_is_said_not_lost(dialling):
    """A press while the call was placed or its link dialled again did nothing and said nothing: no word reached Pointe."""
    async def run():
        stub, browser, page = await _page("hold")
        try:
            # the first dial is `connecting` with no call wanted yet; a redial wants the call it lost
            await page.eval(f"call.state = '{'connecting' if dialling == 'connecting' else 'off'}'; wantCall = {str(dialling == 'reconnecting').lower()};"
                            " showState(); true")
            idle = await page.eval(STATE)
            await mouse(page, "mousePressed")
            ring = (await page.eval("pttOpen()"), await page.eval(STATE))
            await mouse(page, "mouseReleased")
            await until(page, f"{STATE} === {idle!r}", timeout=6)  # the line is a moment's, then the state again
            await key(page, "keyDown")
            space = (await page.eval("pttOpen()"), await page.eval(STATE))
            await key(page, "keyUp")
            return idle, ring, space, [p for p, _, _ in stub.posts]
        finally:
            await _close(stub, browser)

    idle, ring, space, posts = asyncio.run(run())
    said = "Connecting: press again" if dialling == "connecting" else "Reconnecting: press again"
    assert idle.startswith("Connecting to") if dialling == "connecting" else idle == "Reconnecting…", idle
    assert ring == (False, said) and space == (False, said), (ring, space)


@needs_chrome
def test_a_press_the_link_dropped_says_to_say_it_again():
    """The link dropped with a press open: the page let go of it without a word, and what was said may never have reached
    Pointe."""
    async def run():
        stub, browser, page = await _page("hold")
        try:
            await page.eval("call.state = 'off'; startCall(); true")
            await until(page, "call.state === 'live'")
            await mouse(page, "mousePressed")
            await until(page, "pttOpen()")
            stub.call_answer = None  # the redial reaches the Mac, which has not answered yet
            lost = stub.call_ws
            await lost.close(code=1011)
            dropped = await until(page, f"!pttOpen() && wantCall && call.state !== 'live' && {STATE}")
            await mouse(page, "mouseReleased")
            while stub.call_ws is lost:  # the redial's socket
                await asyncio.sleep(0.02)
            await stub.call_ws.send_str('{"type": "call", "resume": "call-2", "resumed": true, "codec": "pcm16", "grace": 30}')
            back = await until(page, f"call.state === 'live' && {STATE}")
            return dropped, back
        finally:
            await _close(stub, browser)

    dropped, back = asyncio.run(run())
    assert dropped == "The connection dropped during the press: say it again", dropped
    assert back == "The connection dropped during the press: say it again", back  # still said once the call is back


def test_the_not_ready_lines_are_the_apps():
    for line in ("Connecting: press again", "Reconnecting: press again", "The connection dropped during the press: say it again"):
        assert line in PAGE, line


# ---------- the stage's hint, and a press the Mac never answers about ----------

HINT = "document.getElementById('connect-hint').textContent"


@needs_chrome
@pytest.mark.parametrize("style", ["hold", "tap"])
def test_in_push_to_talk_the_stage_says_how_to_talk_not_how_to_turn_the_mic_off(style):
    """In Hold to talk the stage said "Press Space to turn the mic off" while the dock said "Hold Space to talk"."""
    async def run():
        stub, browser, page = await _page(style)
        try:
            return await until(page, f"(t => t.startsWith('Or type') && t)({HINT})")
        finally:
            await _close(stub, browser)
    assert asyncio.run(run()) == f"Or type below · {'Tap' if style == 'tap' else 'Hold'} Space to talk"


@needs_chrome
def test_a_press_the_mac_never_answers_about_says_so_once_sending_gives_up():
    """"Sending…" for 10 s ended in nothing when no outcome came: the person did not know whether to say it again."""
    async def run():
        stub, browser, page = await _page("hold")
        stub.status["ptt"]["last"] = _last(100.0, "sent")
        try:
            await stub.polled(2)
            await page.eval("PRESS_WAIT_MS = 1500; true")  # the 10 s, shortened for the test
            await mouse(page, "mousePressed")
            await until(page, "pttOpen()")
            await asyncio.sleep(0.3)  # longer than a tap, which points at Tap to talk instead
            await mouse(page, "mouseReleased")
            sending = await until(page, f"!pttOpen() && {STATE}")
            said = await until(page, f"(t => t !== 'Sending…' && t)({STATE})", timeout=6)
            return sending, said
        finally:
            await _close(stub, browser)
    assert asyncio.run(run()) == ("Sending…", "No answer about that press: say it again")


@needs_chrome
def test_a_press_the_call_ended_during_says_to_say_it_again():
    """The Mac settles a press the call's end cut off with why `call_ended` (ptt.py); the page read it as nothing heard,
    and with the call gone it showed no press line at all."""
    async def run():
        stub, browser, page = await _page("hold")
        stub.status["ptt"]["last"] = _last(100.0, "sent")
        try:
            await page.eval("call.state = 'off'; startCall(); true")
            await until(page, "call.state === 'live'")
            await stub.polled(2)
            await mouse(page, "mousePressed")
            await until(page, "pttOpen()")
            await asyncio.sleep(0.3)  # longer than a tap
            await mouse(page, "mouseReleased")
            await until(page, f"!pttOpen() && {STATE} === 'Sending…'")
            stub.call_answer = None
            stub.status["connected"] = False
            await page.eval("endCall(); true")  # hung up while the Mac still waits for the press's last words
            stub.status["ptt"]["last"] = {"at": 101.0, "sent": False, "why": "call_ended", "bytes": 32000}
            return await until(page, f"(t => t.includes('during the press') && t)({STATE} + ' ' + document.getElementById('problem').textContent"
                                     " + ' ' + document.getElementById('connect-why').textContent)")
        finally:
            await _close(stub, browser)
    assert "The call ended during the press: say it again" in asyncio.run(run())


def test_the_new_press_lines_are_said_where_the_apps_will_say_them():
    for line in ("The call ended during the press: say it again", "No answer about that press: say it again"):
        assert line in PAGE, line
