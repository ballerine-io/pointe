"""The page sends a typed line as the apps do (Outbox.swift): with an id of its own, again with the same id when no
answer came, on the same waits. The Mac takes it once (tests/test_typed_line_ids.py).

Headless Chrome against the stub Mac (tests/page_rig.py); skipped where that Chrome is not installed.
"""

import asyncio
import os
import re
import sys
import time
from pathlib import Path

import pytest
from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, fixture  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

ROOT = Path(__file__).resolve().parents[1]
LIVE = "call.state = 'live'; call.rtt = 23; render();"
OUTGOING = "[...document.querySelectorAll('#talk li.pending')].map(li => li.textContent)"


class TypedMac(StubMac):
    """The stub Mac. /voice/say: the next `drop` requests get no answer (the connection is cut, as on a weak link);
    after that `refuse` (status, reason) or `answer`. Any path in `refuse_paths` is refused the same way."""

    drop = 0
    refuse: tuple | None = None
    answer: dict = {"ok": True, "id": 99}
    refuse_paths: dict = {}

    async def _post(self, request):
        if request.path in self.refuse_paths:
            code, detail = self.refuse_paths[request.path]
            self.posts.append((request.path, await request.json(), time.time()))
            return web.json_response({"detail": detail}, status=code)
        if request.path != "/voice/say":
            return await super()._post(request)
        body = await request.json()
        self.posts.append((request.path, body, time.time()))
        if self.drop:
            self.drop -= 1
            request.transport.abort()
            return web.Response()
        if self.refuse:
            return web.json_response({"detail": self.refuse[1]}, status=self.refuse[0])
        return web.json_response({**self.answer, "client_id": body.get("client_id")})


def _run(script):
    async def run():
        stub = await TypedMac().start()
        stub.status = fixture(sessions=2, talk=4, connected=True)
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.eval(LIVE)
                return await script(stub, page)
        finally:
            await stub.stop()
    return asyncio.run(run())


async def _type(page, text: str) -> None:
    await page.eval(f"document.getElementById('typed').value = {text!r}; document.getElementById('compose').requestSubmit()")


def _says(stub) -> list[dict]:
    return [body for path, body, _ in stub.posts if path == "/voice/say"]


def test_a_line_whose_answer_was_lost_is_sent_again_with_the_same_id():
    async def script(stub, page):
        stub.drop = 2
        await _type(page, "tell billing to raise the timeout")
        await asyncio.sleep(3.0)  # two lost answers: sent again after 0.5 s, then after 1 s
        return await page.eval("document.getElementById('typed').value"), await page.eval(OUTGOING), _says(stub)
    box, outgoing, says = _run(script)
    assert len(says) >= 3, says  # Chrome itself may send a POST again on a connection that was cut: with the same body
    ids = {s.get("client_id") for s in says}
    assert len(ids) == 1 and re.fullmatch(r"[0-9a-f]{32}", ids.pop() or ""), says
    assert box == "" and any("Sent" in t for t in outgoing), (box, outgoing)


def test_a_line_put_back_keeps_its_id_when_sent_unchanged_and_an_edit_is_a_new_line():
    async def script(stub, page):
        stub.refuse = (409, "no call is up")
        await _type(page, "ship the hotfix")
        await asyncio.sleep(1.0)
        back = await page.eval("document.getElementById('typed').value")
        await _type(page, back)  # sent again unchanged
        await asyncio.sleep(1.0)
        await _type(page, back + " today")  # edited: a new request
        await asyncio.sleep(1.0)
        return back, _says(stub)
    back, says = _run(script)
    assert back == "ship the hotfix"
    assert [s["text"] for s in says] == ["ship the hotfix", "ship the hotfix", "ship the hotfix today"]
    assert says[0]["client_id"] == says[1]["client_id"] != says[2]["client_id"]


def test_lines_typed_one_after_another_each_get_their_own_id():
    async def script(stub, page):
        for text in ("one", "two"):
            await _type(page, text)
            await asyncio.sleep(0.5)
        return _says(stub)
    says = _run(script)
    assert len({s["client_id"] for s in says}) == 2


def test_a_sent_line_whose_turn_left_the_window_leaves_too():
    """The status holds the last 12 turns: a line Sent as a turn older than all of them is never drawn from there."""
    async def script(stub, page):
        stub.answer = {"ok": True, "id": 0}  # the window shows turns 1 to 4
        await _type(page, "an old line")
        await asyncio.sleep(1.0)
        stub.status["talk"].append({"id": 5, "who": "bot", "text": "Turn 5: done.", "typed": False, "corrected": False})
        await asyncio.sleep(1.5)  # a status with a new turn: the conversation is drawn again
        return await page.eval(OUTGOING)
    assert _run(script) == []


def test_a_correction_the_mac_refuses_stays_in_its_box_with_the_reason():
    async def script(stub, page):
        stub.refuse_paths = {"/voice/correct": (413, "too long to send: 2,400 characters, and one message holds 2000. "
                                                     "Shorten it, or send it in parts")}
        await page.eval("document.querySelector('#talk li.you.fixable').click()")
        await page.eval("const b = document.querySelector('#talk textarea.fix'); b.value = 'deploy the docs, all of it'; "
                        "b.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}))")
        await asyncio.sleep(1.5)  # a refresh or two later
        return await page.eval("[document.querySelector('#talk textarea.fix')?.value ?? null, "
                               "document.querySelector('#talk .fixhint')?.textContent ?? '']")
    box, hint = _run(script)
    assert box == "deploy the docs, all of it", "the words stay, to shorten"
    assert "Too long to send" in hint and "2000" in hint, hint


def test_the_page_resends_on_the_apps_waits():
    page = (ROOT / "pointe" / "ui.html").read_text()
    outbox = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "Outbox.swift").read_text()
    api = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "API.swift").read_text()
    waits = re.search(r"static let resendWaits: \[TimeInterval\] = \[([^\]]*)\]", outbox).group(1)
    timeout = re.search(r"static let sayTimeout: TimeInterval = (\d+)", api).group(1)
    assert f"TYPED_RESEND_WAITS = [{waits}]" in page and f"TYPED_TIMEOUT_SECS = {timeout};" in page
