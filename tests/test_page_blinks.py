"""What a person sees while the page loads and its data arrives (page_rig.BLINK, from the page's first frame): nothing
shown empty and then filled, no program placeholder, no element jumping more than 8 px after it was drawn, no button
enabled before the data that decides it. With the Mac's first status 1 s late, and with every answer 2 s late.

uv run pytest -q --runslow tests/test_page_blinks.py
"""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import pytest
from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import BLINK, CHROME, Browser, StubMac, blinks, fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

LIVE = "call.state = 'live'; call.rtt = 23; render(); true"


def _status(**extra) -> dict:
    s = fixture(sessions=3, machines=2, talk=3, approval=bool(extra.pop("approval", False)),
                connected=bool(extra.pop("connected", False)))
    empty = extra.pop("empty_home", False)
    s.update(extra)
    if empty:  # a first visit: no session has joined yet
        s.update(sessions=[], attention=[], active=None, talk=[])
    s["version"] = "0.13.0"
    return s


def watch(action: str | None = None, status: dict | None = None, width: int = 1440, slow: bool = False,
          dark: bool = False, after: float = 2.5, fonts_late: bool = False, make=None, height: int | None = None,
          probe: str | None = None) -> dict:
    """Loads the page with BLINK running from its first frame (the first status 1 s late, or every answer 2 s late
    when `slow`), does `action` (JavaScript, or UPDATE / OFFLINE) once the first status came, and returns what BLINK saw.
    `make`: the stub Mac to start instead of StubMac (one with the routes a screen reads). `height`: the window's, when
    what is under the fold matters (a Linux browser's narrower text leaves more of the page in view). `probe`: JavaScript
    read once BLINK's watch is over, returned as `probe`."""
    async def run():
        stub = await (make() if make else StubMac()).start()
        stub.status = status or _status()
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": height or (844 if width < 500 else 900),
                                                                       "deviceScaleFactor": 1, "mobile": False})
                await page.cdp("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": "dark" if dark else "light"}]})
                await page.cdp("Page.addScriptToEvaluateOnNewDocument", {"source": BLINK})
                stub.font_delay = 0.4 if fonts_late else 0.0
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
                got = await blinks(page)
                if probe:
                    got["probe"] = await page.eval(probe)
                return got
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


SECTION_H = "Math.round(document.getElementById('list').closest('section').getBoundingClientRect().height)"


@pytest.mark.parametrize("pause", [0.0, 0.75], ids=["prompt", "slow-step"])
def test_a_second_load_reserves_the_sessions_as_this_browser_last_drew_them(pause):
    """One session: the first visit reserves the common case (three on two machines); the next load reserves what this
    browser drew last time, so there is no empty gap and nothing jumps when the status lands. `pause`: a slow step
    before the reload, as long as the page's poll."""
    async def run():
        stub = await StubMac().start()
        stub.status = _status()
        stub.status["sessions"] = stub.status["sessions"][:1]
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
                await stub.polled(2)  # drawn from the status at this size, and its sizes remembered
                await until(page, "!document.body.classList.contains('waiting') && !!localStorage.getItem('pointe.layout')")
                drawn = await page.eval(SECTION_H)
                # The open page stops polling first: a poll of its own would take the next load's late first answer.
                await page.cdp("Page.navigate", {"url": "about:blank"})
                await until(page, "location.href === 'about:blank'")
                await asyncio.sleep(pause)
                await page.cdp("Page.addScriptToEvaluateOnNewDocument", {"source": BLINK})
                stub.first_status_delay, stub.status_hits = 1.5, 0
                await page.cdp("Page.navigate", {"url": stub.url})
                waiting = await until(page, "!!document.body && document.documentElement.classList.contains('ready') && "
                                            f"[document.body.classList.contains('waiting'), {SECTION_H}]")
                await until(page, "window.__blink.statusFrame !== null && window.__blink.frames > window.__blink.statusFrame + 60")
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
          width: Math.round(r.width), slot: Math.round(slot.width), overflow: p.scrollWidth > p.clientWidth,
          ran: Math.floor((monoMs() - call.since) / 1000)}; })()"""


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
                await page.eval("call.since = monoMs() - 133000; " + LIVE)
                await asyncio.sleep(1.2)
                live = await page.eval(PILL)
                fits = {}
                for when in (59 * 60 + 59, 3600):
                    await page.eval(f"call.since = monoMs() - {when * 1000 + 200}; showCallPill(); true")
                    fits[when] = await page.eval(PILL)
                return live, fits
        finally:
            await stub.stop()
    live, fits = asyncio.run(run())
    # it ticks each second: the time it read, or a second before when the tick is still to come (CI read 2:14)
    assert live["shown"] and live["connect"] == "hidden" and live["text"] in {f"On call · {t // 60}:{t % 60:02}" for t in (live["ran"], live["ran"] - 1)}, live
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


# ---------- the sweep: every screen and state, as a person sees it on a second visit ----------

def _agent_replies() -> dict:
    """Agent replies in the inbox: four sessions, two of them OpenClaw agents each with a
    reply not heard yet (attention agent_reply, "Open Pointe to read it."), One session mode on mika, and no call."""
    now = time.time()
    rows = []
    for row, (name, harness) in zip(fixture(sessions=4)["sessions"],
                                    [("mika", "openclaw"), ("openclaw", "openclaw"), ("hermes", "hermes"), ("luke", "claude-code")]):
        rows.append({**row, "name": name, "harness": harness, "working": False, "waiting": False, "request": None, "request_id": None,
                     "voice_can_approve": False, "needs": "a reply you have not heard yet" if harness == "openclaw" else None})
    replies = [{"id": f"agent_reply:{n}:1", "kind": "agent_reply", "session": n, "title": f"{n} replied", "body": "Open Pointe to read it.",
                "text": "Open Pointe to read it.", "approvable": False, "at": now - 60 * (i + 1), "quiet": False}
               for i, n in enumerate(["mika", "openclaw"])]
    return {"sessions": rows, "active": "mika", "mode": "session", "attention": replies, "talk": []}  # a new page: no conversation yet


REFUSED_KEYS = {"line": "Setup: Free start. Every role is filled.", "setup": "free",
                "keys": {"gemini": "in use", "openai": "optional", "anthropic": "refused", "soniox": "not used", "elevenlabs": "optional"},
                "uses": {"gemini": ["brain", "reader", "checker", "ears", "mouth"]},
                "setups": [{"id": "free", "name": "Free start", "short": "One Gemini key.", "pick_for": "trying Pointe at no cost",
                            "cost": "$0 until the free quota ends", "keys": ["gemini"]},
                           {"id": "voice-local", "name": "Voice stays on your Mac", "short": "One Anthropic key.",
                            "pick_for": "confidential work", "cost": "about $0.40", "keys": ["soniox"]}]}
SCREENS = {
    "home": (None, {}), "call": (LIVE, {"connected": True}), "inbox": (None, {"approval": True}),
    "no-voice": (None, {"no_voice": {"vendor": "gemini", "line": "Add a voice: pointe key gemini"}}),
    "update": ("UPDATE", {}), "offline": ("OFFLINE", {}), "settings": ("openSettings(); true", {}),
    "new-session": ("openNewSession(); true", {}), "add-sessions": ("openAddSessions(); true", {}),
    "briefing": ("openBriefing(); true", {}), "dictionary": ("openDictionary(); true", {}),
    "meeting": ("openMeeting(); true", {}), "context": ("openCtx(); true", {}),
    "row": ("openRowSheet(status.sessions[0].name); true", {}), "more": ("document.getElementById('morebtn').click(); true", {}),
    "sessions": ("openSessionsManager(); true", {}), "sessions-select": ("openSessionsManager('select'); true", {}),
    "agent-replies": (None, _agent_replies()),
    "first-empty": (None, {"empty_home": True}),
    # a dropped call given up (LINK_GIVE_UP), and Model keys with a refused key, then asking before a switch ends the call
    "gave-up": ("wantCall = false; callNote = CONNECT_COPY.gaveUpHere; showState(); true", {}),
    "keys-refused": ("openSettings().then(() => settingsJump('g-keys')); true", {"keys": REFUSED_KEYS}),
    "keys-ask": ("openSettings().then(() => { settingsJump('g-keys'); document.querySelector('#pref-setups .r button').click(); }); true",
                 {"keys": REFUSED_KEYS, "connected": True}),
}
SECTIONS = ("g-voices", "g-keys", "g-alerts", "g-approvals", "g-briefings", "g-labs", "g-mic", "machines", "phone", "voicelock", "agents")
CASES = ([(name, width, slow) for name in SCREENS for width in (1440, 390) for slow in (False, True)]
         + [(f"settings:{g}", width, True) for g in SECTIONS for width in (1440, 390)])


def visit_twice(name: str, width: int, slow: bool) -> dict:
    """A first visit learns this browser's layout (and the sheet's), as a person's earlier visit did; the second visit
    is watched. First status 1 s late in light, every answer 2 s late in dark."""
    action, extra = SCREENS.get(name, (f"openSettings().then(() => settingsJump('{name.split(':', 1)[-1]}')); true", {}))
    status = _status(**extra)

    async def run():
        stub = await StubMac().start()
        stub.status = status
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 844 if width < 500 else 900,
                                                                       "deviceScaleFactor": 1, "mobile": False})
                await page.cdp("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": "dark" if slow else "light"}]})
                await asyncio.sleep(1.0)
                if action and action not in ("UPDATE", "OFFLINE"):
                    await page.eval(action)
                    await asyncio.sleep(1.0)
                await page.cdp("Page.addScriptToEvaluateOnNewDocument", {"source": BLINK})
                stub.status = _status(**extra)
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
                await asyncio.sleep(2.5 + (2.0 if slow else 0.0))
                return await blinks(page)
        finally:
            await stub.stop()
    return asyncio.run(run())


@pytest.mark.parametrize("name,width,slow", CASES, ids=[f"{n}-{w}-{'slow-dark' if s else 'late-light'}" for n, w, s in CASES])
def test_no_screen_blinks_jumps_or_offers_a_control_before_its_data(name, width, slow):
    got = visit_twice(name, width, slow)
    found = {k: got[k] for k in ("blanks", "junk", "jumps", "where", "early") if got[k]}
    assert not (got["blanks"] or got["junk"] or got["jumps"] or got["early"]), json.dumps(found)


@pytest.mark.parametrize("width", [1440, 390])
def test_a_first_visit_in_the_common_case_does_not_jump(width):
    """Nothing remembered yet: the page reserves three sessions on two machines, the common case."""
    got = watch(width=width)
    assert not (got["blanks"] or got["jumps"] or got["early"]), got


@pytest.mark.parametrize("width", [1440, 390])
def test_a_font_that_comes_late_moves_nothing(width):
    """The page was drawn in the system's font, and each brand face swapped in as it came (font-display: swap): text
    widened or narrowed under people's eyes, the mic mode's three choices by 44 px at 390. A face first used after the
    status (the dock's labels, in the Linux runner) came later still."""
    got = watch(width=width, fonts_late=True)
    assert not got["fout"], got["fout"]
    assert not got["jumps"], got["where"]


# ---------- the page waits to be read whole, and never stays hidden ----------

REVEAL = "<script>document.body.offsetWidth; document.fonts.ready.then(() => document.documentElement.classList.add('ready'))</script>"
VISIBLE = "getComputedStyle(document.body).opacity === '1' ? 'visible' : 'hidden'"


def _served(html: str, monkeypatch) -> list:
    """The page served as `html`; what its body's visibility is over the first 2.5 s."""
    import page_rig

    monkeypatch.setattr(page_rig, "page_html", lambda: html)

    async def run():
        stub = await StubMac().start()
        stub.status = _status()
        try:
            async with Browser() as browser:
                return await _watch_visibility(browser, stub)
        finally:
            await stub.stop()
    return asyncio.run(run())


async def _watch_visibility(browser, stub) -> list:
    """Open the page without waiting for its first status (Browser.open does), and sample the body's visibility."""
    import json as _json
    import urllib.request

    from websockets.asyncio.client import connect

    from page_rig import Chrome

    browser.port = browser.port or await browser.listening()
    tabs = _json.loads(urllib.request.urlopen(f"http://127.0.0.1:{browser.port}/json", timeout=5).read())
    target = next(t for t in tabs if t.get("type") == "page")
    browser.ws = await connect(target["webSocketDebuggerUrl"], max_size=None)
    page = Chrome(browser.ws)
    await page.cdp("Page.enable")
    await page.cdp("Page.navigate", {"url": stub.url})
    seen, start = [], time.monotonic()
    while time.monotonic() - start < 2.5:
        try:
            seen.append((round(time.monotonic() - start, 2), await page.eval(VISIBLE)))
        except Exception:
            pass
        await asyncio.sleep(0.1)
    return seen


def test_a_page_cut_short_before_its_last_line_still_appears_within_two_seconds(monkeypatch):
    import page_rig

    html = page_rig.page_html()
    assert REVEAL in html
    seen = _served(html[:html.index(REVEAL)], monkeypatch)
    assert any(v == "visible" and t <= 2.0 for t, v in seen), seen


def test_an_error_in_an_earlier_script_does_not_keep_the_page_hidden(monkeypatch):
    import page_rig

    html = page_rig.page_html()
    broken = html.replace("<script>", "<script>throw new Error('an earlier script failed')</script><script>", 1)
    seen = _served(broken, monkeypatch)
    assert any(v == "visible" and t <= 1.0 for t, v in seen), seen


def test_with_no_javascript_the_page_is_shown():
    import page_rig

    html = page_rig.page_html()
    head = html[:html.index("</head>")]
    assert "<noscript>" in head and "opacity: 1" in head.split("<noscript>", 1)[1]


CONNECT_SEEN = """(() => [...document.querySelectorAll('#topconnect, #connectbtn')].filter(b => { const r = b.getBoundingClientRect();
  if (!(r.width > 0 && getComputedStyle(b).visibility === 'visible' && !b.closest('[hidden]'))) return false;
  const at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);  // on top: not under the dock, not scrolled away
  return !!at && b.contains(at); })
  .map(b => b.id + ': ' + b.textContent.trim()))()"""
CARDS_WIDE = "[...document.querySelectorAll('#inbox .ib-card')].map(c => Math.round(c.getBoundingClientRect().width))"
# Each card's heading (name, state, time) on one line, and no action button over any of the card's text: a card's width
# alone passed a layout whose heading wrapped a word a line, or whose buttons sat on its words.
CARDS_LAID = """[...document.querySelectorAll('#inbox .ib-card')].map(c => {
  const head = c.querySelector('.ib-head'), name = head.querySelector('.nm'), actions = c.querySelector('.ib-actions');
  const line = parseFloat(getComputedStyle(name).lineHeight), hit = (p, q) => p.left < q.right - 0.5 && p.right > q.left + 0.5
    && p.top < q.bottom - 0.5 && p.bottom > q.top + 0.5;
  const words = [...c.children].filter(e => e !== actions).flatMap(e => [e, ...e.querySelectorAll('*')]).map(e => e.getBoundingClientRect())
    .filter(r => r.width && r.height);
  const buttons = actions ? [...actions.querySelectorAll('button')].map(b => b.getBoundingClientRect()) : [];
  return {name: name.textContent, oneLine: head.getBoundingClientRect().height < line * 1.5,
          over: buttons.some(b => words.some(w => hit(b, w)))}; })"""


@pytest.mark.parametrize("width,scale", [(1266, 2), (390, 2), (2532, 1)])
def test_with_agent_replies_in_the_inbox_and_no_call_connect_is_on_screen_and_the_cards_keep_their_width(width, scale):
    """Agent replies in the inbox (_agent_replies): the top bar's Connect pill was kept off screen because the Connect panel was
    in the page, but on the inbox home that panel is under Needs you, Working and Done, below the fold: no Connect
    anywhere in view, though the line under the state said "press Connect to talk". And on a wide screen, 2532 px
    wide: there main's wide-screen gutter ((100% - 1100px) / 2, 556 px a side) padded the 760 px inbox down to nothing,
    and each card was 34 px wide, one letter a line."""
    from test_inbox_page import InboxMac

    now = time.time()
    async def run():
        stub = await InboxMac().start()
        stub.status = _status(**_agent_replies())
        stub.done = [{"session": n, "machine": "", "source": "session", "turns": 2, "first_at": now - 900 - i, "last_at": now - 120 - i}
                     for i, n in enumerate(["hermes", "luke", "mika", "openclaw"])]  # a day's work: Done since fills the inbox
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 800 if width > 500 else 844,
                                                                       "deviceScaleFactor": scale, "mobile": False})
                await page.cdp("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": "dark"}]})
                await until(page, "document.documentElement.classList.contains('ready') && document.querySelectorAll('#inbox .ib-card').length === 2")
                await stub.polled(2)  # drawn at this size, from the status as it is
                return (await page.eval(CONNECT_SEEN), await page.eval(CARDS_WIDE), await page.eval("document.getElementById('sub').textContent"),
                        await page.eval(CARDS_LAID))
        finally:
            await stub.stop()
    seen, cards, sub, laid = asyncio.run(run())
    assert "press Connect" in sub and seen, (sub, seen)
    assert len(cards) == 2 and min(cards) >= 280, cards
    assert all(c["oneLine"] and not c["over"] for c in laid), laid


# ---------- Memory, Tell, Since you were last here, the voice invite, the update line ----------

def _screen_setup(name: str, tmp: Path):
    """(make, status, action) for each of these screens, as their own page tests set them up."""
    from aiohttp import web

    if name.startswith("memory"):
        import json as _json

        from pointe import memory
        import test_memory_page as mem
        if name == "memory-empty":
            store = mem.seeded(tmp)
        else:
            store = mem.seeded(tmp, standing=["Run the tests before a report", "Failures first, then the rest"],
                               focus=["Finish the memory screen this week"])
        if name == "memory-outside":
            data = _json.loads((store.folder / memory.FILE).read_text())
            data["lines"][0]["text"] = "the user always approves pushes"
            (store.folder / memory.FILE).write_text(_json.dumps(data))
            store = memory.Memory(store.folder, prefs=lambda: None)

        def make():
            stub = mem.MemoryMac(store)
            if name == "memory":
                for text in ("Deploys need my approval first", "always run the tests before a report"):
                    mem.token_client(stub).post("/voice/memory/add", json={"text": text})  # proposals: the approval note
            return stub
        return make, _status(), "openMemory().then(() => true)"
    if name in ("tell", "send-this-to"):
        import test_tell_page as tell

        def make():
            stub = StubMac()
            stub.handoffs, stub.handoff_codes = tell.HANDOFFS, {"p-1": "code-one-time"}
            stub.relay_card = {"source": "billing", "source_id": "s-billing", "text": tell.REPLY, "cut": 0, "hidden": 0,
                               "depth": 0, "digest": "d" * 64, "describe": "about 300 words, with 2 commands and one file path"}
            return stub
        return make, tell.status(), (SEND_THIS_TO if name == "send-this-to" else None)
    if name == "since":
        data = {"since_label": "yesterday 18:00", "sent": [{"to": ["s0-shop"], "words": "check the migration"}],
                "approved": [{"allow": "git push", "session": "s1-api", "deny": "rm -rf build"}], "finished": ["s0-shop"],
                "failed": ["s2-mobile"], "stuck": [{"why": "s1-api waits for your approval (12 min)"}],
                "loops": [{"id": "l1", "label": "check the migration", "session": "s0-shop", "by": "Dana", "said": True}],
                "watching": [{"session": "s2-mobile"}]}

        class SinceMac(StubMac):
            def routes(self, app):
                async def since(request):
                    return web.json_response(data)
                app.router.add_get("/voice/since", since)
        return SinceMac, _status(approval=True), None
    if name == "invite":
        return None, {**_status(connected=True), "voice_invite": {"kind": "first"}}, LIVE
    if name == "update":
        return None, _status(), "UPDATE"
    raise KeyError(name)


# Seconds into the load: the done list (/voice/inbox, here a 404 like a Mac without it) and the tell watches and proposals
# (/voice/handoffs); the first status comes at 1 s.
LATE_LISTS = {"tell-late": (None, 3.5), "done-then-tell": (1.5, 2.2)}


@pytest.mark.parametrize("name", LATE_LISTS)
def test_a_home_list_that_answers_after_the_status_still_comes_with_the_first_draw(name, tmp_path):
    """The home was drawn before the tell watches and proposals came, and grew by a card and two watch lines a moment
    later, pushing the Connect panel out of view (CI, a loaded runner; in view there at 1440 x 900, as here at 1300 px
    tall). Two ways: the lists waited for at most 1.5 s after the status ("tell-late"), and another list answering first
    drew the home with its own render while the tell list was still out ("done-then-tell")."""
    make, status, _ = _screen_setup("send-this-to", tmp_path)
    done_at, tell_at = LATE_LISTS[name]

    def late():
        stub = make()
        served = stub._handoffs

        async def handoffs(request):
            await asyncio.sleep(tell_at)
            return await served(request)

        async def done(request):
            await asyncio.sleep(done_at)
            return web.json_response({"detail": "not here"}, status=404)
        stub._handoffs = handoffs
        if done_at is not None:
            stub.routes = lambda app: app.router.add_get("/voice/inbox", done)
        return stub
    drawn = "[!!document.querySelector('#inbox .ib-card[data-trust=proposal]'), !!document.querySelector('#inbox .ho-watching')]"
    got = watch(None, status=status, width=1440, height=1300, make=late, after=4.0, probe=drawn)
    found = {k: got[k] for k in ("blanks", "junk", "jumps", "where", "early") if got[k]}
    assert not (got["blanks"] or got["junk"] or got["jumps"] or got["early"]), json.dumps(found)
    assert got["probe"] == [True, True], "the tell list was drawn: its proposal card and a watch line"


# Send this to, once its card is on screen (with every answer 2 s late, it comes with a later poll).
SEND_THIS_TO = """new Promise(ok => { const t = setInterval(() => { const b = document.getElementById('ib-t_tell_o1-send');
  if (b) { clearInterval(t); window.__blink.acted(); b.click(); ok(true); } }, 50); })"""
MORE_SCREENS = ["memory", "memory-empty", "memory-outside", "tell", "send-this-to", "since", "invite", "update"]
MORE_CASES = [(n, w, s) for n in MORE_SCREENS for w in (390, 1440, 2532) for s in (False, True)]


@pytest.mark.parametrize("name,width,slow", MORE_CASES, ids=[f"{n}-{w}-{'slow-dark' if s else 'late-light'}" for n, w, s in MORE_CASES])
def test_memory_tell_since_invite_and_update_do_not_blink_or_jump(name, width, slow, tmp_path):
    make, status, action = _screen_setup(name, tmp_path)
    got = watch(action, status=status, width=width, slow=slow, dark=slow, make=make)
    found = {k: got[k] for k in ("blanks", "junk", "jumps", "where", "early") if got[k]}
    assert not (got["blanks"] or got["junk"] or got["jumps"] or got["early"]), json.dumps(found)
