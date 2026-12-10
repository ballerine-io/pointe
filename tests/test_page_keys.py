"""Settings → Model keys on the page (ui.html, against the stub Mac in tests/page_rig.py): a key its vendor refused reads
"Refused" in the accent with Fix the key…, as the Mac app's row does; and a key or setup change, which restarts Pointe,
asks before it ends a live call and only then tells the Mac the call may end. Skipped where that Chrome is not installed.
"""

import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

KEYS = {"line": "Setup: Free start. Every role is filled.", "setup": "free",
        "keys": {"gemini": "in use", "openai": "optional", "anthropic": "refused", "soniox": "not used", "elevenlabs": "optional"},
        "uses": {"gemini": ["brain", "reader", "checker", "ears", "mouth"]},
        "setups": [{"id": "free", "name": "Free start", "short": "One Gemini key.", "pick_for": "trying Pointe at no cost",
                    "cost": "$0 until the free quota ends", "keys": ["gemini"]},
                   {"id": "voice-local", "name": "Voice stays on your Mac", "short": "One Anthropic key.", "pick_for": "confidential work",
                    "cost": "about $0.40", "keys": ["soniox"]}]}
ROWS = """[...document.querySelectorAll('#pref-keys .r')].map(r => {
  const k = r.querySelector('.kstate'), b = r.querySelector('button');
  return {name: r.firstChild.textContent, state: k.textContent, refused: k.classList.contains('refused'), color: getComputedStyle(k).color,
          button: b ? b.textContent : null}; })"""
SHEET = """(() => ({line: document.getElementById('pref-keys-line').textContent,
  setups: [...document.querySelectorAll('#pref-setups .r')].map(r => ({note: r.querySelector('.snote').textContent,
    buttons: [...r.querySelectorAll('button')].map(b => b.textContent)}))}))()"""


class LateSetupMac(StubMac):
    """Use this setup answered late, as a Mac that is slow to answer it: the answer lands after the next click."""

    async def _post(self, request):
        answer = await super()._post(request)
        if request.path == "/voice/setup":
            await asyncio.sleep(0.8)
        return answer


def _run(status, script, mac=StubMac):
    async def run():
        stub = await mac().start()
        stub.status = status
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await until(page, "!!status")
                await page.eval("openSettings(); true")
                await until(page, "document.querySelectorAll('#pref-keys .r').length > 0")
                return await script(stub, page)
        finally:
            await stub.stop()
    return asyncio.run(run())


def test_a_refused_key_reads_refused_in_the_accent_and_offers_to_fix_it():
    async def script(stub, page):
        return await page.eval(ROWS)
    rows = _run({**fixture(sessions=2), "keys": KEYS}, script)
    by = {r["name"]: r for r in rows}
    assert by["Anthropic"]["state"] == "Refused" and by["Anthropic"]["refused"], by["Anthropic"]
    assert by["Anthropic"]["button"] == "Fix the key…", by["Anthropic"]
    assert by["Anthropic"]["color"] != by["Soniox"]["color"], rows  # not the grey of a key that is merely not used
    assert by["Soniox"]["button"] == "Replace…" and by["OpenAI"]["button"] == "Add…", rows


@pytest.mark.parametrize("mac", [StubMac, LateSetupMac], ids=["prompt", "late"])
def test_a_key_or_setup_change_during_a_call_asks_first_and_only_then_says_the_call_may_end(mac):
    """Add key and Use this setup restart Pointe, which ends a live call: the page ended it with no question. A setup's
    answer that lands after a key's question leaves the question on screen."""
    async def script(stub, page):
        await page.eval("[...document.querySelectorAll('#pref-setups .r')][1].querySelector('button').click(); true")
        asked = await until(page, f"(s => s.setups[1].note.includes('ends the call') && s)({SHEET})")
        await stub.polled(2)  # a POST, had the click sent one, has landed
        before = [p for p, _, _ in stub.posts]
        await page.eval("[...document.querySelectorAll('#pref-setups .r')][1].querySelector('button').click(); true")
        setup = await stub.posted("/voice/setup", 1)
        await page.eval("[...document.querySelectorAll('#pref-keys .r')].find(r => r.textContent.startsWith('Soniox')).querySelector('button').click(); true")
        asked_key = await until(page, f"(s => s.line.includes('ends the call') && s)({SHEET})")
        await until(page, f"{SHEET}.setups[1].note === ''")  # the setup's answer has landed: it clears its own line
        asked_key = await page.eval(SHEET)
        await page.eval("[...document.querySelectorAll('#pref-keys .r')].find(r => r.textContent.startsWith('Soniox')).querySelector('button').click(); true")
        key = await stub.posted("/voice/key", 1)
        return asked, before, setup, asked_key, key
    asked, before, setup, asked_key, key = _run({**fixture(sessions=2, connected=True), "keys": KEYS}, script, mac)
    assert asked["setups"][1] == {"note": "This ends the call. Continue?", "buttons": ["Continue"]}, asked
    assert "/voice/setup" not in before, before
    assert setup == [{"id": "voice-local", "during_call": True}], setup
    assert asked_key["line"] == "This ends the call. Continue?", asked_key
    assert key == [{"vendor": "soniox", "during_call": True}], key


def test_with_no_call_a_change_is_sent_at_once_and_never_says_the_call_may_end():
    async def script(stub, page):
        await page.eval("[...document.querySelectorAll('#pref-setups .r')][1].querySelector('button').click(); true")
        return await stub.posted("/voice/setup", 1)
    assert _run({**fixture(sessions=2), "keys": KEYS}, script) == [{"id": "voice-local"}]
