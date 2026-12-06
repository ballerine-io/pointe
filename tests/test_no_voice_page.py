"""The page on a Pointe with no model key (status `no_voice`, tests/test_no_voice.py): the state says Add a voice, the
empty stage says why with the one button, and that button opens the Mac's key window instead of dialling. The page runs
in a headless Chrome against the stub Mac (tests/page_rig.py); skipped where that Chrome is not installed."""

import asyncio
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "pointe"), str(Path(__file__).resolve().parent)]
import vendors  # noqa: E402
from page_rig import CHROME, Browser, StubMac, fixture  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

NO_VOICE = {"vendor": "gemini", "line": vendors.no_voice_line("gemini")}
SHOWN = """[document.getElementById('state').textContent, document.getElementById('connect-title').textContent,
  document.getElementById('connect-why').textContent, document.getElementById('connectbtn-label').textContent,
  document.getElementById('topconnect').textContent, document.getElementById('connectbtn').hidden,
  document.getElementById('connect-why').classList.contains('bad'), document.body.innerText]"""


def _run(script, no_voice=NO_VOICE):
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
    assert "window opened on the Mac" in problem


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
