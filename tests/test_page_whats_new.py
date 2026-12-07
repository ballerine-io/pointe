"""Once after Pointe was updated the page says "Pointe was updated to 0.13.0: <subject>", with "What's new" on the
version's section of CHANGELOG.md on GitHub (the page's own repository link, no other host). The browser remembers the
version it said it for: Dismiss keeps it away, and a first visit only remembers, never says it.

uv run pytest -q --runslow tests/test_page_whats_new.py
"""

import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

LINE = "(e => e && !e.hidden && e.getClientRects().length ? e.textContent.trim() : '')(document.getElementById('whatsnew'))"
SEEN = "localStorage.getItem('pointe.updated.seen')"
SUBJECT = "The inbox on the iPhone, and a line when Pointe was updated"


def _run(script, seen: str | None, line: bool = True):
    async def run():
        stub = await StubMac().start()
        stub.status = {**fixture(sessions=2), "version": "0.13.0",
                       "changelog": {"version": "0.13.0", "subject": SUBJECT, "anchor": "013-beta"} if line else None}
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await stub.polled(1)
                set_to = "localStorage.removeItem('pointe.updated.seen')" if seen is None else f"localStorage.setItem('pointe.updated.seen', {seen!r})"
                await page.eval(f"{set_to}; location.reload(); true")
                await asyncio.sleep(0.5)
                await page.wait_for_page()
                await stub.polled(2)
                return await script(stub, page)
        finally:
            await stub.stop()
    return asyncio.run(run())


def test_a_first_visit_says_nothing_and_remembers_the_version():
    async def script(stub, page):
        return await page.eval(LINE), await page.eval(SEEN)
    assert _run(script, None) == ("", "0.13.0")


def test_after_an_update_it_is_said_once_with_whats_new_and_dismiss_keeps_it_away():
    async def script(stub, page):
        said = await until(page, LINE)
        link = await page.eval("document.getElementById('whatsnew-link').href")
        label = await page.eval("document.getElementById('whatsnew-dismiss').getAttribute('aria-label')")
        await page.eval("document.getElementById('whatsnew-dismiss').click(); true")
        gone = await page.eval(LINE)
        await page.eval("location.reload(); true")
        await asyncio.sleep(0.5)
        await page.wait_for_page()
        await stub.polled(2)
        return said, link, label, gone, await page.eval(LINE), await page.eval(SEEN)
    said, link, label, gone, after, seen = _run(script, "0.12.6")
    assert said.startswith(f"Pointe was updated to 0.13.0: {SUBJECT}") and "What's new" in said, said
    assert link == "https://github.com/ballerine-io/pointe/blob/main/CHANGELOG.md#013-beta"
    assert label == "Dismiss: Pointe was updated to 0.13.0"
    assert gone == "" and after == "" and seen == "0.13.0"


def test_the_same_version_as_last_seen_says_nothing():
    async def script(stub, page):
        await stub.polled(2)
        return await page.eval(LINE)
    assert _run(script, "0.13.0") == ""


def test_a_mac_with_no_line_for_its_version_says_nothing_and_remembers_it():
    """A development checkout, or a version the shipped CHANGELOG.md has no line for."""
    async def script(stub, page):
        await stub.polled(2)
        return await page.eval(LINE), await page.eval(SEEN)
    assert _run(script, "0.12.6", line=False) == ("", "0.13.0")
