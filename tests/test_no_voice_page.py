"""The page on a Pointe with no model key (status `no_voice`, tests/test_no_voice.py): the state says Add a voice, the
empty stage says why with the one button, and that button opens the Mac's key window instead of dialling. The page runs
in a headless Chrome against the stub Mac (tests/page_rig.py); skipped where that Chrome is not installed."""

import asyncio
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT), str(Path(__file__).resolve().parent)]
from pointe import vendors  # noqa: E402
import page_rig  # noqa: E402
from page_rig import CHROME, Browser, StubMac, fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

NO_VOICE = {"vendor": "gemini", "line": vendors.no_voice_line("gemini")}
LOCKED = {"vendor": "gemini", "keychain": True, "line": "Pointe could not read its Gemini key from the Keychain: unlock "
          "the Keychain, or choose Always Allow when it asks, then try again."}
SHOWN = """[document.getElementById('state').textContent, document.getElementById('connect-title').textContent,
  document.getElementById('connect-why').textContent, document.getElementById('connectbtn-label').textContent,
  document.getElementById('topconnect').textContent, document.getElementById('connectbtn').hidden,
  document.getElementById('connect-why').classList.contains('bad'), document.body.innerText]"""


def _run(script, no_voice=NO_VOICE, phone=False, monkeypatch=None):
    if phone:  # the page as a paired phone opens it, through the Mac's HTTPS listener (remotePage)
        html = page_rig.page_html()
        monkeypatch.setattr(page_rig, "page_html", lambda: html.replace(
            "const remotePage = location.protocol === 'https:';", "const remotePage = true;"))

    async def run():
        stub = await StubMac().start()
        stub.status = {**fixture(sessions=2), "no_voice": no_voice}
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await stub.polled(2)
                return await script(stub, page)
        finally:
            await stub.stop()
    return asyncio.run(run())


def test_the_state_and_the_stage_say_add_a_voice_with_its_one_button():
    async def script(stub, page):
        return await page.eval(SHOWN)
    state, title, why, button, pill, hidden, bad, text = _run(script)
    assert state == title == button == pill == "Add a voice"
    assert why == NO_VOICE["line"] and not bad and not hidden
    assert "error" not in text.lower() and "Connect" not in button


def test_its_button_opens_the_key_window_on_the_mac_and_never_dials():
    async def script(stub, page):
        await page.eval("document.getElementById('connectbtn').click()")
        body = await stub.posted("/voice/key", 1)
        await asyncio.sleep(0.5)
        return body, stub.calls, await page.eval("[call.state, document.getElementById('problem').textContent]")
    body, calls, (state, problem) = _run(script)
    assert body == [{"vendor": "gemini"}] and calls == [] and state == "off"
    assert problem == "A window opened on the Mac: paste the key there. Pointe checks it and restarts."


def test_the_button_is_a_key_and_nothing_says_connect_first():
    async def script(stub, page):
        return await page.eval("""[document.querySelector('#connectbtn svg path').getAttribute('d'),
          document.getElementById('mic').title, document.getElementById('keyhint').textContent,
          document.getElementById('connect-hint').textContent]""")
    icon, mic, keyhint, hint = _run(script)
    assert icon.startswith("M12.65 10"), "the key, not the phone"
    assert mic == keyhint == "Add a voice first" and hint == "Once Pointe has a voice, tap the keyboard to type"


def test_with_a_voice_the_button_is_the_phone_again():
    async def script(stub, page):
        return await page.eval("document.querySelector('#connectbtn svg path').getAttribute('d')")
    assert _run(script, no_voice=None).startswith("M6.6 10.8")


def test_the_note_after_add_a_voice_is_neutral_and_goes_when_the_page_is_back_in_front():
    async def script(stub, page):
        await page.eval("document.getElementById('connectbtn').click()")
        await stub.posted("/voice/key", 1)
        await asyncio.sleep(0.5)
        neutral = await page.eval("document.getElementById('problem').classList.contains('note')")
        await page.eval("window.dispatchEvent(new Event('focus'))")
        rechecked = await stub.posted("/voice/recheck", 1)
        await asyncio.sleep(0.6)
        return neutral, rechecked, await page.eval("document.getElementById('problem').textContent")
    neutral, rechecked, after = _run(script)
    assert neutral, "a step, not a problem: not in the accent colour"
    assert rechecked == [{}] and after == "", "the key window closed: its note goes, and Pointe looks for the key"


def test_on_a_paired_phone_the_stage_says_where_and_offers_no_button(monkeypatch):
    async def script(stub, page):
        shown = await page.eval(SHOWN)
        await page.eval("window.dispatchEvent(new Event('focus'))")
        await asyncio.sleep(0.6)
        return shown, [path for path, _, _ in stub.posts]
    (state, title, why, button, pill, hidden, bad, text), posts = _run(script, phone=True, monkeypatch=monkeypatch)
    assert state == title == "Add a voice" and hidden and not bad
    assert why == "Add a voice on the Mac's Pointe page or in its Pointe app, or run pointe key gemini there."
    assert "/voice/recheck" not in posts and "/voice/key" not in posts, "the Mac refuses both from a phone: nothing asked"


def test_on_a_paired_phone_the_line_starts_where_the_hint_does(monkeypatch):
    """No button on the phone: nothing holds a place for it before the line."""
    async def script(stub, page):
        return await page.eval("""[document.getElementById('connect-why').getBoundingClientRect().x,
          document.querySelector('#connectempty .hint').getBoundingClientRect().x]""")
    why_x, hint_x = _run(script, phone=True, monkeypatch=monkeypatch)
    assert why_x == hint_x


# ---------- a Keychain that would not give the key: not Add a voice, which would save it again ----------

def test_a_locked_keychain_says_pointe_cannot_read_its_key_with_try_again():
    async def script(stub, page):
        return await page.eval(SHOWN)
    state, title, why, button, pill, hidden, bad, text = _run(script, no_voice=LOCKED)
    assert state == title == "Pointe can't read its key" and button == pill == "Try again"
    assert why == LOCKED["line"] and not bad and not hidden and "Add a voice" not in text


def test_try_again_asks_the_mac_to_read_the_key_again_and_opens_no_key_window():
    async def script(stub, page):
        await page.eval("document.getElementById('connectbtn').click()")
        rechecked = await stub.posted("/voice/recheck", 1)
        await asyncio.sleep(0.6)
        return rechecked, [path for path, _, _ in stub.posts], stub.calls, await page.eval(
            "[document.getElementById('problem').textContent, document.getElementById('problem').classList.contains('note')]")
    rechecked, posts, calls, (problem, note) = _run(script, no_voice=LOCKED)
    assert rechecked == [{}] and "/voice/key" not in posts and calls == []
    assert problem == "Pointe still could not read the key." and note, "still locked: said, as a step"


def test_once_the_keychain_gives_the_key_connect_is_back():
    async def script(stub, page):
        stub.status["no_voice"] = None
        await page.eval("document.getElementById('connectbtn').click()")
        await stub.posted("/voice/recheck", 1)
        await until(page, "document.getElementById('connectbtn-label').textContent === 'Connect' && !['can\\'t read', "
                          "'still could not'].some(w => document.body.innerText.includes(w))")
        return await page.eval(SHOWN)
    state, title, why, button, pill, hidden, bad, text = _run(script, no_voice=LOCKED)
    assert button == "Connect" and "can't read" not in text and "still could not" not in text


def test_on_a_paired_phone_a_locked_keychain_is_said_with_no_button(monkeypatch):
    async def script(stub, page):
        return await page.eval(SHOWN)
    state, title, why, button, pill, hidden, bad, text = _run(script, no_voice=LOCKED, phone=True, monkeypatch=monkeypatch)
    assert state == title == "Pointe can't read its key" and why == LOCKED["line"] and hidden and not bad


def test_a_dial_by_any_other_way_is_not_started_either():
    """Connect is one way in; a briefing's Hear it and a keyboard shortcut call startCall themselves."""
    async def script(stub, page):
        await page.eval("startCall()")
        await asyncio.sleep(0.5)
        return stub.calls, await page.eval("call.state")
    calls, state = _run(script)
    assert calls == [] and state == "off"


def test_once_a_key_is_added_connect_is_back():
    async def script(stub, page):
        stub.status["no_voice"] = None
        await stub.polled(2)
        return await page.eval(SHOWN)
    state, title, why, button, pill, hidden, bad, text = _run(script)
    assert button == "Connect" and "Add a voice" not in text


def test_the_page_and_the_apps_say_the_same_words():
    page = (ROOT / "pointe" / "ui.html").read_text()
    swift = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "Connect.swift").read_text()
    assert "addVoice: 'Add a voice'" in page and 'static let addVoice = "Add a voice"' in swift
    assert vendors.ADD_A_VOICE == "Add a voice"


def test_an_agents_question_shows_above_add_a_voice_on_the_first_screen():
    """pointe mcp's question while there is no voice: Needs you lists it first; the Add a voice card stays below."""
    from test_asks_page import entry

    async def script(stub, page):
        stub.status["attention"] = [entry("Which database: postgres or sqlite?")]
        await stub.polled(2)
        for _ in range(50):
            got = await page.eval("""(() => { const c = document.querySelector('#inbox .ib-card[data-ask]');
              return c && c.getBoundingClientRect().height > 0 && [c.querySelector('blockquote').textContent, c.getBoundingClientRect().top,
                           document.getElementById('connectempty').getBoundingClientRect().top,
                           document.getElementById('connectbtn-label').textContent]; })()""")
            if got:
                return got
            await asyncio.sleep(0.1)
        return None, 0, 0, "not shown"
    quote, ask_top, stage_top, button = _run(script)
    assert quote == "Which database: postgres or sqlite?" and button == "Add a voice"
    assert ask_top < stage_top, "what waits comes first"
