"""An open page notices that Pointe was updated under it (a status from another version than the one that served it)
and says so, with a Reload button; it never reloads by itself, so a call, typed words and an open sheet are kept until
the user chooses.

uv run pytest -q --runslow tests/test_page_updated.py
"""

import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

LINE = "(e => e && !e.hidden && e.getClientRects().length ? e.textContent.trim() : '')(document.getElementById('updated'))"


def _run(script):
    async def run():
        stub = await StubMac().start()
        stub.status = {**fixture(sessions=2), "version": "0.13.0"}
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await stub.polled(2)
                return await script(stub, page)
        finally:
            await stub.stop()
    return asyncio.run(run())


def test_the_same_version_says_nothing():
    async def script(stub, page):
        await stub.polled(2)
        return await page.eval(LINE)
    assert _run(script) == ""


def test_an_update_under_an_open_page_is_said_with_a_reload_that_reloads():
    async def script(stub, page):
        await page.eval("window.__before = true; true")
        stub.status["version"] = "0.13.1"
        said = await until(page, LINE)
        await page.eval("document.getElementById('updated-reload').click(); true")
        await asyncio.sleep(0.5)
        await page.wait_for_page()
        return said, await page.eval("window.__before === undefined"), await page.eval(LINE)
    said, reloaded, after = _run(script)
    assert said.startswith("Pointe was updated.") and "Reload" in said
    assert reloaded and after == ""  # the new page came from the new version: nothing to say


def test_during_a_call_the_line_says_reloading_ends_it_and_nothing_reloads_by_itself():
    async def script(stub, page):
        await page.eval("call.state = 'live'; true")
        stub.status["version"] = "0.13.1"
        said = await until(page, LINE)
        await page.eval("window.__kept = true; true")
        await stub.polled(3)
        return said, await page.eval("window.__kept === true")
    said, kept = _run(script)
    assert "Reloading ends the call." in said and kept
