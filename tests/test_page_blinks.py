"""What a person sees while the page loads and its data arrives (page_rig.BLINK, from the page's first frame): nothing
shown empty and then filled, no program placeholder, no element jumping more than 8 px after it was drawn, no button
enabled before the data that decides it. With the Mac's first status 1 s late, and with every answer 2 s late.

uv run pytest -q --runslow tests/test_page_blinks.py
"""

import asyncio
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import BLINK, CHROME, Browser, StubMac, blinks, fixture  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

LIVE = "call.state = 'live'; call.rtt = 23; render(); true"


def _status(**extra) -> dict:
    s = fixture(sessions=3, machines=2, talk=3, approval=bool(extra.pop("approval", False)),
                connected=bool(extra.pop("connected", False)))
    s.update(extra)
    s["version"] = "0.13.0"
    return s


def watch(action: str | None = None, status: dict | None = None, width: int = 1440, slow: bool = False,
          dark: bool = False, after: float = 2.5) -> dict:
    """Loads the page with BLINK running from its first frame (the first status 1 s late, or every answer 2 s late
    when `slow`), does `action` (JavaScript, or UPDATE / OFFLINE) once the first status came, and returns what BLINK saw."""
    async def run():
        stub = await StubMac().start()
        stub.status = status or _status()
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 844 if width < 500 else 900,
                                                                       "deviceScaleFactor": 1, "mobile": False})
                await page.cdp("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": "dark" if dark else "light"}]})
                await page.cdp("Page.addScriptToEvaluateOnNewDocument", {"source": BLINK})
                if slow:
                    stub.delay = 2.0
                else:
                    stub.first_status_delay, stub.status_hits = 1.0, 0
                await page.cdp("Page.navigate", {"url": stub.url})
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline and not await page.eval("!!(window.__blink && window.__blink.statusFrame)"):
                    await asyncio.sleep(0.1)
                await asyncio.sleep(0.8)
                if action == "UPDATE":
                    stub.status["version"] = "0.13.1"
                elif action == "OFFLINE":
                    await page.eval("window.fetch = () => Promise.reject(new TypeError('Failed to fetch')); true")
                elif action:
                    await page.eval("window.__blink.acted()")
                    await page.eval(action)
                await asyncio.sleep(after + (2.0 if slow else 0.0))
                return await blinks(page)
        finally:
            await stub.stop()
    return asyncio.run(run())


# ---------- each blink found by the sweep, fixed ----------

@pytest.mark.parametrize("slow", [False, True], ids=["first-late", "slow"])
def test_the_context_button_is_never_shown_empty_before_the_first_status(slow):
    got = watch(slow=slow)
    assert "#ctx" not in got["blanks"] and "#ctx" not in got["early"], got


@pytest.mark.parametrize("slow", [False, True], ids=["first-late", "slow"])
def test_the_meeting_button_is_not_offered_before_the_status_says_a_meeting_can_start(slow):
    """It started enabled and turned disabled when the status said no call was up: a tap meanwhile did nothing."""
    got = watch(slow=slow)
    assert "#meetbtn" not in got["early"], got


def test_the_voices_filters_have_their_words_before_the_voices_list_arrives():
    """Settings > Voices: its buttons are fixed words, set only once the voices came (121 empty frames, every answer
    2 s late)."""
    got = watch("openSettings().then(() => settingsJump('g-voices')); true", slow=True)
    assert not [k for k in got["blanks"] if k.startswith("#voices-")], got


def test_a_second_load_reserves_the_sessions_as_this_browser_last_drew_them():
    """One session: the first visit reserves the common case (three on two machines); the next load reserves what this
    browser drew last time, so there is no empty gap and nothing jumps when the status lands."""
    async def run():
        stub = await StubMac().start()
        stub.status = _status()
        stub.status["sessions"] = stub.status["sessions"][:1]
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
                await asyncio.sleep(1.5)  # a real render: its sizes are remembered
                drawn = await page.eval("Math.round(document.getElementById('list').closest('section').getBoundingClientRect().height)")
                await page.cdp("Page.addScriptToEvaluateOnNewDocument", {"source": BLINK})
                stub.first_status_delay, stub.status_hits = 1.5, 0
                await page.cdp("Page.navigate", {"url": stub.url})
                await asyncio.sleep(0.8)
                waiting = await page.eval("[document.body.classList.contains('waiting'), "
                                          "Math.round(document.getElementById('list').closest('section').getBoundingClientRect().height)]")
                await asyncio.sleep(2.0)
                return drawn, waiting, await blinks(page)
        finally:
            await stub.stop()
    drawn, (was_waiting, reserved), got = asyncio.run(run())
    assert was_waiting and abs(reserved - drawn) <= 8, (drawn, reserved)
    assert not [k for k in got["jumps"] if "#side" in k or k in ("#list", "#m-new", "#m-add", "#m-night")], got["jumps"]



@pytest.mark.parametrize("width", [1440, 390])
def test_a_call_starting_moves_only_what_it_changes(width):
    """The Connect pill was hidden when the call went live, and its room went to the quick row (116 px at 1440), the
    mute button (116 px at 390) and the key hint: the slot now keeps its width."""
    got = watch(LIVE, status=_status(connected=True), width=width)
    assert not set(got["jumps"]) & {"#quickrow", "#keyhint", "#mutebtn", "#topconnect"}, got["jumps"]


PILL = """(() => { const p = document.getElementById('callpill'), b = document.getElementById('topconnect');
  const r = p.getBoundingClientRect(), slot = document.getElementById('pillslot').getBoundingClientRect();
  return {shown: getComputedStyle(p).visibility === 'visible', text: p.textContent, label: p.getAttribute('aria-label'),
          role: p.getAttribute('role'), focusable: p.tabIndex >= 0, connect: getComputedStyle(b).visibility,
          width: Math.round(r.width), slot: Math.round(slot.width), overflow: p.scrollWidth > p.clientWidth}; })()"""


@pytest.mark.parametrize("width", [1440, 390])
def test_on_a_call_the_pills_slot_shows_how_long_the_call_has_run(width):
    """Hang up is the dock's; the top bar's slot says "On call · 0:03", as a timer VoiceOver reads by the minute."""
    async def run():
        stub = await StubMac().start()
        stub.status = _status(connected=True)
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 844 if width < 500 else 900,
                                                                       "deviceScaleFactor": 1, "mobile": False})
                await asyncio.sleep(0.5)
                await page.eval("call.since = Date.now() - 133000; " + LIVE)
                await asyncio.sleep(1.2)
                live = await page.eval(PILL)
                fits = {}
                for when in (59 * 60 + 59, 3600):
                    await page.eval(f"call.since = Date.now() - {when * 1000 + 200}; showCallPill(); true")
                    fits[when] = await page.eval(PILL)
                return live, fits
        finally:
            await stub.stop()
    live, fits = asyncio.run(run())
    assert live["shown"] and live["connect"] == "hidden" and live["text"] == "On call · 2:13", live
    assert live["role"] == "timer" and live["label"] == "On call, 2 minutes" and not live["focusable"], live
    assert [f["text"] for f in fits.values()] == ["On call · 59:59", "On call · 1:00:00"]
    assert all(f["width"] <= 104 and f["slot"] == 104 and not f["overflow"] for f in fits.values()), {k: (f["width"], f["slot"], f["overflow"]) for k, f in fits.items()}
    assert fits[3600]["label"] == "On call, 1 hour"


SIZE = "Math.round(document.getElementById('updated').getBoundingClientRect().height)"


@pytest.mark.parametrize("reduced", [False, True], ids=["motion", "reduced-motion"])
def test_an_announced_message_slides_in_and_appears_at_once_for_reduced_motion(reduced):
    """News moves content only as it slides in (150 ms); with reduced motion it is simply there."""
    async def run():
        stub = await StubMac().start()
        stub.status = _status()
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
                await page.cdp("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "reduce" if reduced else "no-preference"}]})
                await asyncio.sleep(0.5)
                stub.status["version"] = "0.13.1"
                sizes = []
                for _ in range(400):  # the next poll brings the new version: then each frame of its arrival
                    sizes.append(await page.eval(SIZE))
                    if sizes[-1] and len([x for x in sizes if x]) > 6:
                        break
                    await asyncio.sleep(0.01)
                return sizes, await page.eval("document.getElementById('updated').dataset.announce !== undefined")
        finally:
            await stub.stop()
    sizes, marked = asyncio.run(run())
    shown = [x for x in sizes if x]
    assert marked and shown, sizes
    if reduced:
        assert shown[0] == max(shown), sizes  # there at once, full height
    else:
        assert shown[0] < max(shown), sizes  # grows into its room


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("action", ["UPDATE", "OFFLINE"])
def test_news_moves_content_only_as_an_announced_message(width, action):
    got = watch(action, width=width, after=3.0)
    assert not got["jumps"], got
