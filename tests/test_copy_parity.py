"""Words the page and the iPhone app share, and where the page shows them (docs/design/ux-review-web.md, "Left as it is").

Each string lives in a dictionary on each side: ui.html's MEETING_COPY, CONNECT_COPY, LOCK_COPY and ABOUT_COPY;
the app's MeetingCopy, ConnectCopy, VoiceLockCopy and AboutCopy. The hold's words (TURNS_COPY, TurnsCopy) are checked in test_turn_taking.py.
"""

import asyncio
import json
import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, fixture  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / "pointe" / "ui.html").read_text()


def _page(name: str) -> dict:
    block = PAGE[PAGE.index(f"const {name} = {{"):]
    block = block[:block.index("};")]
    return {k: v.replace("\\'", "'") for k, v in re.findall(r"(\w+): '((?:[^'\\]|\\.)*)'", block)}


def _app(file: str, name: str) -> dict:
    swift = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / file).read_text()
    block = swift[swift.index(f"enum {name}"):]
    block = block[:block.index("\n}\n")]
    return dict(re.findall(r'static let (\w+) = "((?:[^"\\]|\\.)*)"', block))


def test_the_page_and_the_app_share_these_words():
    assert _page("MEETING_COPY")["lede"] == _app("Meeting.swift", "MeetingCopy")["lede"] \
        == "Pointe sits in and takes notes for you. It stays quiet unless you let it speak."
    assert _page("CONNECT_COPY")["typeLaterTap"] == _app("Connect.swift", "ConnectCopy")["typeLaterTap"] \
        == "Once connected, tap the keyboard to type"
    assert _page("LOCK_COPY")["needsVoice"] == _app("VoiceLock.swift", "VoiceLockCopy")["needsVoice"] \
        == "Teach Pointe your voice to use the other levels."
    assert "never answers every remark" not in PAGE
    # the link: what a dropped connection says while the call goes on, and a typed line on its way (calllink.py)
    assert _page("CONNECT_COPY")["redialling"] == _app("Connect.swift", "ConnectCopy")["redialling"] \
        == "The connection dropped. The call picks up where it was when it is back; Cancel ends it."
    # the page puts a line it could not send back in the box, where the apps keep it with Retry
    assert _page("TYPED_COPY") == {k: v for k, v in _app("Outbox.swift", "TypedCopy").items() if k in ("sending", "sent", "notSent")} \
        == {"sending": "Sending…", "sent": "Sent", "notSent": "Not sent"}



def test_the_voice_invite_says_the_same_on_the_page_and_in_the_apps():
    html = (ROOT / "pointe" / "ui_voice_invite.html").read_text()
    block = html[html.index("const INVITE_COPY = {"):]
    page = {k: v.replace("\\'", "'") for k, v in re.findall(r"(\w+): '((?:[^'\\]|\\.)*)'", block[:block.index("};")])}
    assert page == _app("VoiceInvite.swift", "VoiceInviteCopy") and page["skip"] == "Don’t ask again"

def test_a_watch_the_voice_proposed_reads_the_same_on_the_page_and_in_the_apps():
    """The proposal's card (ui_handoffs.html hoProposalCard; Handoffs.swift WatchProposalCard): who asks, what, the
    line under it, and Watch it and No."""
    html = (ROOT / "pointe" / "ui_handoffs.html").read_text()
    block = html[html.index("const HANDOFFS_COPY = {"):]
    block = block[:block.index("};")]
    page = {k: v.replace("\\'", "'") for k, v in re.findall(r"(\w+): '((?:[^'\\]|\\.)*)'", block)}
    page["proposalLine"] = re.search(r"proposalLine: n => `([^`]*)`", block)[1].replace("${n}", "{n}")
    swift = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "Handoffs.swift").read_text()
    app = _app("Handoffs.swift", "HandoffsCopy")
    line = re.search(r'static func proposalLine\(_ n: String\) -> String \{ "((?:[^"\\]|\\.)*)" \}', swift)
    assert line, "HandoffsCopy.proposalLine(_ n: String) says the page's line"
    app["proposalLine"] = line[1].replace('\\"', '"').replace("\\(n)", "{n}")
    for key in ("aVoice", "asksToWatch", "watchIt", "no", "proposalLine"):
        assert app.get(key) == page[key], key
    assert page["watchIt"] == "Watch it" and page["no"] == "No" and page["aVoice"] == "A voice on the call"


def test_since_you_were_last_here_reads_the_same_on_the_page_and_in_the_mac_menu():
    """The Mac menu's section (Since.swift SinceCopy) says each word sinceSection() in ui_since.html says, and every one
    of them: a word the page adds to the section fails here until the menu has it too. The menu is text only, so the
    loops' Done and Not mine stay on the page, and a menu section has no lede."""
    html = (ROOT / "pointe" / "ui_since.html").read_text()
    block = html[html.index("const SINCE_COPY = {"):]
    page = {k: v.replace("\\'", "'") for k, v in re.findall(r"(\w+): '((?:[^'\\]|\\.)*)'", block[:block.index("};")])}
    section = html[html.index("function sinceSection()"):]
    section = section[:section.index("\n  }\n")]
    used = set(re.findall(r"SINCE_COPY\.(\w+)", section)) - {"done", "notMine", "lede"}
    assert used >= {"title", "sent", "approved", "denied", "finished", "failed", "stuck", "loops", "meeting"}
    assert _app("Since.swift", "SinceCopy") == {k: page[k] for k in used}


SINCE_ROWS = """(c => { sinceData = c; const s = sinceSection(); if (!s) return {title: null, rows: []};
  return {title: s.querySelector('h3').firstChild.textContent,
          rows: [...s.querySelectorAll('.sn-line')].map(d => d.classList.contains('sn-loop') ? d.querySelector('bdi').textContent : d.textContent)};
})"""


@pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")
def test_since_you_were_last_here_draws_the_rows_the_mac_menu_draws():
    """The separators, quotes and parentheses are no SINCE_COPY word, so the format is held by cases both sides read:
    Fixtures/since-rows.json, drawn here by the page's sinceSection() and in SinceTests.swift by the Mac's rows."""
    cases = json.loads((ROOT / "apps" / "PointeKit" / "Tests" / "PointeUIUnitTests" / "Fixtures" / "since-rows.json").read_text())["cases"]

    async def run():
        stub = await StubMac().start()
        stub.status = fixture(sessions=1)
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                return [await page.eval(f"{SINCE_ROWS}({json.dumps(c['block'])})") for c in cases]
        finally:
            await stub.stop()

    for case, drawn in zip(cases, asyncio.run(run())):
        assert drawn == {"title": case["title"], "rows": case["rows"]}, case["name"]


SHOWN = """(() => ({hint: document.getElementById('connect-hint').textContent, lede: document.getElementById('meet-lede').textContent,
  why: document.getElementById('vl-levelwhy').textContent, whyShown: document.getElementById('vl-levelwhy').offsetHeight > 0}))()"""


@pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")
def test_the_page_shows_them_where_they_apply():
    """"Or type below" is true only where the box is below: on a phone it is folded behind the keyboard button. The
    lock levels above Off say why they are off while there is no voiceprint."""
    async def run():
        stub = await StubMac().start()
        stub.status = fixture(sessions=2, talk=0, connected=True)
        out = {}
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                for width in (390, 1440):  # the box folds when the page opens on a narrow screen
                    await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 844, "deviceScaleFactor": 1, "mobile": False})
                    await page.cdp("Page.navigate", {"url": stub.url})
                    await asyncio.sleep(0.5)
                    await page.wait_for_page()
                    for live in (False, True):
                        await page.eval(f"(async () => {{ call.state = '{'live' if live else 'off'}'; await __fresh(); render(); return true; }})()")
                        await asyncio.sleep(0.4)
                        out[(width, live)] = await page.eval(SHOWN)
                await page.eval("(async () => { await openSettings(); settingsJump('voicelock'); return true; })()")
                await asyncio.sleep(0.6)
                out["none"] = await page.eval(SHOWN)
                stub.status["voice_lock"].update(enrolled=True, level="approvals", devices=[{"device": "MacBook Pro Microphone"}])
                await asyncio.sleep(1.2)
                out["enrolled"] = await page.eval(SHOWN)
        finally:
            await stub.stop()
        return out
    got = asyncio.run(run())
    assert got[(1440, False)]["hint"] == "Or type below once connected"
    assert got[(1440, True)]["hint"] == "Or type below · Press Space to turn the mic off"
    assert got[(390, False)]["hint"] == "Once connected, tap the keyboard to type"
    assert got[(390, True)]["hint"] == "Or tap the keyboard to type"
    assert got[(1440, False)]["lede"] == "Pointe sits in and takes notes for you. It stays quiet unless you let it speak."
    assert got["none"]["why"] == "Teach Pointe your voice to use the other levels." and got["none"]["whyShown"], got["none"]
    assert got["enrolled"]["why"] == "" and not got["enrolled"]["whyShown"], got["enrolled"]


ABOUT = "Pointe is open source (MIT). Built and open-sourced by Ballerine Engineering."


def test_about_says_the_same_on_the_page_and_the_app():
    page, app = _page("ABOUT_COPY"), _app("About.swift", "AboutCopy")
    assert page["body"] == app["body"] == ABOUT
    assert page == {k: app[k] for k in page}, "every About string the page shows is the app's"
    assert page["repoURL"] == "https://github.com/ballerine-io/pointe" and page["makerURL"] == "https://ballerine.com"
    # App Review 5.1.1(i): the privacy policy is linked inside the app, not only in the App Store listing.
    assert page["privacy"] == app["privacy"] == "Privacy policy"
    assert page["privacyURL"] == app["privacyURL"] == "https://github.com/ballerine-io/pointe/blob/main/PRIVACY.md"
    assert app["title"] == "About" and 'data-section="g-about"' in PAGE


ABOUT_SHOWN = """(() => ({body: document.getElementById('about-body').textContent, repo: document.getElementById('about-repo').href,
  maker: document.getElementById('about-maker').href, privacy: document.getElementById('about-privacy').href, ver: document.getElementById('about-ver').textContent,
  shown: document.getElementById('about-body').offsetHeight > 0, name: document.querySelector('#side .brand .name').textContent,
  ballerine: /Ballerine|Command center/.test(document.querySelector('#side .brand').textContent),
  logo: [...document.querySelectorAll('#side .brand svg')].map(m => m.getAttribute('class') + ' ' + m.getAttribute('aria-hidden'))}))()"""


@pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")
def test_the_page_header_is_the_mark_and_pointe_and_about_shows_the_credit():
    async def run():
        stub = await StubMac().start()
        stub.status = {**fixture(sessions=1, talk=0, connected=False), "version": "9.8.7"}
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.wait_for_page()
                await asyncio.sleep(0.6)
                await page.eval("(async () => { await openSettings(); settingsJump('g-about'); return true; })()")
                await asyncio.sleep(0.6)
                return await page.eval(ABOUT_SHOWN)
        finally:
            await stub.stop()
    got = asyncio.run(run())
    assert got["name"] == "Pointe" and not got["ballerine"], got
    assert got["logo"] == ["logo true"], "one mark, the Chorus mark beside the name, hidden from a screen reader"
    assert got["body"] == ABOUT and got["shown"], got
    assert got["repo"] == "https://github.com/ballerine-io/pointe" and got["maker"] == "https://ballerine.com/", got
    assert got["privacy"] == "https://github.com/ballerine-io/pointe/blob/main/PRIVACY.md", got
    assert got["ver"] == "9.8.7", got


@pytest.mark.parametrize("vendor", ["anthropic", "soniox", "elevenlabs"])
def test_a_refused_key_reads_one_way_everywhere(vendor, monkeypatch, tmp_path):
    """The same refusal read "The anthropic key…", "the Anthropic key was refused" and "Anthropic refused it", and the
    line still said "out of credit", which is a quota and has its own words."""
    sys.path[0:0] = [str(ROOT)]
    from pointe import daemon  # its state folder is the test run's (tests/conftest.py); the refusal below goes to tmp_path
    from pointe import doctor
    from pointe import vendors

    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))

    name = vendors.NAMES[vendor]
    said = {"line": vendors.refused_help(vendor), "spoken": vendors.refused_spoken(vendor),
            "doctor": " ".join(doctor.verdict(0, {"needed": [], "fix": None}, None, [vendor]))}
    setup = next(s for s in daemon.setups.SETUPS if vendor in s.keys)
    monkeypatch.setattr(daemon.setups, "_missing_keys", lambda s: [])
    vendors.note_refused(vendor)
    said["switch"] = daemon._setup_refused(setup.id)
    for where, line in said.items():
        assert f"{name} key was refused" in line, (where, line)
        assert f"pointe key {vendor}" in line, (where, line)
        assert "credit" not in line, (where, line)


def test_the_sessions_manager_reads_the_same_on_the_page_and_in_the_apps():
    """The Sessions manager, focus and history (ui_sessions.html SESSIONS_COPY; SessionsManager.swift SessionsManagerCopy):
    every word the page has, the apps have, key for key; the page's wording is the source. The one page-only line is
    for an older Mac: the page's manager opens there too, the apps' only on a Mac with focus sets."""
    html = (ROOT / "pointe" / "ui_sessions.html").read_text()
    block = html[html.index("const SESSIONS_COPY = {"):]
    page = {k: v.replace("\\'", "'") for k, v in re.findall(r"(\w+): '((?:[^'\\]|\\.)*)'", block[:block.index("};")])}
    page_only = {"oneAtATime"}
    app = _app("SessionsManager.swift", "SessionsManagerCopy")
    assert {k: app.get(k) for k in page if k not in page_only} == {k: v for k, v in page.items() if k not in page_only}
    assert page_only <= set(page), "a page-only key the page no longer has: take it out"


def test_the_side_chat_reads_the_same_on_the_page_and_in_the_apps():
    """The side chat (ui_sessions.html SIDECHAT_COPY; SideChat.swift SideChatCopy), key for key; the page's wording is the
    source. The page's own keys: its panel hides and closes over the call, where the apps' sheet has Done, and its steer
    hint sits under a field the apps label in the field itself."""
    html = (ROOT / "pointe" / "ui_sessions.html").read_text()
    block = html[html.index("const SIDECHAT_COPY = {"):]
    page = {k: v.replace("\\'", "'") for k, v in re.findall(r"(\w+): '((?:[^'\\]|\\.)*)'", block[:block.index("};")])}
    page_only = {"hide", "close", "steerHint"}
    swift = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "SideChat.swift").read_text()
    enum = swift[swift.index("enum SideChatCopy"):]
    app = dict(re.findall(r'static let `?(\w+)`? = "((?:[^"\\]|\\.)*)"', enum[:enum.index("\n}\n")]))
    assert {k: app.get(k) for k in page if k not in page_only} == {k: v for k, v in page.items() if k not in page_only}
    assert page_only <= set(page), "a page-only key the page no longer has: take it out"
