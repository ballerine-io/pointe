"""Settings → Model keys on the page (ui.html, against the stub Mac in tests/page_rig.py): a key its vendor refused reads
"Refused" in the accent with Fix the key…, as the Mac app's row does. Skipped where that Chrome is not installed.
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


def _run(status, script):
    async def run():
        stub = await StubMac().start()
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
