"""The Sessions manager on the page (ui_sessions.html): every session by machine with its
agent, state, last activity, watch, focus and quiet marks; the row's menu; the sessions that left the voice with Reopen
and Forget; select mode and its bar; two clicks for Disconnect and Forget, and Escape never confirms; the empty state;
the narrow layout; and a Mac from before the manager. Headless Chrome against the stub Mac (tests/page_rig.py); skipped
where that Chrome is not installed. Every name is made up.

uv run --locked pytest -q tests/test_sessions_manager_page.py --runslow
"""

import asyncio
import copy
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, fixture, focus_fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

DEPARTED = {"departed": [{"id": "id-lantern-old", "name": "lantern-old", "harness": "claude-code", "machine": "", "left_at": time.time() - 3600,
                          "can_reopen": True, "reopen": "-|claude-code|c9"},
                         {"id": "id-orchard", "name": "orchard", "harness": "codex", "machine": "", "left_at": time.time() - 7200,
                          "can_reopen": False}]}
ROWS = """[...document.querySelectorAll('#mgr-list > *')].map(r => r.classList.contains('mgh') ? '@' + r.textContent
  : r.dataset.key === '@empty' ? 'empty' : r.dataset.key)"""
ROW = "document.querySelector('#mgr-list .mrow[data-key=\"{key}\"]')"


def row(key: str) -> str:
    return ROW.format(key=key)


def run(status: dict, act, manager=None, size=(1440, 900), history=()):
    async def go():
        stub = await StubMac().start()
        stub.status, stub.manager = status, copy.deepcopy(manager)
        stub.history = list(history) if history is not None else None
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": size[0], "height": size[1], "deviceScaleFactor": 1, "mobile": False})
                await page.eval("__fresh()")
                await page.eval("document.getElementById('m-manage').click(); true")
                await until(page, "document.getElementById('mgrsheet').classList.contains('open')")
                await asyncio.sleep(0.3)
                return await act(page, stub)
        finally:
            await stub.stop()
    return asyncio.run(go())


async def menu(page, key: str) -> list[str]:
    await page.eval(f"{row(key)}.querySelector('.mmore').click(); true")
    await until(page, f"!!{row(key)}.querySelector('.mmenu')")
    return await page.eval(f"[...{row(key)}.querySelectorAll('.mmenu button')].map(b => b.textContent)")


def test_sessions_by_machine_with_what_needs_you_first_then_the_ones_that_left():
    async def act(page, stub):
        return await page.eval(ROWS)
    status = focus_fixture(("billing",), machines=2)
    status["sessions"][4]["waiting"], status["sessions"][4]["request"], status["sessions"][4]["request_id"] = True, "Bash(make)", "p4"
    got = run(status, act, DEPARTED)
    assert got[0].startswith("@studiothis Mac") and got[1:4] == ["id-tide", "id-billing", "id-docs"], got
    assert got[4].startswith("@devbox") and got[5:8] == ["id-harbor", "id-shop", "id-lantern"], got
    assert got[8:] == ["@Left the voice", "left:id-lantern-old", "left:id-orchard"], got


def test_one_machine_has_no_header():
    async def act(page, stub):
        return await page.eval(ROWS)
    got = run(focus_fixture(("billing",)), act, {"departed": []})
    assert not [r for r in got if r.startswith("@")], got


def test_a_row_says_its_agent_state_last_activity_watch_focus_and_quiet():
    async def act(page, stub):
        out = {}
        for key in ("id-billing", "id-shop", "id-docs", "id-harbor"):
            out[key] = await page.eval(f"""(r => [r.querySelector('.hmark').textContent, r.querySelector('.mstate').textContent,
                r.querySelector('.mwhen').textContent, r.querySelector('.mwatch').textContent, r.querySelector('.mnote').textContent,
                r.querySelector('.fdot').classList.contains('on'), getComputedStyle(r.querySelector('.mname')).color,
                r.querySelector('.mname').getAttribute('aria-label')])({row(key)})""")
        return out
    got = run(focus_fixture(("billing", "shop")), act, {"departed": []})
    assert got["id-billing"][:6] == ["Claude", "idle", "now", "Watching", "", True], got["id-billing"]
    assert got["id-shop"][:6] == ["Codex", "working", "2 min ago", "", "", True], got["id-shop"]
    assert got["id-docs"][:6] == ["Claude", "idle", "41 min ago", "", "kept quiet", False], got["id-docs"]
    assert got["id-harbor"][1] == "needs you" and got["id-harbor"][5] is False
    assert got["id-docs"][6] != got["id-billing"][6], "a row out of focus is quieter, by colour"
    assert got["id-billing"][7] == "billing, Claude, idle, in focus, Watching", got["id-billing"][7]
    assert got["id-harbor"][7] == "harbor, OpenCode, needs you: Asked which branch to use.", got["id-harbor"][7]


def test_a_click_on_a_row_focuses_on_it_and_the_manager_closes():
    async def act(page, stub):
        await page.eval(f"{row('id-docs')}.querySelector('.mname').click(); true")
        return (await stub.posted("/voice/switch", 1))[0], await page.eval("document.getElementById('mgrsheet').classList.contains('open')")
    posted, still = run(focus_fixture(("billing",)), act, {"departed": []})
    assert posted == {"name": "docs"} and not still


def test_select_two_and_focus_on_them():
    async def act(page, stub):
        await page.eval("document.getElementById('mgr-select').click(); true")
        for key in ("id-docs", "id-harbor"):
            await page.eval(f"{row(key)}.querySelector('input[type=checkbox]').click(); true")
        bar = await page.eval("[document.getElementById('mgr-count').textContent, document.getElementById('mgr-focus').textContent,"
                              " document.getElementById('mgr-focus').disabled, document.getElementById('mgr-cut').textContent]")
        await page.eval("document.getElementById('mgr-focus').click(); true")
        posted = (await stub.posted("/voice/focus", 1))[0]
        await until(page, "!document.getElementById('mgrsheet').classList.contains('open')")
        await page.eval("__fresh()")
        return bar, posted, await page.eval("document.getElementById('m-some').textContent")
    bar, posted, some = run(focus_fixture(()), act, {"departed": []})
    assert bar == ["2 selected", "Focus on 2", False, "Disconnect 2"], bar
    assert posted == {"action": "set", "sessions": ["id-docs", "id-harbor"]}, posted
    assert some == "Some sessions · 2"


def test_disconnect_n_taken_back_within_its_0_7_s_takes_a_click_again():
    """A tick while its yes is held takes the question back: Disconnect N stayed disabled for good."""
    async def act(page, stub):
        cut = "document.getElementById('mgr-cut')"
        await page.eval("document.getElementById('mgr-select').click(); true")
        for key in ("id-docs", "id-harbor"):
            await page.eval(f"{row(key)}.querySelector('input[type=checkbox]').click(); true")
        await page.eval(f"{cut}.click(); {row('id-tide')}.querySelector('input[type=checkbox]').click(); true")
        await until(page, f"!{cut}.disabled", timeout=3)
        back = await page.eval(f"{cut}.textContent")
        await page.eval(f"{cut}.click(); true")
        return back, await page.eval(f"{cut}.textContent")
    back, asked = run(focus_fixture(()), act, {"departed": []})
    assert back == "Disconnect 3" and asked == "Yes, disconnect 3", (back, asked)


def test_a_cmd_click_starts_select_mode_and_ticks_the_row():
    async def act(page, stub):
        await page.eval(f"{row('id-shop')}.dispatchEvent(new MouseEvent('click', {{bubbles: true, metaKey: true}})); true")
        return await page.eval("[mgr.selecting, [...mgr.picked]]"), [p for p, _, _ in stub.posts]
    (selecting, picked), posts = run(focus_fixture(()), act, {"departed": []})
    assert selecting and picked == ["id-shop"] and "/voice/switch" not in posts


def test_focus_on_more_than_six_is_disabled_with_its_reason():
    async def act(page, stub):
        await page.eval("document.getElementById('mgr-select').click(); true")
        await page.eval("for (const b of document.querySelectorAll('#mgr-list input[type=checkbox]')) b.click(); true")
        return await page.eval("[document.getElementById('mgr-focus').textContent, document.getElementById('mgr-focus').disabled,"
                               " document.getElementById('mgr-why').textContent]")
    status = focus_fixture(())
    status["sessions"].append({**status["sessions"][5], "name": "beacon", "id": "id-beacon"})
    got = run(status, act, {"departed": []})
    assert got == ["Focus on 7", True, "A focus holds 6: untick 1."], got


def test_disconnect_takes_two_clicks_and_escape_never_confirms():
    async def act(page, stub):
        await menu(page, "id-docs")
        await page.eval(f"{row('id-docs')}.querySelector('[data-fid=\"cut\"]').click(); true")
        await until(page, f"{row('id-docs')}.querySelector('.mask').textContent !== ''")
        asked = [await page.eval(f"{row('id-docs')}.querySelector('.mask').textContent"),
                 await page.eval(f"{row('id-docs')}.querySelector('[data-fid=\"cut\"]').textContent")]
        await page.eval(f"{row('id-docs')}.querySelector('[data-fid=\"cut\"]').focus(); true")
        await page.cdp("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
        await page.cdp("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
        await asyncio.sleep(0.4)
        escaped = [await page.eval(f"!{row('id-docs')}.querySelector('.mmenu')"), await page.eval("document.activeElement.dataset.fid"),
                   await page.eval("document.getElementById('mgrsheet').classList.contains('open')"), sum(p == "/voice/disconnect" for p, _, _ in stub.posts)]
        await menu(page, "id-docs")
        await page.eval(f"{row('id-docs')}.querySelector('[data-fid=\"cut\"]').click(); true")
        await until(page, f"!{row('id-docs')}.querySelector('[data-fid=\"cut\"]').disabled && {row('id-docs')}.querySelector('.mask').textContent !== ''", timeout=3)
        await page.eval(f"{row('id-docs')}.querySelector('[data-fid=\"cut\"]').click(); true")
        return asked, escaped, (await stub.posted("/voice/disconnect", 1))[0]
    asked, escaped, posted = run(focus_fixture(()), act, {"departed": []})
    assert asked == ["Disconnect docs from the voice? It keeps running in its terminal.", "Yes, disconnect"], asked
    assert escaped == [True, "more", True, 0], "Escape closes the menu, gives the focus back to ⋯, and disconnects nothing"
    assert posted == {"name": "docs"}


def test_a_disconnect_asked_again_before_the_page_draws_waits_its_own_0_7_s_then_takes_the_click():
    """Escape, then ⋯ and Disconnect before the next poll draws the page: the new yes came on with the old one's time
    and ignored the click it then took."""
    async def act(page, stub):
        cut = f"{row('id-docs')}.querySelector('[data-fid=\"cut\"]')"
        await menu(page, "id-docs")
        await page.eval(f"{cut}.click(); true")
        await until(page, f"!{cut}.disabled", timeout=3)
        # in one task, so no poll draws the page between them: Escape takes the yes away, ⋯ and Disconnect ask again
        await page.eval(f"{cut}.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Escape', bubbles: true}}));"
                        f" {row('id-docs')}.querySelector('.mmore').click(); {cut}.click(); window.__asked = performance.now(); true")
        await until(page, f"!{cut}.disabled", timeout=3)
        waited = await page.eval("performance.now() - __asked")
        await page.eval(f"{cut}.click(); true")
        return waited, await stub.posted("/voice/disconnect", 1)
    waited, posted = run(focus_fixture(()), act, {"departed": []})
    assert waited >= 700 and posted == [{"name": "docs"}], (waited, posted)


def test_forget_takes_two_clicks_and_reopen_asks_the_mac_to_reopen():
    async def act(page, stub):
        forget = f"{row('left:id-orchard')}.querySelector('[data-fid=\"forget\"]')"
        await page.eval(f"{forget}.click(); true")
        await until(page, f"{forget}.textContent === 'Yes, forget' && !{forget}.disabled", timeout=3)
        first = [sum(p == "/voice/forget" for p, _, _ in stub.posts), await page.eval(f"{row('left:id-orchard')}.querySelector('.mask').textContent")]
        await page.eval(f"{forget}.click(); true")
        posted = (await stub.posted("/voice/forget", 1))[0]
        await until(page, f"!{row('left:id-orchard')}")
        await page.eval(f"{row('left:id-lantern-old')}.querySelector('[data-fid=\"reopen\"]').click(); true")
        return first, posted, (await stub.posted("/voice/add-sessions", 1))[0], await page.eval(f"!{row('left:id-orchard')}?.querySelector('[data-fid=\"reopen\"]')")
    first, posted, reopened, _ = run(focus_fixture(()), act, DEPARTED)
    assert first == [0, "Forget orchard? Pointe drops the name it kept and its notes. The session's own record stays."], first
    assert posted == {"id": "id-orchard"} and reopened == {"reopen": "-|claude-code|c9"}


def test_the_menu_adds_to_focus_keeps_quiet_and_moves_by_arrow_keys():
    async def act(page, stub):
        items = await menu(page, "id-docs")
        first = await until(page, "document.activeElement.getAttribute('role') === 'menuitem' && document.activeElement.textContent")
        for key in ("ArrowDown", "ArrowDown"):
            await page.cdp("Input.dispatchKeyEvent", {"type": "keyDown", "key": key, "code": key})
        moved = await page.eval("document.activeElement.textContent")
        await page.eval(f"{row('id-docs')}.querySelector('[data-fid=\"quiet\"]').click(); true")
        quiet = (await stub.posted("/voice/quiet", 1))[0]
        await menu(page, "id-tide")
        await page.eval(f"{row('id-tide')}.querySelector('[data-fid=\"focus\"]').click(); true")
        return items, first, moved, quiet, (await stub.posted("/voice/focus", 1))[0]
    items, first, moved, quiet, focus = run(focus_fixture(("billing",)), act, {"departed": []})
    assert items == ["Add to focus", "History", "Rename", "Stop keeping quiet", "Tell me when done", "Disconnect"], items
    assert first == "Add to focus" and moved == "Rename"
    assert quiet == {"session": "id-docs", "on": False} and focus == {"action": "add", "sessions": ["id-tide"]}


def test_rename_in_the_row_posts_the_new_name_and_the_manager_stays_open():
    async def act(page, stub):
        await menu(page, "id-docs")
        await page.eval(f"{row('id-docs')}.querySelector('[data-fid=\"rename\"]').click(); true")
        await until(page, "document.activeElement.dataset.fid === 'rename'")
        await page.eval("document.activeElement.value = 'docs-site'; true")
        await page.cdp("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13})
        return (await stub.posted("/voice/rename", 1))[0], await page.eval("document.getElementById('mgrsheet').classList.contains('open')")
    posted, still = run(focus_fixture(()), act, {"departed": []})
    assert posted == {"name": "docs", "new_name": "docs-site"} and still


def test_no_sessions_says_so_with_the_two_ways_to_get_one():
    async def act(page, stub):
        return await page.eval("[document.querySelector('.mgr-empty').textContent, [...document.querySelectorAll('#mgr-foot button')].map(b => b.textContent)]")
    status = focus_fixture(())
    status.update(sessions=[], talk=[], attention=[])
    got = run(status, act, {"departed": []})
    assert got == ["◌No sessions on the voice yetStart one here, or add a session you already run.", ["New session", "Add sessions"]], got


def test_on_a_phone_the_manager_fills_the_screen_and_a_name_of_28_characters_is_whole():
    """Its 44 px targets are checked with every other control's (test_ui_layout.py)."""
    async def act(page, stub):
        # its laid-out height: the opening animation scales it to 0.98 for 0.3 s, longer on a busy runner
        box = await page.eval("(b => [b.offsetHeight, innerHeight])(document.querySelector('#mgrsheet .sheetbox'))")
        name = await page.eval(f"(n => [n.textContent, n.scrollHeight <= n.clientHeight + 1])({row('id-0123456789abcdefghijklmnopq')}.querySelector('.mname'))")
        return box, name
    status = focus_fixture(())
    status["sessions"][5].update(name="0123456789abcdefghijklmnopqr", id="id-0123456789abcdefghijklmnopq")
    box, name = run(status, act, {"departed": []}, size=(390, 844))
    assert box[0] >= box[1] - 1, box
    assert name == ["0123456789abcdefghijklmnopqr", True], name


def test_a_mac_from_before_the_manager_shows_the_list_without_focus_quiet_or_left_the_voice():
    async def act(page, stub):
        await asyncio.sleep(0.5)
        return [await page.eval(ROWS), await menu(page, "id-s2-mobile"), await page.eval("document.getElementById('mgr-some').hidden"),
                await page.eval("document.querySelector('#mgr-list .mwhen').textContent")]
    got = run(fixture(sessions=3, connected=True), act, None, history=None)
    assert got[0] == ["id-s0-shop", "id-s1-api", "id-s2-mobile"], got[0]
    assert got[1] == ["Rename", "Tell me when done", "Disconnect"], got[1]
    assert got[2] is True and got[3] == ""


def test_a_watched_session_offers_stop_watching_and_an_unwatched_one_tell_me_when_done():
    async def act(page, stub):
        watched = await menu(page, "id-billing")
        await page.eval(f"{row('id-billing')}.querySelector('[data-fid=\"watch\"]').click(); true")
        return watched, (await stub.posted("/voice/handoffs/cancel", 1))[0], await menu(page, "id-docs")
    watched, posted, other = run(focus_fixture(("billing",)), act, {"departed": []})
    assert "Stop watching" in watched and "Tell me when done" not in watched, watched
    assert posted == {"session": "billing"} and "Tell me when done" in other, (posted, other)


def test_a_session_on_another_machine_offers_no_watch():
    async def act(page, stub):
        return await menu(page, "id-docs"), await menu(page, "id-shop")
    here, there = run(focus_fixture(("billing",), machines=2), act, {"departed": []})
    assert "Tell me when done" in here and "Tell me when done" not in there and "Rename" in there, (here, there)


def test_f2_renames_and_delete_twice_disconnects_from_the_keyboard():
    async def act(page, stub):
        key = lambda k, code: page.cdp("Input.dispatchKeyEvent", {"type": "keyDown", "key": k, "code": code})
        await page.eval(f"{row('id-docs')}.querySelector('.mname').focus(); true")
        await key("F2", "F2")
        renaming = await until(page, "document.activeElement.dataset.fid === 'rename' && document.activeElement.value")
        await key("Escape", "Escape")
        await until(page, "document.activeElement.dataset.fid === 'name'")
        await key("Delete", "Delete")
        await until(page, f"{row('id-docs')}.querySelector('.mask')?.textContent !== '' && !{row('id-docs')}.querySelector('[data-fid=\"cut\"]').disabled", timeout=3)
        once = [sum(p == "/voice/disconnect" for p, _, _ in stub.posts), await page.eval("document.activeElement.dataset.fid"),
                await page.eval("document.getElementById('mgrsheet').classList.contains('open')")]
        await key("Delete", "Delete")
        return renaming, once, (await stub.posted("/voice/disconnect", 1))[0], [p for p, _, _ in stub.posts if p == "/voice/rename"]
    renaming, once, posted, renamed = run(focus_fixture(()), act, {"departed": []})
    assert renaming == "docs" and renamed == [], "Escape in the box keeps the name and the manager"
    assert once == [0, "name", True] and posted == {"name": "docs"}, (once, posted)


def test_a_click_in_the_menu_or_on_its_question_switches_to_nothing():
    async def act(page, stub):
        await menu(page, "id-docs")
        await page.eval(f"{row('id-docs')}.querySelector('[data-fid=\"cut\"]').click(); true")
        await until(page, f"{row('id-docs')}.querySelector('.mask').textContent !== ''")
        await page.eval(f"{row('id-docs')}.querySelector('.mmenu').click(); {row('id-docs')}.querySelector('.mask').click(); true")
        await asyncio.sleep(0.3)
        return [p for p, _, _ in stub.posts], await page.eval("document.getElementById('mgrsheet').classList.contains('open')")
    posts, still = run(focus_fixture(()), act, {"departed": []})
    assert "/voice/switch" not in posts and still, posts


def test_a_yes_takes_a_click_only_after_it_has_been_seen():
    """The confirm comes up under the pointer: a double click does not disconnect (0.7 s, as an approval's buttons)."""
    async def act(page, stub):
        await menu(page, "id-docs")
        cut = f"{row('id-docs')}.querySelector('[data-fid=\"cut\"]')"
        # the yes as it is drawn, and a second click right then: in the same task as the first, whatever the load
        early = await page.eval(f"(() => {{ {cut}.click(); const yes = {cut}; const held = [yes.textContent, yes.disabled]; yes.click(); return held; }})()")
        await asyncio.sleep(0.2)
        before = sum(p == "/voice/disconnect" for p, _, _ in stub.posts)
        await until(page, f"!{cut}.disabled", timeout=3)
        await page.eval(f"{cut}.click(); true")
        return early, before, (await stub.posted("/voice/disconnect", 1))[0]
    early, before, posted = run(focus_fixture(()), act, {"departed": []})
    assert early == ["Yes, disconnect", True] and before == 0 and posted == {"name": "docs"}, (early, before, posted)


def test_after_a_disconnect_the_focus_goes_to_the_next_row():
    async def act(page, stub):
        key = lambda k: page.cdp("Input.dispatchKeyEvent", {"type": "keyDown", "key": k, "code": k})
        await page.eval(f"{row('id-docs')}.querySelector('.mname').focus(); true")
        await key("Delete")
        await until(page, f"!{row('id-docs')}.querySelector('[data-fid=\"cut\"]').disabled", timeout=3)
        await key("Delete")
        await stub.posted("/voice/disconnect", 1)
        stub.status["sessions"] = [r for r in stub.status["sessions"] if r["name"] != "docs"]
        await until(page, f"!{row('id-docs')}")
        return await until(page, "document.activeElement.closest('.mrow')?.dataset.key")
    got = run(focus_fixture(()), act, {"departed": []})
    assert got == "id-lantern", got


def test_focus_on_several_on_a_mac_without_sets_says_why_it_cannot():
    async def act(page, stub):
        await page.eval("document.getElementById('mgr-select').click(); true")
        for key in ("id-s0-shop", "id-s1-api"):
            await page.eval(f"{row(key)}.querySelector('input').click(); true")
        return await page.eval("[document.getElementById('mgr-focus').disabled, document.getElementById('mgr-why').textContent]")
    got = run(fixture(sessions=3, connected=True), act, None, history=None)
    assert got == [True, "This Mac focuses on one session at a time."], got
