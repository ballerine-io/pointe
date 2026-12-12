"""Labs on the page (ui_labs.html, labs.py): a new state folder shows none of meeting mode, people and challenge outside
Settings, Labs; a folder that uses them, and an older Mac that sends no `labs`, show them as before; a meeting or a
challenge that runs keeps the button that ends it, and a person a Mac still lists (an older Mac kept them) stays listed.
Settings, Labs switches each on the Mac, and the first screen offers "Connect an agent" while none is connected.
Headless Chrome against a stub Mac (tests/page_rig.py); skipped where that Chrome is not installed. Every name is made up.

uv run --locked --group test-tools pytest -q tests/test_labs_page.py
"""

import asyncio
import os
import sys
from pathlib import Path

import pytest
from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parents[1]
from page_rig import CHROME, Browser, StubMac, fixture, page_html, until  # noqa: E402
from pointe.guards import page_csp  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

NEW = {"meeting": False, "people": False, "challenge": False}
OLD = {"meeting": True, "people": True, "challenge": True}
DANA = {"name": "Dana", "grant": "watch", "online": False, "since": None, "vendors": []}


class LabsMac(StubMac):
    """The stub Mac taking a Labs switch the way daemon.prefs_set does: saved, and in the next status."""

    async def _post(self, request):
        if request.path == "/voice/prefs":
            body = await request.json()
            if any(k.startswith("labs.") for k in body):
                self.posts.append((request.path, body, 0.0))
                for key, on in body.items():
                    self.status["labs"][key.split(".", 1)[1]] = on
                return web.json_response({})
        return await super()._post(request)


SHOWN = """(() => { const shown = id => { const e = document.getElementById(id); return !!e && !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length); };
  return {meeting: shown('meetbtn'), challenge: shown('chlbtn'), dumpChallenge: getComputedStyle(document.getElementById('dump-challenge')).display !== 'none',
          meetingSettings: !document.getElementById('g-meetings').hidden, labs: !document.getElementById('g-labs').hidden,
          labsNav: !document.querySelector('#set-nav [data-section=g-labs]').hidden,
          meetingsNav: !document.querySelector('#set-nav [data-section=g-meetings]').hidden,
          people: getComputedStyle(document.getElementById('people')).display !== 'none' && !document.getElementById('people').hidden,
          invite: getComputedStyle(document.getElementById('people-row')).display !== 'none',
          trust: getComputedStyle(document.getElementById('people-trust')).display !== 'none' && !document.getElementById('people-trust').hidden,
          peopleCan: getComputedStyle(document.getElementById('people-can')).display !== 'none' && !document.getElementById('people-can').hidden,
          listed: [...document.querySelectorAll('#people-list li .mn')].map(e => e.textContent),
          agent: shown('connect-agent'), agentWords: (document.getElementById('connect-agent') || {}).textContent,
          ticks: ['meeting', 'people', 'challenge'].map(n => document.getElementById('lab-' + n).checked)}; })()"""


async def _look(status: dict, script=None):
    stub = LabsMac()
    stub.status = status
    await stub.start()
    try:
        async with Browser() as browser:
            page = await browser.open(stub.url)
            await until(page, "!!window.labsFollow && !!document.getElementById('lab-meeting')")
            await page.eval("openSettings().then(() => true)")
            await stub.polled(2)
            seen = await page.eval(SHOWN)
            return (seen, await script(page, stub)) if script else seen
    finally:
        await stub.stop()


def _status(labs: dict | None, **extra) -> dict:
    s = {**fixture(sessions=2, connected=True), "agents_setting": {"on": True, "forced": False}, **extra}
    if labs is not None:
        s["labs"] = dict(labs)
    return s


def test_a_new_state_folder_shows_none_of_the_three_outside_labs():
    seen = asyncio.run(_look(_status(NEW)))
    assert not seen["meeting"] and not seen["challenge"] and not seen["dumpChallenge"], seen
    assert not seen["meetingSettings"] and not seen["meetingsNav"], "the Meetings settings go with meeting mode"
    assert not seen["people"] and not seen["invite"], "nobody to list and no Invite a person"
    assert seen["labs"] and seen["labsNav"] and seen["ticks"] == [False, False, False], "all three wait in Labs, off"


def test_an_old_state_folder_that_uses_them_shows_them_as_before():
    seen = asyncio.run(_look(_status(OLD)))
    assert seen["meeting"] and seen["challenge"] and seen["meetingSettings"] and seen["people"] and seen["invite"], seen
    assert seen["ticks"] == [True, True, True]


def test_an_older_mac_with_no_labs_shows_everything_and_no_labs_section():
    seen = asyncio.run(_look(_status(None)))
    assert seen["meeting"] and seen["challenge"] and seen["meetingSettings"] and seen["people"], seen
    assert not seen["labs"] and not seen["labsNav"]


def test_what_runs_keeps_its_button_and_people_invited_stay_listed():
    running = _status(NEW, meeting={"on": True, "mode": "listening", "speakers": [], "hand": None},
                      challenge={"id": "c1", "on": True, "plan": "Ship on Thursday", "items": [], "sessions": [], "objections": 0},
                      people=[DANA], account="avi")
    seen = asyncio.run(_look(running))
    assert seen["meeting"] and seen["meetingSettings"], "a meeting that runs ends from its button, and keeps its settings"
    assert seen["challenge"], "so does a challenge"
    assert seen["people"] and not seen["invite"], "Dana is listed and can be removed; nobody new is invited"


def test_a_call_with_lines_follows_labs_without_the_first_screen():
    """The conversation replaces the connect card, and the Connect an agent button with it: Labs still applies."""
    seen = asyncio.run(_look(_status(NEW, talk=fixture(talk=3)["talk"])))
    assert not seen["agent"] and not seen["meeting"] and not seen["challenge"], seen
    assert seen["labs"] and seen["ticks"] == [False, False, False]


def test_an_invite_out_when_people_goes_off_keeps_its_code_and_cancel():
    invite = {"code": "K7PQ-2MXD", "link": "pointe://machine?code=K7PQ-2MXD", "svg": "<svg></svg>", "name": "Dana",
              "grant": "send", "expires_in": 540}
    seen = asyncio.run(_look(_status(NEW, people_invite=invite, account="avi")))
    assert seen["invite"] and seen["people"], "the code and its Cancel stay on screen until it ends"


MINE = {"name": "studio", "grant": "mine", "online": True, "since": None, "vendors": []}
SETTINGS = {"approve": "anyone", "start": "off", "sessions_ask": "default"}


def test_ones_own_machine_stays_listed_with_people_off_and_is_not_a_person():
    """A machine of one's own (pointe machines link, --mine) has the owner's powers and is listed only here: People off
    keeps it on screen to see and remove, and hides only what is about people (the warning, the invite, their settings)."""
    seen = asyncio.run(_look(_status(NEW, people=[MINE], account="avi", people_settings=SETTINGS)))
    assert seen["people"] and seen["listed"] == ["studio"], "the owner's own machine is listed, and removable"
    assert not seen["invite"] and not seen["trust"] and not seen["peopleCan"], seen


def test_people_off_with_nobody_at_all_shows_no_people_card():
    seen = asyncio.run(_look(_status(NEW, account="avi")))
    assert not seen["people"] and not seen["invite"] and not seen["trust"]


REMOTE = "const remotePage = location.protocol === 'https:';"


class RemoteLabsMac(LabsMac):
    """The page as a phone's browser gets it over the TLS listener: the rig serves plain http, so the page's one test
    for that (ui.html's remotePage) is made to answer yes."""

    async def _page(self, request):
        html = page_html()
        assert REMOTE in html, "ui.html no longer decides remotePage by the protocol: follow it here"
        html = html.replace(REMOTE, "const remotePage = true;")
        return web.Response(text=html, content_type="text/html", headers={"Content-Security-Policy": page_csp(html)})


def test_a_page_over_the_private_network_shows_labs_and_cannot_change_them():
    """The daemon takes a Labs change only from the computer's own page, the apps and pointe labs (daemon.prefs_set):
    over the TLS listener the switches show, disabled, with where to change them."""
    async def look():
        stub = RemoteLabsMac()
        stub.status = _status(NEW)
        await stub.start()
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await until(page, "!!window.labsFollow && !!document.getElementById('lab-meeting')")
                await page.eval("openSettings().then(() => true)")
                await stub.polled(2)
                return await page.eval("""(() => ({labs: !document.getElementById('g-labs').hidden,
                    disabled: ['meeting', 'people', 'challenge'].map(n => document.getElementById('lab-' + n).disabled),
                    elsewhere: !document.getElementById('labs-elsewhere').hidden,
                    words: document.getElementById('labs-elsewhere').textContent}))()""")
        finally:
            await stub.stop()
    seen = asyncio.run(look())
    assert seen["labs"] and seen["disabled"] == [True, True, True], seen
    assert seen["elsewhere"] and "pointe labs on <name>" in seen["words"], seen


def test_a_labs_switch_posts_the_setting_and_the_button_comes_back():
    async def flip(page, stub):
        await page.eval("document.getElementById('lab-meeting').click(); true")
        posted = await stub.posted("/voice/prefs", 1)
        await until(page, "getComputedStyle(document.getElementById('meetbtn')).display !== 'none'")
        return posted, await page.eval(SHOWN)
    _, (posted, after) = asyncio.run(_look(_status(NEW), flip))
    assert posted == [{"labs.meeting": True}]
    assert after["meeting"] and after["meetingSettings"] and after["ticks"] == [True, False, False]
    assert not after["challenge"], "only the one switched"


def test_the_first_screen_offers_connect_an_agent_until_one_is_connected():
    seen = asyncio.run(_look(_status(NEW, talk=[])))
    assert seen["agent"] and seen["agentWords"] == "Connect an agent"
    connected = asyncio.run(_look(_status(NEW, talk=[], agents={"count": 1})))
    assert not connected["agent"]
    off = asyncio.run(_look(_status(NEW, talk=[], agents_setting={"on": False, "forced": False})))
    assert not off["agent"], "agents turned off: nothing to connect"


def test_connect_an_agent_opens_settings_at_agents():
    async def tap(page, stub):
        await page.eval("closeSheet('settingssheet'); document.getElementById('connect-agent').click(); true")
        return await until(page, "document.getElementById('settingssheet').classList.contains('open') && "
                                 "document.querySelector('#set-nav button.on')?.dataset.section")
    _, section = asyncio.run(_look(_status(NEW, talk=[]), tap))
    assert section == "agents"
