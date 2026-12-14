"""The scoped yes on the page, rendered (ui.html; scoped_yes.py, docs/features/approvals-record.md "Yes for this session"):
each request a "yes for this session" approves again is a line under "Needs you" with the exact request, how often it
was approved again, and Stop; Stop posts the daemon's route, and a refusal says so. Settings → Permissions saves
"Never approve for the whole session" and shows what the Mac has saved. Headless Chrome against the stub Mac
(tests/page_rig.py); skipped where that Chrome is not installed. Every name and command is made up.

uv run --locked --group test-tools pytest -q tests/test_scoped_yes_page.py --runslow
"""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from aiohttp import web

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT), str(Path(__file__).resolve().parent)]
from pointe import readout  # noqa: E402
from pointe import scoped_yes  # noqa: E402
from page_rig import CHROME, Browser, StubMac, fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")


def exact_request(tool: str, tool_input: dict) -> str:
    """The exact request as daemon.py writes Session.permission_full (and /voice/status sends it): hidden characters
    as escapes, inside the input."""
    return f"{readout.visible(tool)}\n{json.dumps(readout.visible(tool_input), ensure_ascii=False)}"


PUSH = exact_request("Bash", {"command": "git push origin release\u202e-fix"})  # a bidi override, shown as \u202e
TESTS = exact_request("Bash", {"command": "uv run pytest -q tests/test_invoices.py"})
SCOPES = [{"id": "a1c0ffee", "request": PUSH, "uses": 3}, {"id": "b2c0ffee", "request": TESTS, "uses": 0}]
REFUSED = "that is no longer approved again"  # daemon.scoped_revoke, 409


class ScopedMac(StubMac):
    """The stub Mac with the revoke route (daemon.scoped_revoke) and prefs that keep what the page saves."""

    def __init__(self):
        super().__init__()
        self.refuse = False
        self.saved: dict = {}

    def routes(self, app) -> None:
        app.router.add_post("/voice/scoped-yes/revoke", self._revoke)

    async def _revoke(self, request):
        body = await request.json()
        self.posts.append((request.path, body, 0.0))
        row = next((x for x in self.status["sessions"] if x["name"] == body.get("session")), None)
        if self.refuse or row is None or not any(v["id"] == body.get("id") for v in row.get("approving_again", [])):
            return web.json_response({"detail": REFUSED}, status=409)
        row["approving_again"] = [v for v in row["approving_again"] if v["id"] != body["id"]]
        return web.json_response({"ok": True})

    async def _prefs(self, request):
        answer = await super()._prefs(request)
        return web.json_response({**json.loads(answer.text), **self.saved})

    async def _post(self, request):
        answer = await super()._post(request)  # it reads the body: once read, can_read_body is False there
        path, body, _ = self.posts[-1]
        if path == "/voice/prefs" and scoped_yes.PREF in body:  # as prefs.Prefs.update: kept, and GET /voice/prefs says it
            self.saved[scoped_yes.PREF] = body[scoped_yes.PREF]
        return answer


def scoped_status(waiting: bool = False) -> dict:
    status = fixture(sessions=2, connected=True)
    row = status["sessions"][0]
    row["approving_again"] = [dict(v) for v in SCOPES]
    if waiting:  # the same session asks for something else meanwhile: its own card, as always
        row.update(waiting=True, working=False, request=TESTS.replace("test_invoices", "test_refunds"), request_id="perm-9",
                   voice_can_approve=True)
    return status


LINES = """[...document.querySelectorAll('#attention .scoped')].map(b => ({id: b.dataset.scope, who: b.querySelector('.what').textContent,
  line: b.querySelector('.need').textContent, request: b.querySelector('.need.exact').textContent,
  err: b.querySelector('.need.err').hidden ? '' : b.querySelector('.need.err').textContent,
  stop: b.querySelector('button').textContent, shown: b.getClientRects().length > 0}))"""


async def _run(script, status=None, prepare=None):
    stub = ScopedMac()
    stub.status = status or scoped_status()
    if prepare:
        prepare(stub)
    await stub.start()
    try:
        async with Browser() as browser:
            page = await browser.open(stub.url)
            await until(page, "document.querySelectorAll('#attention .scoped').length > 0")
            return await script(page, stub)
    finally:
        await stub.stop()


def test_each_scope_is_a_line_with_the_exact_request_how_often_and_who():
    async def look(page, stub):
        return await page.eval(LINES)
    used, unused = asyncio.run(_run(look))
    c = scoped_yes.COPY
    assert used == {"id": "a1c0ffee", "who": "s0-shop", "line": f"{c['card']} · {c['uses'].replace('{n}', '3')}", "request": PUSH,
                    "err": "", "stop": c["stop"], "shown": True}
    assert used["line"] == "Approved again for this session · Approved again 3 times"
    assert "\u202e" not in used["request"] and "\\u202e" in used["request"], "the hidden character is shown as its escape"
    assert unused["line"] == f"{c['card']} · {c['unused']}" == "Approved again for this session · Not needed again yet"
    assert unused["request"] == TESTS and unused["id"] == "b2c0ffee"


def test_stop_posts_the_session_and_the_scope_and_the_line_goes_when_the_mac_drops_it():
    async def stop(page, stub):
        await page.eval("document.querySelector('#attention .scoped[data-scope=\"a1c0ffee\"] button').click(); true")
        posted = await stub.posted("/voice/scoped-yes/revoke", 1)
        left = await until(page, "(l => l.length === 1 && l)([...document.querySelectorAll('#attention .scoped')].map(b => b.dataset.scope))")
        return posted, left
    posted, left = asyncio.run(_run(stop))
    assert posted == [{"session": "s0-shop", "id": "a1c0ffee"}]
    assert left == ["b2c0ffee"], "only the stopped one goes"


def test_a_stop_the_mac_refuses_says_not_stopped_and_the_line_stays():
    async def stop(page, stub):
        await page.eval("document.querySelector('#attention .scoped[data-scope=\"b2c0ffee\"] button').click(); true")
        await stub.posted("/voice/scoped-yes/revoke", 1)
        await until(page, "!document.querySelector('#attention .scoped[data-scope=\"b2c0ffee\"] .need.err').hidden")
        await page.eval("__fresh().then(() => true)")  # a poll after the refusal leaves it as it is
        return await page.eval(LINES), await page.eval("document.querySelector('#attention .scoped[data-scope=\"b2c0ffee\"] button').disabled")
    lines, disabled = asyncio.run(_run(stop, prepare=lambda stub: setattr(stub, "refuse", True)))
    assert [x["id"] for x in lines] == ["a1c0ffee", "b2c0ffee"]
    assert lines[1]["err"] == scoped_yes.COPY["failed"] == "Not stopped: try again." and lines[0]["err"] == ""
    assert disabled is False, "Stop can be tried again"


def test_a_request_of_the_same_session_still_gets_its_own_card_beside_the_lines():
    async def look(page, stub):
        await until(page, "!!document.querySelector('#attention .ask:not(.done)')")
        card = await page.eval("""(b => ({what: b.querySelector('.what').textContent, request: b.querySelector('.need.exact').textContent,
          buttons: [...b.querySelectorAll('.answer button')].map(x => x.textContent)}))(document.querySelector('#attention .ask:not(.done)'))""")
        order = await page.eval("[...document.getElementById('attention').children].map(b => b.dataset.scope || 'card')")
        return card, order, await page.eval(LINES)
    card, order, lines = asyncio.run(_run(look, scoped_status(waiting=True)))
    assert card["what"] == "s0-shop needs approval" and card["request"].endswith('test_refunds.py')
    assert card["buttons"] == ["Deny", "Approve"]
    assert order == ["card", "a1c0ffee", "b2c0ffee"], "the request first, then what is approved again"
    assert [x["line"] for x in lines] == ["Approved again for this session · Approved again 3 times",
                                          "Approved again for this session · Not needed again yet"]


SETTING = "(b => ({checked: b.checked, label: b.parentElement.textContent.trim(), hint: document.getElementById('pref-never-session-hint').textContent}))(document.getElementById('pref-never-session'))"


def test_the_setting_shows_what_the_mac_saved_and_saves_the_daemons_key():
    async def flip(page, stub):
        opened = "openSettings().then(() => settingsJump('g-permissions')); true"
        await page.eval(opened)
        await until(page, "document.getElementById('pref-never-session-hint').textContent.length > 0")
        await stub.polled(1)
        first = await until(page, f"(s => s.checked && s)({SETTING})")  # the Mac says on
        await page.eval("document.getElementById('pref-never-session').click(); saveSettings(); true")
        posted = [b for b in await stub.posted("/voice/prefs", 1) if scoped_yes.PREF in b]
        await until(page, "!document.getElementById('settingssheet').classList.contains('open')")
        await page.cdp("Page.navigate", {"url": stub.url})  # a fresh page: only the Mac's saved value can tick the box
        await page.wait_for_page()
        await page.eval(opened)
        await until(page, "document.getElementById('pref-never-session-hint').textContent.length > 0")
        await asyncio.sleep(0.3)
        return first, posted, await page.eval(SETTING)
    first, posted, after = asyncio.run(_run(flip, prepare=lambda stub: stub.saved.update({scoped_yes.PREF: True})))
    assert first == {"checked": True, "label": scoped_yes.COPY["setting"], "hint": scoped_yes.COPY["hint"]}
    assert len(posted) == 1 and posted[0][scoped_yes.PREF] is False
    assert after["checked"] is False, "the Mac kept off, and the page shows it"


def test_the_setting_is_off_when_the_mac_has_never_saved_it():
    async def look(page, stub):
        await page.eval("openSettings().then(() => settingsJump('g-permissions')); true")
        await until(page, "document.getElementById('pref-never-session-hint').textContent.length > 0")
        await asyncio.sleep(0.3)
        return await page.eval(SETTING)
    assert asyncio.run(_run(look))["checked"] is False
