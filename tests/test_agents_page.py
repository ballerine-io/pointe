"""Settings → Agents on the page (ui.html; agent_routes.py, docs/design/agents.md): the Connect an agent form and Remove.
The form offers the Mac's kinds, refuses an empty field itself, posts what /voice/agents takes, shows the Mac's refusal
in its words, and the agent joins the list with the line on where its words go; Remove asks once more, then deletes.
Headless Chrome against a stub Mac (tests/page_rig.py) that checks a new agent with the daemon's own rules
(agents.name_problem, url_problem, secret_problem); skipped where that Chrome is not installed. Every name, address and
token is made up.

uv run --locked --group test-tools pytest -q tests/test_agents_page.py --runslow
"""

import asyncio
import os
import sys
from pathlib import Path

import pytest
from aiohttp import web

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT), str(Path(__file__).resolve().parent)]
from pointe import agents  # noqa: E402
from page_rig import CHROME, Browser, StubMac, fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

KINDS = [{"kind": k, "title": t, "approvals": k in ("openclaw", "hermes")} for k, (t, _) in agents.KINDS.items()]  # agents_list
LUKE = {**agents.Agent(name="luke", kind="hermes", url="http://127.0.0.1:8642").public(), "state": "online", "approvals": True}
VENDORS = ["Soniox", "ElevenLabs"]
TOKEN = "synthetic-token-not-a-key"


class AgentsMac(StubMac):
    """The stub Mac with /voice/agents: GET the list and kinds, POST checks and adds, DELETE removes (agent_routes)."""

    def __init__(self):
        super().__init__()
        self.agents = [dict(LUKE)]
        self.deleted: list[str] = []
        self.refuse_delete = ""
        self.lists = 0  # GET /voice/agents served
        self.lists_at_delete = 0

    def routes(self, app) -> None:
        app.router.add_get("/voice/agents", self._list)
        app.router.add_post("/voice/agents", self._add)
        app.router.add_delete("/voice/agents/{name}", self._remove)

    def _count(self) -> None:
        self.status["agents"] = {"count": len(self.agents)}

    async def _list(self, request):
        self.lists += 1
        return web.json_response({"enabled": True, "agents": self.agents, "kinds": KINDS})

    async def _add(self, request):  # Agents.add, with the check against the agent itself passing
        body = await request.json()
        self.posts.append((request.path, body, 0.0))
        kind, name, url = str(body.get("kind") or ""), str(body.get("name") or "").strip(), agents.normalized(body.get("url"))
        if kind not in agents.KINDS:
            return web.Response(status=409, text=f"Choose the kind of agent: {', '.join(agents.KINDS)}.")
        if problem := agents.name_problem(name) or agents.url_problem(url) or agents.secret_problem(body.get("secret")):
            return web.Response(status=409, text=problem)
        if any(a["name"] == name for a in self.agents):
            return web.Response(status=409, text=f"An agent is already called {name}. Remove it first, or choose another name.")
        made = agents.Agent(name=name, kind=kind, url=url, agent=str(body.get("agent") or "").strip()[:80])
        entry = {**made.public(), "state": "unknown", "approvals": kind in ("openclaw", "hermes")}
        self.agents.append(entry)
        self._count()
        self.status["agent_disclosure"] = {"agent": name, "vendors": VENDORS, "line": agents.vendors_line(VENDORS, name)}
        return web.json_response({**entry, "vendors_line": agents.vendors_line(VENDORS, name)})

    async def _remove(self, request):
        name = request.match_info["name"]
        self.deleted.append(name)
        self.lists_at_delete = self.lists
        if self.refuse_delete:
            return web.Response(status=404, text=self.refuse_delete)
        self.agents = [a for a in self.agents if a["name"] != name]
        self._count()
        return web.json_response({"ok": True})


async def _run(script, prepare=None):
    stub = AgentsMac()
    stub.status = {**fixture(sessions=2, connected=True), "agents": {"count": 1}, "agents_setting": {"on": True, "forced": False}}
    if prepare:
        prepare(stub)
    await stub.start()
    try:
        async with Browser() as browser:
            page = await browser.open(stub.url)
            await page.eval("openSettings().then(() => settingsJump('agents')); true")
            await until(page, "document.querySelectorAll('#agents-list li').length > 0 && document.getElementById('agent-kind').options.length > 0")
            return await script(page, stub)
    finally:
        await stub.stop()


LIST = "[...document.querySelectorAll('#agents-list li')].map(li => [li.querySelector('.mn').textContent, li.querySelector('.mmeta').textContent])"
FORM = """({kinds: [...document.getElementById('agent-kind').options].map(o => [o.value, o.text]), kind: document.getElementById('agent-kind').value,
  name: document.getElementById('agent-name').value, idShown: !document.getElementById('agent-id-f').hidden,
  idHint: document.getElementById('agent-id').placeholder, secretType: document.getElementById('agent-secret').type,
  secret: document.getElementById('agent-secret').value, err: document.getElementById('agents-err').textContent,
  done: document.getElementById('agents-done').textContent, adding: document.getElementById('agent-adding').textContent})"""


def fill(kind: str, name: str | None, url: str, secret: str, agent: str = "") -> str:
    """Pick the kind as a person does (its change handler runs), then type the fields, then press Connect."""
    named = "" if name is None else f"$('agent-name').value = {name!r};"
    return (f"(() => {{ const k = $('agent-kind'); k.value = {kind!r}; k.dispatchEvent(new Event('change')); {named}"
            f"$('agent-url').value = {url!r}; $('agent-secret').value = {secret!r}; $('agent-id').value = {agent!r};"
            f"$('agent-addbtn').click(); return true; }})()")


def test_the_form_offers_the_macs_kinds_and_the_agent_field_only_where_it_applies():
    async def look(page, stub):
        first = await page.eval(FORM)
        await page.eval("(k => { k.value = 'hermes'; k.dispatchEvent(new Event('change')); })($('agent-kind')); true")
        hermes = await page.eval(FORM)
        await page.eval("(k => { k.value = 'openai'; k.dispatchEvent(new Event('change')); })($('agent-kind')); true")
        return first, hermes, await page.eval(FORM), await page.eval(LIST)
    first, hermes, openai, listed = asyncio.run(_run(look))
    assert first["kinds"] == [["openclaw", "OpenClaw"], ["hermes", "Hermes Agent"], ["a2a", "Any A2A agent"],
                              ["openai", "Any OpenAI-compatible agent"]]
    assert (first["kind"], first["name"], first["idShown"], first["idHint"]) == ("openclaw", "openclaw", True, "main")
    assert first["secretType"] == "password", "the token is never shown as it is typed"
    assert (hermes["name"], hermes["idShown"]) == ("hermes", False), "a kind's name follows the kind until one is typed"
    assert (openai["idShown"], openai["idHint"]) == (True, "model")
    assert listed == [["luke", "Hermes Agent · http://127.0.0.1:8642 · answers · approvals come to you"]]


def test_an_empty_field_is_refused_on_the_page_and_nothing_is_sent():
    async def empty(page, stub):
        await page.eval(fill("openclaw", "mika", "127.0.0.1:18789", ""))
        await asyncio.sleep(0.3)
        return await page.eval(FORM), [p for p, _, _ in stub.posts if p == "/voice/agents"]
    form, posts = asyncio.run(_run(empty))
    assert form["err"] == "A name, an address and a token are needed." and posts == []


def test_the_macs_refusal_is_shown_in_its_words_and_the_form_keeps_what_was_typed():
    async def refused(page, stub):
        await page.eval(fill("openclaw", "mika", "http://agents.example.com:18789", TOKEN))
        await stub.posted("/voice/agents", 1)
        await until(page, "document.getElementById('agents-err').textContent")
        return await page.eval(FORM), await page.eval(LIST)
    form, listed = asyncio.run(_run(refused))
    assert form["err"] == agents.url_problem("http://agents.example.com:18789")
    assert form["err"] == "Plain http only to this machine or a private network: use https for an agent on the internet."
    assert form["secret"] == TOKEN and form["adding"] == "" and len(listed) == 1


def test_connect_posts_the_fields_and_the_agent_joins_the_list_with_where_its_words_go():
    async def connect(page, stub):
        await page.eval(fill("openclaw", "mika", "127.0.0.1:18789", TOKEN, "main"))
        posted = await stub.posted("/voice/agents", 1)
        listed = await until(page, f"(l => l.length === 2 && l)({LIST})")
        await until(page, "!!document.getElementById('agent-disclosure-ok')")
        told = await page.eval("document.querySelector('#agent-disclosure .ask').textContent")
        await page.eval("document.getElementById('agent-disclosure-ok').click(); true")
        seen = await stub.posted("/voice/agents/seen", 1)
        return posted, listed, await page.eval(FORM), told, seen
    posted, listed, form, told, seen = asyncio.run(_run(connect))
    assert posted == [{"kind": "openclaw", "name": "mika", "url": "127.0.0.1:18789", "secret": TOKEN, "agent": "main"}]
    assert listed[1] == ["mika", "OpenClaw · http://127.0.0.1:18789 · not checked yet · approvals come to you"]
    assert form["done"] == "mika is in your voice." and form["err"] == ""
    assert form["secret"] == "", "the token leaves the page once the Mac has it"
    assert told == "mika is in your voice." + agents.vendors_line(VENDORS, "mika") + "OK"
    assert seen == [{"name": "mika"}]


def test_remove_asks_once_more_then_deletes_and_the_agent_leaves_the_list():
    async def remove(page, stub):
        await page.eval("document.getElementById('agent-remove-luke').click(); true")
        await page.eval("__fresh().then(() => true)")
        asked = await page.eval("[document.getElementById('agent-remove-luke').textContent, document.getElementById('agent-remove-luke').className]")
        deleted_before = list(stub.deleted)
        await page.eval("document.getElementById('agent-remove-luke').click(); true")
        gone = await until(page, f"(l => l.length === 0 && 'empty')({LIST})")
        return asked, deleted_before, stub.deleted, gone, await page.eval(FORM), await page.eval("!document.getElementById('agents-none').hidden")
    asked, before, deleted, gone, form, none = asyncio.run(_run(remove))
    assert asked == ["Remove luke?", "sure"] and before == [], "the first click only asks"
    assert deleted == ["luke"] and gone == "empty" and none
    assert form["done"] == "luke is no longer in your voice."


def test_a_remove_the_mac_refuses_says_why_and_the_agent_stays():
    async def remove(page, stub):
        # Every redraw is seen, not only the list at the end: while the list is fetched again it once went blank.
        await page.eval("window.__blank = false; new MutationObserver(() => { if (!document.querySelector('#agents-list li')) "
                        "window.__blank = true; }).observe(document.getElementById('agents-list'), {childList: true}); true")
        for _ in range(2):
            await page.eval("document.getElementById('agent-remove-luke').click(); true")
        await until(page, "document.getElementById('agents-err').textContent")
        for _ in range(100):  # the page fetches the list again after the refusal; then one more poll, drawn
            if stub.lists > stub.lists_at_delete:
                break
            await asyncio.sleep(0.1)
        await page.eval("__fresh().then(() => true)")
        return stub.deleted, await page.eval(FORM), await page.eval(LIST), await page.eval("window.__blank")
    deleted, form, listed, blank = asyncio.run(_run(remove, prepare=lambda stub: setattr(stub, "refuse_delete", "No agent is called luke.")))
    assert deleted == ["luke"] and form["err"] == "No agent is called luke." and form["done"] == ""
    assert [n for n, _ in listed] == ["luke"] and not blank, "the agent stays on the list, even while it is fetched again"
