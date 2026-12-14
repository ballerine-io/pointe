"""The page against the daemon's own routes: the stub Mac (tests/page_rig.py) answers /voice/status, /voice/sessions,
/voice/history and the focus, quiet and mode requests by asking the daemon (pointe/daemon.py through its test client), so
the Sessions manager, the mode control and the conversation in focus are drawn from what the daemon really sends, not
from a fixture written beside the page. Headless Chrome; skipped where it is not installed. Every name is made up.

uv run --locked pytest -q tests/test_sessions_page_daemon.py --runslow
"""

import asyncio
import os
import sys
from pathlib import Path

import pytest
from aiohttp import web

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, until  # noqa: E402
from test_orchestrator import add, client_for, d  # noqa: E402,F401

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

ASKED = ("/voice/focus", "/voice/quiet", "/voice/mode", "/voice/switch")


class DaemonMac(StubMac):
    """The stub Mac that passes the page's status, sessions, history and focus requests to the daemon."""

    def __init__(self, daemon):
        super().__init__()
        self.client = client_for(daemon)

    async def _status(self, request):
        self.status_hits += 1
        return web.json_response(self.client.get("/voice/status").json())

    async def _sessions(self, request):
        r = self.client.get("/voice/sessions")
        return web.json_response(r.json(), status=r.status_code)

    async def _history(self, request):
        r = self.client.get("/voice/history", params=dict(request.query))
        return web.json_response(r.json(), status=r.status_code)

    async def _post(self, request):
        if request.path not in ASKED:
            return await super()._post(request)
        body = await request.json()
        self.posts.append((request.path, body, 0.0))
        r = self.client.post(request.path, json=body)
        return web.json_response(r.json(), status=r.status_code)


@pytest.fixture
def three(d, monkeypatch):
    async def none():
        return []
    monkeypatch.setattr(d, "_discover", none)
    d.REGISTRY.gone.clear()
    add(d, "a", "alpha"), add(d, "b", "beta"), add(d, "c", "gamma")
    d.REGISTRY.set_active("a")
    yield d


def run(d, act):
    async def go():
        stub = await DaemonMac(d).start()
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.eval("__fresh()")
                return await act(page, stub)
        finally:
            await stub.stop()
    return asyncio.run(go())


def test_picking_two_in_the_manager_makes_the_daemon_hold_them_and_the_page_says_some_sessions(three):
    async def act(page, stub):
        await page.eval("openSessionsManager('select'); true")
        await until(page, "!!document.querySelector('#mgr-list .mrow[data-key=\"b\"] input')")
        for key in ("b", "c"):
            await page.eval(f"document.querySelector('#mgr-list .mrow[data-key=\"{key}\"] input').click(); true")
        await page.eval("document.getElementById('mgr-focus').click(); true")
        await until(page, "document.getElementById('m-some').getAttribute('aria-pressed') === 'true'")
        rows = await page.eval("[...document.querySelectorAll('#list .s')].map(r => [r.querySelector('.nm').textContent, r.classList.contains('on')])")
        return await page.eval("document.getElementById('m-some').textContent"), rows
    some, rows = run(three, act)
    assert some == "Some sessions · 2", some
    assert sorted(rows) == [["alpha", False], ["beta", True], ["gamma", True]], rows
    assert [s.id for s in three._in_focus_sessions()] == ["b", "c"]


def test_keep_quiet_from_the_menu_is_the_daemons_keep_quiet_and_the_row_says_so(three):
    async def act(page, stub):
        await page.eval("openSessionsManager(); true")
        await until(page, "!!document.querySelector('#mgr-list .mrow[data-key=\"c\"] .mmore')")
        await page.eval("document.querySelector('#mgr-list .mrow[data-key=\"c\"] .mmore').click(); true")
        await until(page, "!!document.querySelector('#mgr-list .mrow[data-key=\"c\"] [data-fid=\"quiet\"]')")
        await page.eval("document.querySelector('#mgr-list .mrow[data-key=\"c\"] [data-fid=\"quiet\"]').click(); true")
        return await until(page, "document.querySelector('#mgr-list .mrow[data-key=\"c\"] .mnote').textContent")
    assert run(three, act) == "kept quiet"
    assert three.REGISTRY.sessions["c"].quiet


def test_the_manager_draws_the_daemons_rows_with_their_labels_and_last_activity(three):
    async def act(page, stub):
        await page.eval("openSessionsManager(); true")
        await until(page, "document.querySelectorAll('#mgr-list .mrow').length === 3")
        return await page.eval("""[...document.querySelectorAll('#mgr-list .mrow')].map(r => [r.dataset.key,
            r.querySelector('.mname bdi').textContent, (r.querySelector('.mlabel') || {}).textContent || '', r.querySelector('.mstate').textContent])""")
    got = run(three, act)
    status = client_for(three).get("/voice/status").json()["sessions"]
    labels = {r["id"]: r.get("label", "") for r in status}
    assert sorted(g[0] for g in got) == ["a", "b", "c"], got
    # the label under the name, unless it is the name itself (a session named by its folder keeps the folder's name)
    assert all(g[2] == (labels[g[0]] if labels[g[0]] and labels[g[0]].lower() != g[1].lower() else "") for g in got), (got, labels)
    assert all(g[3] in ("idle", "working", "needs you", "approve", "offline") for g in got), got
