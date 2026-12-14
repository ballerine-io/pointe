"""A side chat on the page (ui_sessions.html, the side chat's part): the panel follows the status (who, about
what, the count and the time left, each message, whose turn it is), a long message shows its start and Show all, code
is drawn as code and a format character as \\uXXXX, Stop, Pause, Continue and Tell them post what they say, the panel
hides to a strip, an ended chat shows Pointe's summary above the transcript with Erase in two clicks, the read-back card
takes a tap only 0.7 s after it is drawn, the Sessions manager asks the topic for two sessions, and a Mac with no side
chats shows nothing. Headless Chrome against the stub Mac (tests/page_rig.py). Every name and line is made up.

uv run --locked pytest -q tests/test_side_chat_page.py --runslow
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

NOW = time.time()
LONG = "I can retry three times with backoff. " * 60
MESSAGES = [
    {"n": 1, "from": "id-billing", "to": "id-shop", "at": NOW - 120, "text": LONG, "cut": False, "hidden": 0, "state": "sent"},
    {"n": 2, "from": "id-shop", "to": "id-billing", "at": NOW - 60, "text": "Accepted. The key goes in the header:\n```\nIdempotency-Key: <uuid>\n```",
     "cut": False, "hidden": 2, "state": "sent"},
    {"n": 3, "from": "id-billing", "to": "id-shop", "at": NOW - 10, "text": "One more thing​: who owns the migration?", "cut": True, "hidden": 0,
     "state": "sent"},
]
CHAT = {"id": "sc1", "state": "running", "sessions": ["id-billing", "id-shop"], "topic": "the retry contract for failed charges",
        "n": 3, "of": 6, "secs_left": 250, "turn": "id-shop", "why": "",
        "last": [{"n": 3, "from": "id-billing", "text": "One more thing: who owns the migration?"}]}
PANEL = "document.getElementById('sidechat')"


def status(**chat) -> dict:
    s = focus_fixture(())
    s["side_chat"] = {**copy.deepcopy(CHAT), **chat} if chat.get("id", True) is not None else None
    s["side_chat_pending"] = None
    return s


def run(s: dict, act, chats: dict | None | str = "default", fail: int = 0):
    async def go():
        stub = await StubMac().start()
        stub.status, stub.side_chat_fail = s, fail  # fail: the first answers about a transcript are a 500
        stub.side_chats = {"sc1": {**CHAT, "messages": copy.deepcopy(MESSAGES)}} if chats == "default" else copy.deepcopy(chats)
        stub.manager = {"departed": []}
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.eval("__fresh()")
                return await act(page, stub)
        finally:
            await stub.stop()
    return asyncio.run(go())


def test_the_panel_shows_who_about_what_the_count_each_message_and_whose_turn_it_is():
    async def act(page, stub):
        await until(page, f"{PANEL}.querySelectorAll('.sc-msgs > li').length === 3")
        return await page.eval(f"""({{top: {PANEL}.querySelector('.sc-count').textContent, who: {PANEL}.querySelector('.sc-who').textContent,
            heads: [...{PANEL}.querySelectorAll('.sc-head b')].map(b => b.textContent), turn: {PANEL}.querySelector('.sc-turn').textContent,
            code: [...{PANEL}.querySelectorAll('.sc-text pre')].map(p => p.textContent),
            notes: [...{PANEL}.querySelectorAll('.sc-note')].map(n => n.textContent),
            third: {PANEL}.querySelectorAll('.sc-text')[2].textContent,
            buttons: [...{PANEL}.querySelectorAll('button')].map(b => b.textContent),
            above: !!({PANEL}.compareDocumentPosition(document.querySelector('main .stage')) & Node.DOCUMENT_POSITION_FOLLOWING)}})""")
    got = run(status(), act)
    assert got["top"] == "message 3 of 6 · 4:10 left", got["top"]
    assert got["who"] == "billing and shop, about: the retry contract for failed charges", got["who"]
    assert got["heads"] == ["billing", "shop", "billing"] and got["turn"] == "shop is writing…", got
    assert got["code"] == ["Idempotency-Key: <uuid>"], "code is drawn as code"
    assert got["notes"] == ["Pointe removed 2 hidden characters from it.", "Part of it was left out when it was sent."], got["notes"]
    assert got["third"] == "One more thing\\u200B: who owns the migration?", "a format character left in is shown, never acted on"
    assert got["buttons"] == ["Hide", "Show all", "Stop", "Pause", "Tell them…"], got["buttons"]
    assert got["above"], "the panel sits above the conversation"


def test_a_long_message_shows_its_start_then_all_of_it():
    async def act(page, stub):
        await until(page, f"!!{PANEL}.querySelector('.sc-more')")
        before = await page.eval(f"{PANEL}.querySelector('.sc-text').textContent.length")
        await page.eval(f"{PANEL}.querySelector('.sc-more').click(); true")
        await until(page, f"{PANEL}.querySelector('.sc-more').textContent === 'Show less'")
        return before, await page.eval(f"{PANEL}.querySelector('.sc-text').textContent.length")
    before, after = run(status(), act)
    assert before == 1501 and after == len(LONG), (before, after)


def test_stop_pause_continue_and_tell_them_post_what_they_say():
    async def act(page, stub):
        await until(page, f"!!{PANEL}.querySelector('.sc-pause')")
        await page.eval(f"{PANEL}.querySelector('.sc-pause').click(); true")
        await until(page, f"!!{PANEL}.querySelector('.sc-continue')")
        await page.eval(f"{PANEL}.querySelector('.sc-continue').click(); true")
        await until(page, f"!!{PANEL}.querySelector('.sc-pause')")
        await page.eval(f"{PANEL}.querySelector('.sc-tell').click(); true")
        await until(page, "document.activeElement.closest('.sc-steer') !== null")
        await page.eval("document.activeElement.value = 'the deadline is Friday'; document.activeElement.form.requestSubmit(); true")
        await stub.posted("/voice/side-chat", 3)
        await page.eval(f"{PANEL}.querySelector('.sc-stop').click(); true")
        return await stub.posted("/voice/side-chat", 4)
    got = run(status(), act)
    assert got == [{"action": "pause", "id": "sc1"}, {"action": "continue", "id": "sc1"},
                   {"action": "steer", "id": "sc1", "text": "the deadline is Friday"}, {"action": "stop", "id": "sc1"}], got


def test_hidden_the_panel_is_a_strip_with_open_and_stop():
    async def act(page, stub):
        await until(page, f"!!{PANEL}.querySelector('.sc-hide')")
        await page.eval(f"{PANEL}.querySelector('.sc-hide').click(); true")
        await until(page, f"!!{PANEL}.querySelector('.sc-strip')")
        strip = [await page.eval(f"{PANEL}.querySelector('.sc-line').textContent"), await page.eval("document.activeElement.textContent"),
                 await page.eval(f"[...{PANEL}.querySelectorAll('button')].map(b => b.textContent)")]
        await page.eval(f"{PANEL}.querySelector('.sc-open').click(); true")
        await until(page, f"!!{PANEL}.querySelector('.sc-panel')")
        return strip, await page.eval("document.activeElement.textContent")
    strip, back = run(status(), act)
    assert strip == ["Side chat: billing and shop · 3 of 6 · working", "Open", ["Open", "Stop"]], strip
    assert back == "Hide", "the focus follows the panel open and closed"


def test_an_ended_chat_shows_pointes_summary_above_the_transcript_and_erase_takes_two_clicks():
    async def act(page, stub):
        await until(page, f"!!{PANEL}.querySelector('.sc-summary')")
        shown = await page.eval(f"""[{PANEL}.querySelector('.sc-count').textContent, {PANEL}.querySelector('.sc-summary').textContent,
            {PANEL}.querySelector('.sc-trans h3').textContent, [...{PANEL}.querySelectorAll('button')].map(b => b.textContent)]""")
        await page.eval(f"{PANEL}.querySelector('.sc-erase').click(); true")
        await until(page, f"{PANEL}.querySelector('.sc-erase').textContent === 'Yes, erase' && !{PANEL}.querySelector('.sc-erase').disabled", timeout=3)
        first = sum(p == "/voice/side-chat" for p, _, _ in stub.posts)
        await page.eval(f"{PANEL}.querySelector('.sc-erase').click(); true")
        posted = (await stub.posted("/voice/side-chat", 1))[0]
        await until(page, f"!{PANEL}.querySelector('.sc-msgs')")
        await until(page, f"!!{PANEL}.querySelector('.sc-erased')")
        return shown, first, posted, await page.eval(f"{PANEL}.querySelector('.sc-erased').textContent")
    chats = {"sc1": {**CHAT, "state": "ended", "why": "both said done", "bottom_line": "They agreed on an Idempotency-Key header.",
                     "messages": copy.deepcopy(MESSAGES)}}
    shown, first, posted, said = run(status(state="ended", why="both said done", ended_at=None), act, chats)
    assert shown[0] == "ended: both said done" and shown[1] == "Pointe's summaryThey agreed on an Idempotency-Key header.", shown
    assert shown[2] == "Transcript (3 messages)" and shown[3][:2] == ["Close", "Erase"], shown
    assert first == 0 and posted == {"action": "erase", "id": "sc1"}
    assert said == "Erased here. Each session's own record still has these messages."


def test_the_read_back_card_takes_a_tap_only_after_it_has_been_seen():
    async def act(page, stub):
        # Start as it is first drawn, and a tap right then: read in the same task that drew it, whatever the runner's load
        await page.eval("""window.__first = null; new MutationObserver(() => { const b = document.querySelector('#sidechatask .allow');
            if (b && window.__first === null) { window.__first = b.disabled; b.click(); } })
            .observe(document.getElementById('sidechatask'), {childList: true, subtree: true, attributes: true}); true""")
        stub.status["side_chat_pending"] = {"id": "sc2", "line": "Side chat. billing and shop, about: the retry contract. Up to 6 messages "
                                                                 "and 10 minutes. I approve nothing: a request for approval comes to you. Start?",
                                            "expires_in": 41}
        early = await until(page, "window.__first !== null && String(window.__first)")
        await until(page, "!document.querySelector('#sidechatask .allow').disabled", timeout=5)
        before = sum(p == "/voice/side-chat" for p, _, _ in stub.posts)
        await page.eval("document.querySelector('#sidechatask .allow').click(); true")
        return early, before, await page.eval("document.querySelector('#sidechatask .need').textContent"), (await stub.posted("/voice/side-chat", 1))[0]
    early, before, line, posted = run(status(id=None), act)
    assert early == "true" and before == 0, "Start takes no tap in its first 0.7 s: the tap as it was drawn sent nothing"
    assert line.endswith("Start?") and posted == {"action": "confirm", "id": "sc2"}, (line, posted)


def test_the_sessions_manager_asks_the_topic_for_two_sessions_then_the_mac_reads_it_back():
    async def act(page, stub):
        await page.eval("openSessionsManager('select'); true")
        await until(page, "!!document.querySelector('#mgr-list .mrow[data-key=\"id-billing\"]')")
        for key in ("id-billing", "id-shop"):
            await page.eval(f"document.querySelector('#mgr-list .mrow[data-key=\"{key}\"] input').click(); true")
        await until(page, "!document.getElementById('mgr-chat').hidden")
        await page.eval("document.getElementById('mgr-chat').click(); true")
        await until(page, "document.getElementById('scsheet').classList.contains('open')")
        sheet = [await page.eval("document.getElementById('sc-lede').textContent"), await page.eval("document.getElementById('sc-next').disabled"),
                 await until(page, "document.activeElement.id === 'sc-topic' && document.activeElement.id")]
        await page.eval("const t = document.getElementById('sc-topic'); t.value = 'the retry contract'; t.dispatchEvent(new Event('input')); true")
        await page.eval("document.getElementById('sc-next').click(); true")
        posted = (await stub.posted("/voice/side-chat", 1))[0]
        await until(page, "!!document.querySelector('#sidechatask .need')")
        return sheet, posted, await page.eval("document.getElementById('scsheet').classList.contains('open')")
    sheet, posted, still = run(status(id=None), act)
    assert sheet == ["billing and shop, about:", True, "sc-topic"], sheet
    assert posted == {"action": "start", "sessions": ["id-billing", "id-shop"], "topic": "the retry contract"} and not still


def test_a_mac_without_side_chats_shows_no_panel_and_no_side_chat_in_the_manager():
    async def act(page, stub):
        await asyncio.sleep(0.5)
        await page.eval("openSessionsManager('select'); true")
        await until(page, "!!document.querySelector('#mgr-list .mrow input')")
        for key in ("id-billing", "id-shop"):
            await page.eval(f"document.querySelector('#mgr-list .mrow[data-key=\"{key}\"] input').click(); true")
        return await page.eval(f"[{PANEL}.hidden, document.getElementById('mgr-chat').hidden, document.getElementById('mgr-count').textContent]")
    s = focus_fixture(())
    got = run(s, act, chats=None)
    assert got == [True, True, "2 selected"], got


@pytest.mark.parametrize("width,dark", [(1440, False), (390, True)], ids=["1440-light", "390-dark"])
@pytest.mark.parametrize("state", ["running", "ended"])
def test_the_panel_reads_by_keyboard_screen_reader_and_eye(width, dark, state):
    """The a11y sweep's probes on the panel: contrast, every control named, Tab reaches each with a ring, right to left."""
    import test_page_a11y as a11y

    async def act(page, stub):
        await a11y._look(page, width, dark)
        await until(page, f"{PANEL}.querySelectorAll('.sc-msgs > li').length === 3")
        return await a11y._read(page, "#sidechat")
    chats = {"sc1": {**CHAT, "state": state, "why": "both said done", "bottom_line": "They agreed on the header.", "messages": copy.deepcopy(MESSAGES)}}
    found = run(status(state=state, why="both said done"), act, chats)
    assert not found, found


def test_a_transcript_that_did_not_load_is_asked_for_again():
    async def act(page, stub):
        await until(page, f"{PANEL}.querySelectorAll('.sc-msgs > li').length === 3", timeout=8)
        return len(stub.side_chat_asks)
    asks = run(status(), act, fail=1)
    assert asks >= 2, asks


def test_a_reader_scrolled_up_stays_where_they_are_when_a_message_lands():
    async def act(page, stub):
        await page.cdp("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 700, "deviceScaleFactor": 1, "mobile": False})
        await until(page, f"{PANEL}.querySelectorAll('.sc-msgs > li').length === 3")
        await page.eval(f"{PANEL}.querySelector('.sc-msgs').scrollTop = 60; true")
        stub.side_chats["sc1"]["messages"].append({**MESSAGES[1], "n": 4, "text": "Done on my side."})
        stub.status["side_chat"]["n"] = 4
        await until(page, f"{PANEL}.querySelectorAll('.sc-msgs > li').length === 4")
        return await page.eval(f"{PANEL}.querySelector('.sc-msgs').scrollTop")
    assert abs(run(status(), act) - 60) < 5


def test_escape_puts_an_armed_erase_back():
    async def act(page, stub):
        await until(page, f"!!{PANEL}.querySelector('.sc-erase')")
        await page.eval(f"{PANEL}.querySelector('.sc-erase').focus(); {PANEL}.querySelector('.sc-erase').click(); true")
        await until(page, f"{PANEL}.querySelector('.sc-erase').textContent === 'Yes, erase'")
        await page.cdp("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
        await until(page, f"{PANEL}.querySelector('.sc-erase').textContent === 'Erase'", timeout=3)
        return sum(p == "/voice/side-chat" for p, _, _ in stub.posts)
    chats = {"sc1": {**CHAT, "state": "ended", "why": "both said done", "bottom_line": "They agreed.", "messages": copy.deepcopy(MESSAGES)}}
    assert run(status(state="ended", why="both said done"), act, chats) == 0


def test_a_chat_that_names_its_sessions_reads_the_same_as_one_by_id():
    """The Mac may name the sessions (`sessions`, `from`, `turn`) rather than give their ids: the panel reads the same."""
    async def act(page, stub):
        await until(page, f"{PANEL}.querySelectorAll('.sc-msgs > li').length === 3")
        return await page.eval(f"""[{PANEL}.querySelector('.sc-who').textContent, [...{PANEL}.querySelectorAll('.sc-head b')].map(b => b.textContent),
            {PANEL}.querySelector('.sc-turn').textContent]""")
    by_name = {"id-billing": "billing", "id-shop": "shop"}
    msgs = [{**m, "from": by_name[m["from"]], "to": by_name[m["to"]]} for m in MESSAGES]
    chats = {"sc1": {**CHAT, "sessions": ["billing", "shop"], "turn": "shop", "messages": msgs}}
    got = run(status(sessions=["billing", "shop"], turn="shop"), act, chats)
    assert got == ["billing and shop, about: the retry contract for failed charges", ["billing", "shop", "billing"], "shop is writing…"], got


def test_each_new_message_is_said_once_to_a_screen_reader_the_first_too():
    async def act(page, stub):  # a chat that starts while the page is open: its first message lands
        stub.side_chats["sc1"]["messages"] = []
        stub.status["side_chat"] = {**copy.deepcopy(CHAT), "n": 0, "last": []}
        await page.eval("__fresh()")
        stub.side_chats["sc1"]["messages"] = copy.deepcopy(MESSAGES[:1])
        stub.status["side_chat"].update(n=1, last=[{"n": 1, "from": "id-billing", "text": "I can retry"}])
        return await until(page, "document.getElementById('sc-said').textContent")
    assert run(status(id=None), act) == "billing, message 1 of 6"
