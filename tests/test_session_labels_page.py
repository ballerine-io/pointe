"""Which session a line is about, on the page (ui.html showTalk, ui_sessions.html): a line the Mac tags with a session's
label ("retry contract for charges", from the session's work) carries it as a compact chip, on the user's lines, Pointe's
and a session's own reply, in All sessions and Some sessions; One session needs none. The Sessions manager shows each
session's label under its name. A line with no `session_label` (an older Mac) shows as before. Headless Chrome against
the stub Mac (tests/page_rig.py). Every name and label is made up.

uv run --locked pytest -q tests/test_session_labels_page.py --runslow
"""

import asyncio
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, fixture, focus_fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

LABELS = {"billing": "retry contract for charges", "shop": "idempotent checkout", "docs": "readme pass",
          "harbor": "branch cleanup", "tide": "unified api hardening and the rest of a long label", "lantern": "release notes"}
# each line: [its chip, its words, what a screen reader hears first, the chip's title]
LINES = """[...document.querySelectorAll('#talk > li:not(.empty)')].map(li => { const c = li.cloneNode(true), chip = c.querySelector('.about');
  const said = [chip ? chip.textContent : '', '', (c.querySelector('.sr') || {}).textContent || '', chip ? chip.title : ''];
  for (const x of c.querySelectorAll('.about, .sr, .badges, .ahead, details')) x.remove(); said[1] = c.textContent.trim(); return said; })"""


def labelled(focus=()) -> dict:
    """focus_fixture with each session's label, and each tagged turn's `session_label` and `session_id`."""
    s = focus_fixture(focus)
    for r in s["sessions"]:
        r["label"] = LABELS[r["name"]]
    for t in s["talk"]:
        if t["about"]:
            name = t["about"][0].removeprefix("id-")
            t["session_id"], t["session_label"] = t["about"][0], LABELS[name]
    return s


def run(status: dict, act, history=None, manager=None):
    async def go():
        stub = await StubMac().start()
        stub.status, stub.history, stub.manager = status, history, manager
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.eval("__fresh()")
                return await act(page, stub)
        finally:
            await stub.stop()
    return asyncio.run(go())


async def lines(page, stub):
    return await page.eval(LINES)


def test_in_all_sessions_each_line_about_a_session_carries_its_label():
    got = run(labelled(), lines)
    assert [g[:2] for g in got] == [
        ["retry contract for charges", "billing, run the retry tests"], ["retry contract for charges", "Sent to billing."],
        ["readme pass", "what is docs doing?"], ["readme pass", "docs finished the README pass."],
        ["idempotent checkout", "shop, accept an idempotency key"], ["idempotent checkout", "Sent to shop."],
        ["", "how long until the deploy window?"], ["", "Forty minutes."]], got
    assert got[1][2] == "Pointe, about retry contract for charges (billing): " and got[1][3] == "billing", got[1]
    assert got[0][2] == "You, about retry contract for charges (billing): " and got[-1][2] == "Pointe: ", got


def test_a_line_without_a_session_label_shows_as_before():
    """An older Mac tags no line: no chip, the screen reader hears the speaker alone."""
    got = run(fixture(sessions=3, connected=True, talk=4), lines)
    assert len(got) == 4 and all(g[0] == "" and g[2] in ("You: ", "Pointe: ") for g in got), got


def test_in_some_sessions_the_chip_is_the_sessions_label():
    got = run(labelled(("billing", "shop")), lines)
    assert [g[0] for g in got] == ["retry contract for charges", "retry contract for charges", "idempotent checkout", "idempotent checkout", "", ""], got


def test_in_one_session_lines_need_no_chip():
    got = run(labelled(("billing",)), lines)
    assert [g[0] for g in got] == ["", "", "", ""], got


def test_a_sessions_own_reply_carries_its_label():
    reply = {"key": "a:shop:1", "at": time.time() - 250, "who": "agent", "session": "shop", "session_id": "id-shop",
             "session_label": "idempotent checkout", "via": "report", "text": "The header is in.", "cut": False, "turn_id": None, "folded": []}

    async def act(page, stub):
        await until(page, "!!document.querySelector('#talk li.agentwords')")
        return await page.eval("(li => [li.querySelector('.about').textContent, li.querySelector('.sr').textContent])(document.querySelector('#talk li.agentwords'))")
    got = run(labelled(("billing", "shop")), act, history=[reply])
    assert got == ["idempotent checkout", "shop, about idempotent checkout: "], got


def test_a_long_label_stays_one_compact_line_inside_its_bubble():
    async def act(page, stub):
        stub.status["talk"][0].update(session_label=LABELS["tide"], session_id="id-tide")
        await page.eval("__fresh()")
        return await page.eval("""(li => { const chip = li.querySelector('.about'), r = chip.getBoundingClientRect(), b = li.getBoundingClientRect();
            return [chip.textContent, r.height < 26, r.right <= b.right + 0.5, getComputedStyle(chip).whiteSpace]; })(document.querySelector('#talk > li'))""")
    text, short, inside, wrap = run(labelled(), act)
    assert text == LABELS["tide"] and short and inside and wrap == "nowrap", (text, short, inside, wrap)


def test_the_sessions_manager_shows_each_label_under_the_name():
    async def act(page, stub):
        await page.eval("openSessionsManager(); true")
        await until(page, "!!document.querySelector('#mgr-list .mrow[data-key=\"id-billing\"] .mlabel')")
        return await page.eval("""(r => [r.querySelector('.mlabel').textContent, r.querySelector('.mname').getAttribute('aria-label')])
            (document.querySelector('#mgr-list .mrow[data-key="id-billing"]'))""")
    got = run(labelled(), act, manager={"departed": []})
    assert got == ["retry contract for charges", "billing, retry contract for charges, Claude, idle, Watching"], got


def test_a_line_about_several_sessions_carries_each_ones_label_from_its_row():
    """A turn about two sessions has `about` only: each id's row label is a chip. One with no `session_label` but one
    session in `about` takes that row's label too."""
    async def act(page, stub):
        stub.status["talk"][0].update(about=["id-billing", "id-shop"])
        stub.status["talk"][0].pop("session_label"), stub.status["talk"][0].pop("session_id")
        stub.status["talk"][1].pop("session_label"), stub.status["talk"][1].pop("session_id")
        await page.eval("__fresh()")
        return await page.eval("[...document.querySelectorAll('#talk > li')].slice(0, 2).map(li => [...li.querySelectorAll('.about')].map(c => c.textContent))")
    got = run(labelled(), act)
    assert got == [["retry contract for charges", "idempotent checkout"], ["retry contract for charges"]], got


def test_a_voice_line_about_a_session_carries_its_label():
    async def act(page, stub):
        stub.status["voice_lines"] = [{"id": 1, "kind": "quiet", "line": "Keeping docs quiet.", "session_id": "id-docs", "session_label": "readme pass"},
                                      {"id": 2, "kind": "unsent", "line": "Not sent: nothing was said."}]
        await page.eval("__fresh()")
        return await page.eval("""[...document.querySelectorAll('#voicelines li')].map(li => { const c = li.querySelector('.about');
            return [c ? c.textContent : '', li.textContent, c ? c.getBoundingClientRect().left < li.getBoundingClientRect().left + 2 : null]; })""")
    got = run(labelled(), act)
    # the line's own words still begin it (what a screen reader hears first, and what the hub's e2e reads); the chip is
    # drawn before them
    assert got == [["readme pass", "Keeping docs quiet. About readme pass.", True], ["", "Not sent: nothing was said.", None]], got


def test_a_row_label_that_changes_reaches_the_lines_already_drawn():
    """Lines about a session with no `session_label` of their own take its row's label: a new label redraws them, though
    the conversation itself did not change."""
    async def act(page, stub):
        for t in stub.status["talk"]:
            t.pop("session_label", None), t.pop("session_id", None)
        await page.eval("__fresh()")
        before = await page.eval("(document.querySelector('#talk > li .about') || {}).textContent || ''")
        stub.status["sessions"][0]["label"] = "retry contract, second pass"
        await page.eval("__fresh()")
        return before, await page.eval("(document.querySelector('#talk > li .about') || {}).textContent || ''")
    before, after = run(labelled(), act)
    assert before == "retry contract for charges" and after == "retry contract, second pass", (before, after)
