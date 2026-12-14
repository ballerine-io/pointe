"""The sessions in focus on the page (ui.html, ui_sessions.html): the mode control's three
states, the column's rows in focus and out of it, and the conversation that shows only the turns about the focus, the
newest exchange, and in Some sessions each line's session. A Mac that sends no `focus` and no `about` draws as before.
Headless Chrome against the stub Mac (tests/page_rig.py); skipped where that Chrome is not installed. Names are made up.

uv run --locked pytest -q tests/test_focus_page.py --runslow
"""

import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, fixture, focus_fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

MODES = "[...document.querySelectorAll('#modesec .seg button')].filter(b => !b.hidden).map(b => [b.textContent, b.getAttribute('aria-pressed')])"
# each line: [its session label, its words, what a screen reader hears first]
TALK = """[...document.querySelectorAll('#talk > li:not(.empty)')].map(li => { const c = li.cloneNode(true);
  const label = (c.querySelector('.about') || {}).textContent || '', sr = (c.querySelector('.sr') || {}).textContent || '';
  for (const x of c.querySelectorAll('.about, .sr, .badges')) x.remove(); return [label, c.textContent, sr]; })"""


def run(status: dict, act):
    async def go():
        stub = await StubMac().start()
        stub.status = status
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.eval("__fresh()")
                return await act(page, stub)
        finally:
            await stub.stop()
    return asyncio.run(go())


def test_the_mode_control_shows_all_one_and_some_sessions_from_the_focus():
    async def act(page, stub):
        out = {}
        for focus in ((), ("billing",), ("billing", "shop")):
            stub.status = focus_fixture(focus)
            await page.eval("__fresh()")
            out[len(focus)] = [await page.eval(MODES), await page.eval("document.getElementById('modehelp').textContent")]
        return out
    got = run(focus_fixture(), act)
    assert got[0][0] == [["All sessions", "true"], ["One session", "false"], ["Some sessions", "false"]], got[0]
    assert got[1][0] == [["All sessions", "false"], ["One session", "true"], ["Some sessions", "false"]], got[1]
    assert got[2][0] == [["All sessions", "false"], ["One session", "false"], ["Some sessions · 2", "true"]], got[2]
    assert got[2][1] == "You hear and see only the sessions in focus. When it is not clear which one you mean, Pointe asks."


def test_a_mac_without_focus_sets_keeps_the_two_modes():
    """A status with no `focus` (a Mac before focus sets): the control is the two modes it always was."""
    async def act(page, stub):
        return await page.eval(MODES)
    got = run(fixture(sessions=3, connected=True), act)
    assert got == [["All sessions", "true"], ["One session", "false"]], got


def test_the_three_states_fit_the_column_with_their_words_whole():
    async def act(page, stub):
        return await page.eval("(() => { const s = document.querySelector('#modesec .seg'); return [s.scrollWidth, s.clientWidth,"
                               " [...s.querySelectorAll('button')].map(b => b.scrollWidth <= b.clientWidth)]; })()")
    scroll, width, whole = run(focus_fixture(("billing", "shop", "docs", "harbor", "tide", "lantern")), act)
    assert scroll <= width and all(whole), (scroll, width, whole)


def test_some_sessions_with_fewer_than_two_in_focus_opens_the_manager_to_pick_them():
    async def act(page, stub):
        await page.eval("document.getElementById('m-some').click(); true")
        await until(page, "document.getElementById('mgrsheet').classList.contains('open')")
        return await page.eval("[mgr.selecting, [...mgr.picked], !document.getElementById('mgr-selbar').hidden,"
                               " document.getElementById('mgr-focus').textContent]")
    selecting, picked, bar, focus = run(focus_fixture(("billing",)), act)
    assert selecting and picked == ["id-billing"] and bar and focus == "Focus on 1"


def test_rows_out_of_focus_are_quieter_by_colour_never_by_opacity():
    async def act(page, stub):
        return await page.eval("""(() => Object.fromEntries([...document.querySelectorAll('#list .s')].map(r => [r.querySelector('.nm').textContent,
            [r.classList.contains('on'), r.classList.contains('dim'), getComputedStyle(r).opacity, getComputedStyle(r.querySelector('.nm')).color]])))()""")
    got = run(focus_fixture(("billing", "shop")), act)
    assert got["billing"][:2] == [True, False] and got["shop"][:2] == [True, False], got
    assert got["docs"][:2] == [False, True] and got["tide"][:2] == [False, True], got
    assert all(v[2] == "1" for v in got.values()), "quieter by colour, never by opacity (ux-review-web.md M1)"
    assert got["docs"][3] != got["billing"][3]


def test_in_some_sessions_the_conversation_shows_their_turns_each_with_its_session():
    async def act(page, stub):
        return await page.eval(TALK)
    got = run(focus_fixture(("billing", "shop")), act)
    assert [g[:2] for g in got] == [["billing", "billing, run the retry tests"], ["billing", "Sent to billing."],
                                    ["shop", "shop, accept an idempotency key"], ["shop", "Sent to shop."],
                                    ["", "how long until the deploy window?"], ["", "Forty minutes."]], got
    assert [g[2] for g in got[:2]] + [got[-1][2]] == ["You, about billing: ", "Pointe, about billing: ", "Pointe: "], got


def test_in_one_session_lines_carry_no_label_and_all_sessions_shows_every_turn_again():
    async def act(page, stub):
        one = await page.eval(TALK)
        await page.eval("document.getElementById('m-orchestrator').click(); true")
        await until(page, "document.querySelectorAll('#talk > li').length === 8")
        return one, await page.eval(TALK), (await stub.posted("/voice/mode", 1))[0]
    one, every, posted = run(focus_fixture(("billing",)), act)
    assert [g[:2] for g in one] == [["", "billing, run the retry tests"], ["", "Sent to billing."], ["", "how long until the deploy window?"],
                                    ["", "Forty minutes."]], one
    assert [t for _, t, _ in every] == ["billing, run the retry tests", "Sent to billing.", "what is docs doing?", "docs finished the README pass.",
                                     "shop, accept an idempotency key", "Sent to shop.", "how long until the deploy window?", "Forty minutes."], every
    assert posted == {"mode": "orchestrator"}


def test_the_newest_untagged_exchange_leaves_the_view_when_the_next_one_begins():
    async def act(page, stub):
        before = [t for _, t, _ in await page.eval(TALK)]
        stub.status["talk"].append({**stub.status["talk"][0], "id": 19, "text": "billing, and the docs too", "at": stub.status["talk"][-1]["at"] + 5})
        await page.eval("__fresh()")
        return before, [t for _, t, _ in await page.eval(TALK)]
    before, after = run(focus_fixture(("billing",)), act)
    assert "Forty minutes." in before and "Forty minutes." not in after and after[-1] == "billing, and the docs too", (before, after)


def test_a_mac_that_does_not_tag_its_turns_shows_every_turn_in_one_session():
    """Session mode from a Mac before tagged turns: nothing to filter by, so every turn shows, as it always did."""
    async def act(page, stub):
        return await page.eval(TALK)
    status = fixture(sessions=3, connected=True, talk=6)
    status["mode"] = "session"
    got = run(status, act)
    assert len(got) == 6 and all(label == "" for label, _, _ in got), got


def test_a_line_made_of_several_sessions_updates_shows_only_when_all_of_them_are_in_focus():
    """Pointe's one line about several sessions (`several`) was written by a model and cannot be cut to the focus."""
    def with_batch(focus):
        s = focus_fixture(focus)
        last = s["talk"][-1]
        s["talk"].append({**last, "id": 19, "who": "bot", "text": "Two updates: billing passed, shop is migrating.",
                          "about": ["id-billing", "id-shop"], "several": True, "at": last["at"] + 1})
        return s

    async def act(page, stub):
        return [t for _, t, _ in await page.eval(TALK)]
    assert "Two updates: billing passed, shop is migrating." not in run(with_batch(("billing",)), act)
    assert "Two updates: billing passed, shop is migrating." in run(with_batch(("billing", "shop")), act)
