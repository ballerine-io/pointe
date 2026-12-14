"""The page measures how long something lasts (a held problem line, a confirm window, a countdown, a poll's pace) on
the monotonic clock, never on the wall clock: a Mac waking from sleep or a clock set by the network moves the wall
clock by minutes, and a hold timed by it ends at once or lasts for minutes. Date.now() is kept only where a wall time
is meant: a time the Mac sent, a time this browser stores, or a time sent to the Mac.
"""

import asyncio
import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, fixture, until  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
# A wall time: in seconds (the Mac's times are epoch seconds), a 30-second bucket, or the time a message is sent at.
WALL = re.compile(r"Date\.now\(\) / (1000|30000)\b|\bat: Date\.now\(\)")


def test_every_date_now_on_the_page_is_a_wall_time():
    found = []
    for path in sorted((ROOT / "pointe").glob("ui*.html")):
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if WALL.sub("", line).count("Date.now()"):
                found.append(f"{path.name}:{n}: {line.strip()[:120]}")
    assert not found, "a duration on the wall clock (use monoMs()):\n" + "\n".join(found)


# The wall clock, moved by `skew` ms from now on: as a wake from sleep or a network time fix moves it.
SKEW = """(() => { const real = Date.now.bind(Date); window.__skew = 0; Date.now = () => real() + window.__skew; return true; })()"""
PROBLEM = "document.getElementById('problem').textContent"


def _run(script):
    async def run():
        stub = await StubMac().start()
        stub.status = fixture(sessions=2, connected=True)
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await until(page, "typeof sayProblem === 'function' && !!status")
                await page.eval(SKEW)
                return await script(stub, page)
        finally:
            await stub.stop()
    return asyncio.run(run())


pytestmark_chrome = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")


@pytestmark_chrome
@pytest.mark.parametrize("skew", [200_000, -200_000], ids=["clock-forward", "clock-back"])
def test_a_held_problem_line_keeps_its_length_when_the_wall_clock_moves(skew):
    async def script(stub, page):
        await page.eval("sayProblem('The key window did not open.', 2); true")
        await page.eval(f"window.__skew = {skew}; render(); true")
        await stub.polled(1)
        held = await page.eval(PROBLEM)
        await asyncio.sleep(2.3)
        await stub.polled(1)
        return held, await page.eval(PROBLEM)
    held, after = _run(script)
    assert held == "The key window did not open.", "a clock moved forward must not end the hold"
    assert after == "", "a clock moved back must not stretch the hold"
