"""A session's history on the page (ui_sessions.html talkView): in One session and Some
sessions the conversation is the turns about the focus merged by time with the sessions' own words from /voice/history
(a reply, a prompt typed in its terminal), a reply Pointe reported shown once with Pointe's words folded under it,
older pages on scroll, Show all for a cut entry, and History from the manager without changing the focus. A Mac with no
/voice/history shows the live turns only. Headless Chrome against the stub Mac (tests/page_rig.py). Names are made up.

uv run --locked pytest -q tests/test_history_page.py --runslow
"""

import asyncio
import copy
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, focus_fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

NOW = time.time()  # focus_fixture's turns are timed from its call: entries placed between them are moved onto them (at())
REPLY = {"key": "a:billing:2", "at": NOW - 590, "who": "agent", "session": "billing", "session_id": "id-billing", "via": "report",
         "text": "All 42 retry tests pass.\n```\npytest -q tests/retry\n```", "cut": False, "turn_id": None,
         "folded": [{"who": "pointe", "text": "billing: all 42 retry tests pass.", "turn_id": 12}]}
TYPED = {"key": "t:shop:1", "at": NOW - 300, "who": "terminal", "session": "shop", "session_id": "id-shop", "via": "terminal",
         "text": "add the header to the charge client", "cut": False, "turn_id": None, "folded": []}
OLD = [{"key": f"c:{i}", "at": NOW - 90000 + i, "who": "you" if i % 2 == 0 else "pointe", "session": "billing", "session_id": "id-billing",
        "via": "voice", "text": f"older line {i}", "cut": False, "turn_id": i, "folded": []} for i in range(40)]
LONG = {"key": "a:billing:1", "at": NOW - 80000, "who": "agent", "session": "billing", "session_id": "id-billing", "via": "report",
        "text": "the start of a long reply", "whole": "the start of a long reply, and all the rest of it", "cut": True, "turn_id": None, "folded": []}
# each line: its kind of bubble, its visible words (no screen-reader prefix, no label), its label
LINES = """[...document.querySelectorAll('#talk > li')].map(li => { const c = li.cloneNode(true);
  const label = (c.querySelector('.about') || {}).textContent || '';
  for (const x of c.querySelectorAll('.about, .sr, .badges, details')) x.remove();
  return [li.className.replace(/ ?(enter|gap|fixable)/g, ''), c.textContent.trim(), label]; })"""


def at(status: dict, history):
    """The entries' times against the status's own turns, so a slow start does not reorder them: each keeps its offset
    from NOW, applied to the time the fixture was made (turn 11 is 600 s before it)."""
    made = status["talk"][0]["at"] + 600 if status.get("talk") else NOW
    return [{**e, "at": e["at"] - NOW + made} for e in history] if history else history


def run(status: dict, history, act, manager=None):
    async def go():
        stub = await StubMac().start()
        stub.status, stub.history, stub.manager = status, at(status, history), manager
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.eval("__fresh()")
                return await act(page, stub)
        finally:
            await stub.stop()
    return asyncio.run(go())


def test_the_sessions_own_words_merge_by_time_and_a_reported_reply_shows_once():
    async def act(page, stub):
        await until(page, "!!document.querySelector('#talk li.agentwords')")
        return await page.eval(LINES), await page.eval("[...document.querySelectorAll('#talk details.folded')].map(d => d.textContent)"), \
            await page.eval("[...document.querySelectorAll('#talk li.agentwords pre')].map(p => p.textContent)")
    lines, folded, code = run(focus_fixture(("billing", "shop")), [REPLY, TYPED], act)
    assert lines == [["you", "billing, run the retry tests", "billing"],
                     ["agentwords", "billingAll 42 retry tests pass.\npytest -q tests/retry", ""],
                     ["agentwords", "shopIn its terminaladd the header to the charge client", ""],
                     ["you", "shop, accept an idempotency key", "shop"], ["bot", "Sent to shop.", "shop"],
                     ["you", "how long until the deploy window?", ""], ["bot", "Forty minutes.", ""]], lines
    assert folded == ["Pointe saidbilling: all 42 retry tests pass."], "Pointe's report folds under the reply, and its live turn is not drawn twice"
    assert code == ["pytest -q tests/retry"], "a code fence is drawn as code"


def test_only_the_sessions_in_focus_are_asked_for():
    async def act(page, stub):
        await until(page, "!!document.querySelector('#talk li.agentwords')")
        return stub.history_asks
    asks = run(focus_fixture(("shop", "billing")), [REPLY, TYPED], act)
    assert asks and all(a["sessions"] == "id-billing,id-shop" and a["limit"] == "30" for a in asks), asks


def test_older_pages_load_at_the_top_and_the_reading_place_stays():
    async def act(page, stub):
        await until(page, "!!document.getElementById('history-earlier')")
        first = await page.eval("document.querySelectorAll('#talk > li').length")
        line = await page.eval("[...document.querySelectorAll('#talk > li')].find(li => li.textContent.includes('older line 20'))"
                               ".getBoundingClientRect().top")
        await page.eval("document.getElementById('history-earlier').click(); true")
        await until(page, "[...document.querySelectorAll('#talk > li')].some(li => li.textContent.includes('older line 0'))")
        after = await page.eval("[...document.querySelectorAll('#talk > li')].find(li => li.textContent.includes('older line 20'))"
                                ".getBoundingClientRect().top")
        return first, await page.eval("document.querySelectorAll('#talk > li').length"), line, after, \
            await page.eval("!!document.getElementById('history-earlier')"), [a.get("before") for a in stub.history_asks]
    first, now, line, after, more, befores = run(focus_fixture(("billing",)), copy.deepcopy(OLD), act)
    assert now > first and not more, (first, now, more)
    assert "10" in befores, befores
    assert abs(after - line) < 2, f"the line read moved {after - line:.0f} px when the older page came"


def test_show_all_fetches_a_cut_entry_whole():
    async def act(page, stub):
        await until(page, "!!document.querySelector('#talk .showall')")
        await page.eval("document.querySelector('#talk .showall').click(); true")
        await until(page, "[...document.querySelectorAll('#talk li')].some(li => li.textContent.includes('all the rest of it'))")
        return stub.history_asks[-1], await page.eval("!!document.querySelector('#talk .showall')")
    asked, still = run(focus_fixture(("billing",)), [LONG], act)
    assert asked == {"entry": "a:billing:1"} and not still


def test_history_from_the_manager_shows_one_session_without_changing_the_focus():
    async def act(page, stub):
        await page.eval("openSessionsManager(); true")
        await until(page, "!!document.querySelector('#mgr-list .mrow[data-key=\"id-docs\"] .mmore')")
        await page.eval("document.querySelector('#mgr-list .mrow[data-key=\"id-docs\"] .mmore').click(); true")
        await until(page, "!!document.querySelector('#mgr-list .mmenu [data-fid=\"history\"]')")
        await page.eval("document.querySelector('#mgr-list .mmenu [data-fid=\"history\"]').click(); true")
        await until(page, "!document.getElementById('viewing').hidden")
        await page.eval("__fresh()")
        viewing = [await page.eval("document.getElementById('viewing').textContent"), await page.eval(LINES)]
        await page.eval("document.getElementById('viewing-back').click(); true")
        await page.eval("__fresh()")
        back = [await page.eval("document.getElementById('viewing').hidden"), len(await page.eval(LINES))]
        return viewing, back, [p for p, _, _ in stub.posts]
    viewing, back, posts = run(focus_fixture(("billing",)), [], act, manager={"departed": []})
    assert viewing[0] == "Viewing docs's history.Back", viewing[0]
    assert [line[1] for line in viewing[1]] == ["what is docs doing?", "docs finished the README pass."], viewing[1]
    assert back == [True, 4], "Back: the focus's conversation again"
    assert not {"/voice/focus", "/voice/switch", "/voice/mode"} & set(posts), posts


def test_a_mac_without_history_shows_the_focus_live_turns_and_offers_no_history():
    async def act(page, stub):
        await asyncio.sleep(0.8)
        await page.eval("openSessionsManager(); true")
        await until(page, "!!document.querySelector('#mgr-list .mrow .mmore')")
        await page.eval("document.querySelector('#mgr-list .mrow .mmore').click(); true")
        await until(page, "!!document.querySelector('#mgr-list .mmenu')")
        return await page.eval(LINES), await page.eval("!!document.getElementById('history-earlier')"), \
            await page.eval("[...document.querySelectorAll('#mgr-list .mmenu button')].map(b => b.textContent)")
    lines, loader, menu = run(focus_fixture(("billing",)), None, act, manager={"departed": []})
    assert [line[1] for line in lines] == ["billing, run the retry tests", "Sent to billing.", "how long until the deploy window?", "Forty minutes."]
    assert not loader and "History" not in menu, menu


def test_an_entry_from_an_earlier_call_with_a_live_turns_number_is_kept():
    """Turn numbers start again when Pointe restarts: an entry is the live turn only when it is also at its time."""
    async def act(page, stub):
        await until(page, "[...document.querySelectorAll('#talk li')].some(li => li.textContent.includes('from yesterday'))")
        return await page.eval(LINES)
    earlier = {"key": "c:old:11", "at": NOW - 86400, "who": "you", "session": "billing", "session_id": "id-billing", "via": "voice",
               "text": "a line from yesterday", "cut": False, "turn_id": 11, "folded": []}
    old_report = {**REPLY, "key": "a:billing:0", "at": NOW - 86000, "text": "Yesterday's reply.",
                  "folded": [{"who": "pointe", "text": "billing: yesterday's reply.", "turn_id": 12}]}
    lines = run(focus_fixture(("billing",)), [earlier, old_report], act)
    words = [line[1] for line in lines]
    assert words[:4] == ["a line from yesterday", "billingYesterday's reply.", "billing, run the retry tests", "Sent to billing."], words


def test_a_new_exchange_ends_a_sessions_history_view_and_back_gives_the_focus_to_the_conversation():
    async def act(page, stub):
        await page.eval("viewHistory({id: 'id-docs', name: 'docs'}); true")
        await until(page, "!document.getElementById('viewing').hidden")
        await page.eval("document.getElementById('viewing-back').focus(); document.getElementById('viewing-back').click(); true")
        back = await page.eval("[document.getElementById('viewing').hidden, document.activeElement.id]")
        await page.eval("viewHistory({id: 'id-docs', name: 'docs'}); true")
        await until(page, "!document.getElementById('viewing').hidden")
        last = stub.status["talk"][-1]
        stub.status["talk"].append({**last, "id": 19, "who": "user", "text": "and the deploy?", "about": [], "at": last["at"] + 5})
        await until(page, "document.getElementById('viewing').hidden", timeout=5)
        return back, [line[1] for line in await page.eval(LINES)][-1]
    back, newest = run(focus_fixture(("billing",)), [], act)
    assert back == [True, "talk"], back
    assert newest == "and the deploy?", "what was just said is in view: a new exchange ends the history view"


def test_when_a_history_view_ends_by_itself_the_keyboard_goes_to_the_conversation():
    async def act(page, stub):
        await page.eval("viewHistory({id: 'id-docs', name: 'docs'}); document.getElementById('viewing-back').focus(); true")
        await until(page, "document.activeElement.id === 'viewing-back'")
        last = stub.status["talk"][-1]
        stub.status["talk"].append({**last, "id": 19, "who": "user", "text": "and the deploy?", "about": [], "at": last["at"] + 5})
        await until(page, "document.getElementById('viewing').hidden", timeout=5)
        return await page.eval("document.activeElement.id")
    assert run(focus_fixture(("billing",)), [], act) == "talk"
