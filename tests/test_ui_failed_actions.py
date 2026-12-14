"""A click the Mac refused, or that never reached it, is said on the page and can be tried again.

The page runs in a headless Chrome against the stub Mac (tests/page_rig.py). A refusal (an HTTP error with a reason)
stays on the problem line through the refresh that follows the click; a request that never arrived (the network gone)
gives its button back and says so; typed words that were not sent stay in the box. Skipped where that Chrome is not
installed.
"""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

LIVE = "call.state = 'live'; call.rtt = 23; render();"
STATE = """[[document.getElementById('problem'), document.querySelector('#attention .ask .need.err'), document.getElementById('typed-err')]
    .map(e => e ? e.textContent : '').join(' '),
  [...document.querySelectorAll('#attention .ask .answer button')].map(b => b.disabled),
  document.getElementById('typed').value]"""


class Refusing(StubMac):
    """The stub Mac, refusing the paths in `refuse` with (status, reason)."""

    refuse: dict = {}

    async def _post(self, request):
        if request.path in self.refuse:
            code, detail = self.refuse[request.path]
            self.posts.append((request.path, {}, 0.0))
            return web.json_response({"detail": detail}, status=code)
        return await super()._post(request)


def _run(script):
    async def run():
        stub = await Refusing().start()
        stub.refuse = {}
        stub.status = fixture(sessions=4, talk=4, approval=True, connected=True)
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Network.enable")
                await page.eval(LIVE)
                return await script(stub, page)
        finally:
            await stub.stop()
    return asyncio.run(run())


async def _offline(page, off: bool):
    await page.cdp("Network.emulateNetworkConditions", {"offline": off, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1})


async def _live(page):
    """Approve takes a tap: a moment after its card shows."""
    for _ in range(60):
        if await page.eval("!document.querySelector('#attention .ask .allow').disabled"):
            return
        await asyncio.sleep(0.05)
    raise AssertionError("Approve never took a tap")


def test_a_refused_approve_says_why_after_the_refresh():
    async def script(stub, page):
        stub.refuse = {"/voice/approve": (409, "that request is no longer pending")}
        await _live(page)
        await page.eval("document.querySelector('#attention .ask .allow').click()")
        await asyncio.sleep(1.5)  # a poll or two later: the refresh after the click must not have wiped it
        return await page.eval(STATE)
    problem, disabled, _ = _run(script)
    assert "that request is no longer pending" in problem
    assert disabled == [False, False]


def test_an_approve_that_never_reached_the_mac_can_be_tried_again():
    async def script(stub, page):
        await _live(page)
        await _offline(page, True)
        await page.eval("document.querySelector('#attention .ask .allow').click()")
        await asyncio.sleep(1.0)
        offline = await page.eval(STATE)
        await _offline(page, False)
        await asyncio.sleep(1.0)
        await page.eval("document.querySelector('#attention .ask .allow').click()")
        await asyncio.sleep(1.0)
        return offline, [p for p, _, _ in stub.posts]
    (problem, disabled, _), posts = _run(script)
    assert "did not answer" in problem
    assert disabled == [False, False]  # given back: a second click is not a dead button
    assert posts.count("/voice/approve") == 1  # the second click, once the network was back


def test_typed_words_that_were_not_sent_stay_in_the_box_with_the_reason():
    async def script(stub, page):
        stub.refuse = {"/voice/say": (409, "no call is up")}
        await page.eval("document.getElementById('typed').value = 'tell billing to raise the timeout'; "
                        "document.getElementById('compose').requestSubmit()")
        await asyncio.sleep(1.5)
        refused = await page.eval(STATE)
        stub.refuse = {}
        await _offline(page, True)
        await page.eval("document.getElementById('typed').value = 'and docs too'; document.getElementById('compose').requestSubmit()")
        await asyncio.sleep(9.0)  # sent again on the apps' waits (0.5, 1, 2 and 4 s) before it is put back
        return refused, await page.eval(STATE)
    (problem, _, box), (problem2, _, box2) = _run(script)
    assert box == "tell billing to raise the timeout" and "Not sent" in problem  # a 409 reads as "Connect first."
    assert box2 == "and docs too" and "did not answer" in problem2


@pytest.mark.parametrize("poll_between", [False, True], ids=["prompt", "a-poll-between"])
def test_a_refused_drive_key_or_microphone_change_says_why_after_the_refresh(poll_between):
    """QA round 3: these wrote their refusal on the problem line and the refresh that followed the click wiped it.
    The refused key is on the Mac's status, as a real one is: `poll_between` lets a poll land before the click."""
    async def script(stub, page):
        out = []
        for path, call, said in (("/voice/drive", "setDrive(true)", "refused at /voice/drive"),
                                 ("/voice/prefs", "setMicMode('ptt')", "microphone mode did not change"),
                                 ("/voice/key", "fixKey()", "refused at /voice/key")):
            stub.refuse = {path: (409, f"refused at {path}")}
            if path == "/voice/key":
                stub.status["key_refused"] = {"vendor": "gemini"}
                await until(page, "!!(status && status.key_refused)")
                if poll_between:
                    await stub.polled(1)
            await page.eval(f"(async () => {{ await {call}; return true; }})()")
            await until(page, f"document.getElementById('problem').textContent.includes({json.dumps(said)})")
            await stub.polled(2)  # the refresh after the click, and the one after it
            out.append(await page.eval("document.getElementById('problem').textContent"))
        return out
    drive, mic, key = _run(script)
    assert "refused at /voice/drive" in drive, drive
    assert "microphone mode did not change" in mic, mic
    assert "refused at /voice/key" in key, key


def test_a_start_that_never_reached_the_mac_gives_its_button_back():
    async def script(stub, page):
        stub.status["start_pending"] = {"id": "p1", "line": "Start a Codex session in shop? Say yes or tap.", "expires_in": 40}
        await page.eval("(async () => { await __fresh(); return true; })()")
        await asyncio.sleep(0.4)
        await _offline(page, True)
        await page.eval("document.querySelector('#startask .allow').click()")
        await asyncio.sleep(1.0)
        got = await page.eval("[document.querySelector('#startask .allow').disabled, document.getElementById('problem').textContent]")
        await _offline(page, False)
        return got
    disabled, problem = _run(script)
    assert disabled is False and ("did not answer" in problem or "not running" in problem), (disabled, problem)  # the poll may say it first


PROBLEM = "document.getElementById('problem').textContent"


def test_a_refused_session_switch_says_why_and_reply_does_not_dial_the_session_in_focus():
    """A switch the Mac refused went back without a word, and Reply or Hear it in the inbox then dialled the call to the
    session that was still in focus."""
    async def script(stub, page):
        stub.refuse = {"/voice/switch": (404, "no such session")}
        await page.eval("switchTo('s2-mobile'); true")
        said = await until(page, f"(t => t.includes('no such session') && t)({PROBLEM})")
        await stub.polled(2)
        mode = await page.eval("[status.mode, document.getElementById('m-session').getAttribute('aria-pressed')]")
        await page.eval("call.state = 'off'; wantCall = false; inboxTalk('s2-mobile'); true")
        await stub.posted("/voice/switch", 2)
        await stub.polled(2)
        return said, mode, list(stub.calls)
    said, mode, calls = _run(script)
    assert said == "Not switched: no such session.", said
    assert mode == ["orchestrator", "false"], mode
    assert calls == [], calls


def test_a_switch_that_never_reached_the_mac_says_so_and_one_that_did_is_dialled():
    async def script(stub, page):
        await page.eval("call.state = 'off'; wantCall = false; true")
        await _offline(page, True)
        await page.eval("inboxTalk('s2-mobile'); true")
        offline = await until(page, f"(t => t.includes('did not answer') && t)({PROBLEM})")
        await _offline(page, False)
        await stub.polled(2)
        unreached = list(stub.calls)
        await page.eval("inboxTalk('s2-mobile'); true")
        await stub.posted("/voice/switch", 1)
        for _ in range(500):  # the dial's socket reaches the Mac after the microphone starts
            if stub.calls:
                break
            await asyncio.sleep(0.02)
        return offline, unreached, list(stub.calls)
    offline, unreached, calls = _run(script)
    assert offline.startswith("The Mac did not answer, so nothing changed."), offline
    assert unreached == [] and len(calls) == 1, (unreached, calls)


DICT = """(() => ({err: document.getElementById('dict-err').textContent, learn: document.getElementById('dict-learn').checked,
  problem: document.getElementById('problem').textContent, rejections: window.__rejections}))()"""


def test_the_dictionary_says_a_mac_that_did_not_answer_in_words_and_never_swallows_it():
    """The dictionary sheet showed the browser's "Failed to fetch", the Learn switch threw where nobody saw it, and Undo
    on the Learned toast dropped a failure without a word."""
    async def script(stub, page):
        await page.eval("window.__rejections = 0; addEventListener('unhandledrejection', () => window.__rejections++); true")
        await _offline(page, True)
        await page.eval("openDictionary(); true")
        opened = await until(page, f"(d => d.err && d)({DICT})")
        await page.eval("const b = document.getElementById('dict-learn'); b.checked = true; dictLearn(b); true")
        learned = await until(page, f"(d => !d.learn && d.err.includes('did not answer') && d)({DICT})")
        await page.eval("closeSheet('dictsheet'); dict.toast = ['Acme']; dictUndo(); true")
        undone = await until(page, f"(d => d.problem && d)({DICT})")
        await _offline(page, False)
        return opened, learned, undone
    opened, learned, undone = _run(script)
    reached = "The Mac did not answer, so nothing changed."
    assert opened["err"].startswith(reached) and opened["rejections"] == 0, opened
    assert learned["err"].startswith(reached) and learned["rejections"] == 0, learned
    assert undone["problem"].startswith(reached) and undone["rejections"] == 0, undone
