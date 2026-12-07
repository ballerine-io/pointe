"""The page tells Pointe it is open (presence.py, hold without a call): one report at once, then every 10 s, and
foreground false when it closes. In a headless Chrome against the stub Mac (tests/page_rig.py); skipped where that
Chrome is not installed.

uv run --locked pytest -q tests/test_presence_page.py
"""

import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import presence  # noqa: E402
from page_rig import CHROME, ROOT, Browser, StubMac  # noqa: E402

CHROME_ONLY = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")


@CHROME_ONLY
def test_the_page_reports_itself_while_open_and_says_so_when_it_closes():
    async def go():
        stub = await StubMac().start()
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                [first] = await stub.posted("/voice/presence", 1, timeout=3)  # at once, not at the first 10 s tick
                assert first["surface"] == "page" and first["foreground"] is True and first["id"]
                await page.cdp("Page.navigate", {"url": "about:blank"})
                got = await stub.posted("/voice/presence", 2)
                assert got[-1] == {"surface": "page", "foreground": False, "id": first["id"]}
        finally:
            await stub.stop()

    asyncio.run(go())


def test_the_page_reports_well_inside_the_time_a_screen_stays_live():
    page = (ROOT / "pointe" / "ui.html").read_text()
    every = int(page.split("setInterval(() => say(true), ")[1].split(")")[0]) / 1000
    assert every == presence.PING_SECS and every * 3 <= presence.LIVE_SECS
