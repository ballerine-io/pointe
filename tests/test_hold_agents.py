"""Hold without a call for Codex and OpenCode (docs/features/inbox.md, "Which agents, and why"), against fake services
that speak their protocols as the installed versions do (Codex 0.160.0, OpenCode v2.3.2): with no
call an approvals-only watcher brings a request to Pointe, it waits for a live screen, the agent's own prompt keeps it
all along, an answer anywhere clears it everywhere, the deadline hands it back, and nothing approves what the card did
not show. Each agent: held / answered in Pointe / answered in the agent / deadline / no live screen / old version."""

import asyncio
import json
import sys
import tempfile
from pathlib import Path

import pytest
from aiohttp import web

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe import attention  # noqa: E402
from pointe import presence  # noqa: E402
from pointe.harnesses.codex import Codex, Connection  # noqa: E402
from pointe.harnesses.opencode import OpenCode, Service  # noqa: E402
from pointe.sessions import Session  # noqa: E402
from test_codex import THREAD, FakeCodex  # noqa: E402
from test_hold_without_call import Clock, client, page, until  # noqa: E402
from test_opencode import FakeOpenCode  # noqa: E402
from test_orchestrator import d, fake_conn  # noqa: E402,F401  (d is a fixture)


@pytest.fixture
def h(d, monkeypatch, tmp_path):
    """The daemon with no call, no screen reported yet, and no approvals watcher left from another test."""
    monkeypatch.setattr(d, "PRESENCE", presence.Presence(Clock()))
    monkeypatch.setattr(d, "_APPROVAL_WATCH", {})
    monkeypatch.setattr(d.harnesses.HOST, "state_dir", tmp_path)
    monkeypatch.setattr("pointe.sessions.TERMINAL_NEWS_AFTER_SECS", 0.0)  # a wait at its own prompt is listed at once here
    d.harnesses.names()  # the registry loaded, so a test can put its own adapter in
    return d


def _item(h, s, request_id):
    return h.ATTENTION.find(attention.permission_key(s.id, request_id))


async def _inbox(h):
    async with client(h, cli=True) as c:
        return (await c.get("/voice/inbox")).json()["needs_you"]


async def _approve(h, s, decision="allow"):
    async with client(h, cli=True) as c:
        rid = s.permission_id
        return await c.post("/voice/approve", json={"session": s.name, "request_id": rid, "decision": decision,
                                                    "action_digest": _item(h, s, rid).action_digest})


async def _stop(h):
    for tasks in h._APPROVAL_WATCH.values():
        for t in tasks:
            t.cancel()
    await asyncio.gather(*[t for ts in h._APPROVAL_WATCH.values() for t in ts], return_exceptions=True)
    h._APPROVAL_WATCH.clear()


# ---------- OpenCode ----------

class Everyone:
    """An event stream every client gets whole, as OpenCode's service sends it: the approvals watcher and a call's or a
    watch's each have their own connection."""

    def __init__(self, heard=False):
        self.clients, self.written, self.heard = [], [], heard

    async def put(self, event: dict) -> None:
        assert self.clients or not self.heard, "nobody listens: a test that expects nothing would prove nothing"
        for client_ in self.clients:
            client_.put_nowait(event)


class Service2(FakeOpenCode):
    """OpenCode v2's service as the hold sees it: its version, a pending list a reply empties (a second reply is 404, as
    in v2.3.2), and `permission.replied` to every client of the stream."""

    def __init__(self, version="2.3.2"):
        super().__init__()
        self.version = version
        self.list_fails = False
        self.events = Everyone()

    async def list_permissions(self, request):
        if self.list_fails:
            return web.json_response({"error": "busy"}, status=500)
        return await super().list_permissions(request)

    def app(self) -> web.Application:
        app = super().app()
        app.router.add_get("/api/info", self.info)
        return app

    async def event_stream(self, request):
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await response.prepare(request)
        await response.write(b'data: {"type": "server.connected", "data": {}}\n\n')
        mine = asyncio.Queue()
        self.events.clients.append(mine)
        try:
            while True:
                event = await mine.get()
                await response.write(f"data: {json.dumps(event)}\n\n".encode())
                self.events.written.append(event["type"])
        finally:
            self.events.clients.remove(mine)

    async def info(self, request):
        if self.version is None:
            return web.json_response({"error": "not found"}, status=404)
        return web.json_response({"version": self.version, "pid": 1, "urls": [], "paths": {"tmp": "/tmp"}})

    async def reply(self, request):
        rid = request.match_info["rid"]
        if rid not in {p["id"] for p in self.permissions}:
            return web.json_response({"error": "not found"}, status=404)
        self.replies.append((rid, await request.json()))
        self.permissions = [p for p in self.permissions if p["id"] != rid]
        return web.json_response({})

    async def ask(self, rid="per_1", action="read", resources=("/home/me/.aws/credentials",), **extra):
        """A request held with no call: a read outside the project (a shell request is not held, see
        test_request_shown_whole.py)."""
        request = {"id": rid, "sessionID": "ses_live", "action": action, "resources": list(resources), **extra}
        self.permissions.append(request)
        await self.events.put({"type": "permission.asked", "data": request})

    async def answer_in_opencode(self, rid="per_1", reply="once"):
        """The user answers in OpenCode's own prompt (its TUI): the request leaves the list, every client hears it."""
        self.permissions = [p for p in self.permissions if p["id"] != rid]
        await self.events.put({"type": "permission.replied", "data": {"sessionID": "ses_live", "requestID": rid, "reply": reply}})


async def _opencode(h, monkeypatch, fake, tmp_path):
    runner = web.AppRunner(fake.app(), shutdown_timeout=0.2)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    oc = OpenCode(Service(url=f"http://127.0.0.1:{port}", password="test-only"))
    monkeypatch.setitem(h.harnesses._HARNESSES, "opencode", oc)
    s = Session(id="ses_live", name="shop", cwd=str(tmp_path), pid=0, transcript=str(oc.mirror_path("ses_live")),
                harness="opencode")
    h.REGISTRY.add(s)
    await h._probe_harnesses()  # with no call the liveness loop probes it, and learns the service's version
    await h._approval_watchers()
    await asyncio.sleep(0.3)  # the event stream is open
    return runner, oc, s


async def _close(h, runner, oc):
    await _stop(h)
    await oc.service.close()
    await runner.cleanup()


@pytest.fixture
def oc_fast(monkeypatch):
    monkeypatch.setattr("pointe.harnesses.opencode.RESYNC_SECS", 0.2)


def test_opencode_with_no_call_and_a_live_screen_is_held_and_pointe_approve_answers_it(h, monkeypatch, tmp_path, oc_fast):
    fake = Service2()
    page(h)

    async def go():
        runner, oc, s = await _opencode(h, monkeypatch, fake, tmp_path)
        try:
            assert "ses_live" in h._APPROVAL_WATCH  # followed for its requests only
            await fake.ask()
            assert await until(lambda: bool(s.permission_id))
            [row] = await _inbox(h)
            assert row["trust"] == "held" and row["can_approve"] and ".aws/credentials" in row["request"]
            assert fake.permissions  # OpenCode's own prompt still has it meanwhile
            r = await _approve(h, s)
            assert r.status_code == 200
            assert await until(lambda: bool(fake.replies))
            assert fake.replies == [("per_1", {"decision": "once"})]
            assert not await _inbox(h)
            assert not OpenCode.mirror_path("ses_live").exists()  # no record kept, nothing for a model to read
        finally:
            await _close(h, runner, oc)

    asyncio.run(go())


def test_opencode_denied_in_pointe_is_rejected_in_opencode(h, monkeypatch, tmp_path, oc_fast):
    fake = Service2()
    page(h)

    async def go():
        runner, oc, s = await _opencode(h, monkeypatch, fake, tmp_path)
        try:
            await fake.ask()
            assert await until(lambda: bool(s.permission_id))
            assert (await _approve(h, s, "deny")).status_code == 200
            assert await until(lambda: bool(fake.replies))
            assert fake.replies[0][0] == "per_1" and fake.replies[0][1]["decision"] == "reject"
        finally:
            await _close(h, runner, oc)

    asyncio.run(go())


def test_opencode_answered_in_its_own_prompt_clears_everywhere_and_a_later_tap_is_refused(h, monkeypatch, tmp_path, oc_fast):
    fake = Service2()
    page(h)

    async def go():
        runner, oc, s = await _opencode(h, monkeypatch, fake, tmp_path)
        try:
            await fake.ask()
            assert await until(lambda: bool(s.permission_id))
            rid = s.permission_id
            digest = _item(h, s, rid).action_digest
            await fake.answer_in_opencode()
            assert await until(lambda: not s.permission_id, 3)
            assert not await _inbox(h)
            assert _item(h, s, rid).state == "handed_back"
            async with client(h, cli=True) as c:
                r = await c.post("/voice/approve", json={"session": "shop", "request_id": rid, "decision": "allow",
                                                         "action_digest": digest})
            assert r.status_code == 409
            assert fake.replies == []  # never a second answer
            assert s.blocked_on == ""  # nothing waits at its prompt either
        finally:
            await _close(h, runner, oc)

    asyncio.run(go())


def test_opencode_answered_in_its_own_prompt_is_let_go_on_its_event_alone(h, monkeypatch, tmp_path, oc_fast):
    """permission.replied ends the hold even when the pending list cannot be read."""
    fake = Service2()
    page(h)

    async def go():
        runner, oc, s = await _opencode(h, monkeypatch, fake, tmp_path)
        try:
            await fake.ask()
            assert await until(lambda: bool(s.permission_id))
            fake.list_fails = True
            await fake.answer_in_opencode()
            assert await until(lambda: not s.permission_id, 3)
            assert fake.replies == []
        finally:
            await _close(h, runner, oc)

    asyncio.run(go())


def test_opencode_request_dropped_with_no_event_is_let_go(h, monkeypatch, tmp_path, oc_fast):
    """An interrupt in OpenCode drops a pending request and sends no permission.replied (v2.3.2): the list says it."""
    fake = Service2()
    page(h)

    async def go():
        runner, oc, s = await _opencode(h, monkeypatch, fake, tmp_path)
        try:
            await fake.ask()
            assert await until(lambda: bool(s.permission_id))
            fake.permissions.clear()
            assert await until(lambda: not s.permission_id, 3)
            assert fake.replies == []
        finally:
            await _close(h, runner, oc)

    asyncio.run(go())


def test_opencode_at_its_deadline_goes_back_to_its_own_prompt_and_is_not_held_again(h, monkeypatch, tmp_path, oc_fast):
    fake = Service2()
    monkeypatch.setattr(OpenCode, "permission_deadline", 1.5)
    page(h)

    async def go():
        runner, oc, s = await _opencode(h, monkeypatch, fake, tmp_path)
        try:
            await fake.ask()
            assert await until(lambda: bool(s.permission_id))
            rid = s.permission_id
            assert await until(lambda: not s.permission_id, 4)
            await asyncio.sleep(1.0)  # the 0.2 s poll still lists it: it is not put to the user again
            assert not s.permission_id
            [row] = await _inbox(h)  # the screens say where it waits now, and offer no approve (a read syncs the store)
            assert _item(h, s, rid).state == "handed_back" and fake.replies == []
            assert row["trust"] == "reported" and not row["can_approve"] and "terminal" in row["words"]
            await fake.answer_in_opencode()
            assert await until(lambda: not s.blocked_on, 3)
            assert not await _inbox(h)
        finally:
            await _close(h, runner, oc)

    asyncio.run(go())


def test_opencode_with_no_live_screen_is_not_held_and_its_prompt_keeps_it(h, monkeypatch, tmp_path, oc_fast):
    fake = Service2()

    async def go():
        runner, oc, s = await _opencode(h, monkeypatch, fake, tmp_path)
        try:
            await fake.ask()
            assert await until(lambda: s.blocked_on == "permission prompt", 3)
            assert not s.permission_id and fake.replies == [] and fake.permissions
            [row] = await _inbox(h)
            assert row["trust"] == "reported" and not row["can_approve"]
            page(h)  # a screen that comes later does not take it: decided when it came
            await asyncio.sleep(0.6)
            assert not s.permission_id
        finally:
            await _close(h, runner, oc)

    asyncio.run(go())


@pytest.mark.parametrize("version", ["2.0.3", None])
def test_an_opencode_too_old_or_unknown_is_not_held_or_followed(h, monkeypatch, tmp_path, oc_fast, version):
    """Before v2.0.4 the reply route took `reply`, not `decision`; a service that names no version is not guessed at."""
    fake = Service2(version)
    page(h)

    async def go():
        runner, oc, s = await _opencode(h, monkeypatch, fake, tmp_path)
        try:
            assert "ses_live" not in h._APPROVAL_WATCH and h._nobody_hears(s)
            await fake.ask()
            await asyncio.sleep(0.6)
            assert not s.permission_id and fake.replies == []
        finally:
            await _close(h, runner, oc)

    asyncio.run(go())


def test_an_opencode_edit_is_never_held_with_no_call(h, monkeypatch, tmp_path, oc_fast):
    """An edit's request names its file, not the change: the card could not show what a yes lets run."""
    fake = Service2()
    page(h)

    async def go():
        runner, oc, s = await _opencode(h, monkeypatch, fake, tmp_path)
        try:
            await fake.ask(action="edit", resources=["src/app.py"])
            assert await until(lambda: s.blocked_on == "permission prompt", 3)
            assert not s.permission_id and fake.replies == []
        finally:
            await _close(h, runner, oc)

    asyncio.run(go())


# ---------- Codex ----------

class CodexDaemon(FakeCodex):
    """Codex 0.160's app-server as the hold sees it: its version in `initialize`, a server request sent to every
    subscribed client, and `serverRequest/resolved` once a client answered."""

    def __init__(self, path, version="0.160.0"):
        super().__init__(path)
        self.version = version

    def answer(self, method, params):
        if method == "initialize":
            return {"userAgent": f"codex_cli_rs/{self.version} (Mac OS 26.2.0; arm64) iTerm.app/3.6.6 (pointe; 1.0.0)"
                    if self.version else "fake"}, None
        return super().answer(method, params)

    async def ask(self, request_id=3, method="item/commandExecution/requestApproval", **params):
        command = {"environmentId": "local"} if method == "item/commandExecution/requestApproval" else {}
        await self.push(method, {"threadId": THREAD, "itemId": "it1", "turnId": "turn9",  # as 0.160.0 sends it
                                 "command": "/bin/zsh -lc 'rm -rf build'", "cwd": "/repo", "startedAtMs": 1,
                                 "availableDecisions": ["accept", "decline", "cancel"], **command, **params},
                        request_id=request_id)

    async def answer_in_tui(self, request_id=3):
        await self.push("serverRequest/resolved", {"threadId": THREAD, "requestId": request_id})

    async def handle(self, ws):
        """As FakeCodex, and an answer from any client is followed by serverRequest/resolved to every client."""
        self.clients.append(ws)
        try:
            async for raw in ws:
                import json

                m = json.loads(raw)
                if "method" not in m:
                    self.replies.append((m.get("id"), m.get("result")))
                    await self.answer_in_tui(m.get("id"))
                    continue
                self.calls.append((m["method"], m.get("params") or {}))
                if "id" in m:
                    result, error = self.answer(m["method"], m.get("params") or {})
                    await ws.send(json.dumps({"jsonrpc": "2.0", "id": m["id"],
                                              **({"error": {"message": error}} if error else {"result": result})}))
        finally:
            self.clients.remove(ws)


async def _codex(h, monkeypatch, fake):
    await fake.start()
    cx = Codex(Connection(fake.path))
    monkeypatch.setitem(h.harnesses._HARNESSES, "codex", cx)
    s = Session(id=THREAD, name="harbor", cwd="/repo", pid=0, transcript=str(cx.mirror_path(THREAD)), harness="codex")
    h.REGISTRY.add(s)
    await h._probe_harnesses()  # with no call the liveness loop probes it: the link's `initialize` names the version
    await h._approval_watchers()
    assert await until(lambda: any(m == "thread/resume" for m, _ in fake.calls), 3)  # subscribed to the thread
    return cx, s


async def _close_codex(h, cx, fake):
    await _stop(h)
    await cx.link.close()
    await fake.stop()


@pytest.fixture
def cx_fake():
    short = Path(tempfile.mkdtemp(prefix="cx", dir="/tmp"))  # a Unix socket path must stay under ~100 characters
    yield lambda **k: CodexDaemon(short / "s.sock", **k)
    import shutil

    shutil.rmtree(short, ignore_errors=True)


def test_codex_with_no_call_and_a_live_screen_is_held_and_pointe_approve_answers_it(h, monkeypatch, cx_fake):
    fake = cx_fake()
    page(h)

    async def go():
        cx, s = await _codex(h, monkeypatch, fake)
        try:
            assert THREAD in h._APPROVAL_WATCH
            await fake.ask()
            assert await until(lambda: bool(s.permission_id))
            [row] = await _inbox(h)
            assert row["trust"] == "held" and row["can_approve"] and "rm -rf build" in row["request"]
            await asyncio.sleep(0.5)
            assert fake.replies == []  # nothing sent meanwhile: the TUI's own prompt still answers it
            assert (await _approve(h, s)).status_code == 200
            assert await until(lambda: bool(fake.replies))
            assert fake.replies == [(3, {"decision": "accept"})]
            assert not await _inbox(h)
            assert not Codex.mirror_path(THREAD).exists()  # no record kept, nothing for a model
        finally:
            await _close_codex(h, cx, fake)

    asyncio.run(go())


def test_codex_denied_in_pointe_is_declined_in_codex(h, monkeypatch, cx_fake):
    fake = cx_fake()
    page(h)

    async def go():
        cx, s = await _codex(h, monkeypatch, fake)
        try:
            await fake.ask()
            assert await until(lambda: bool(s.permission_id))
            assert (await _approve(h, s, "deny")).status_code == 200
            assert await until(lambda: bool(fake.replies))
            assert fake.replies == [(3, {"decision": "decline"})]
        finally:
            await _close_codex(h, cx, fake)

    asyncio.run(go())


def test_codex_answered_in_its_tui_clears_everywhere_and_a_later_tap_is_refused(h, monkeypatch, cx_fake):
    fake = cx_fake()
    page(h)

    async def go():
        cx, s = await _codex(h, monkeypatch, fake)
        try:
            await fake.ask()
            assert await until(lambda: bool(s.permission_id))
            rid = s.permission_id
            digest = _item(h, s, rid).action_digest
            await fake.answer_in_tui()
            assert await until(lambda: not s.permission_id, 3)
            assert not await _inbox(h) and _item(h, s, rid).state == "handed_back"
            async with client(h, cli=True) as c:
                r = await c.post("/voice/approve", json={"session": "harbor", "request_id": rid, "decision": "allow",
                                                         "action_digest": digest})
            assert r.status_code == 409 and fake.replies == []
            assert s.blocked_on == ""
        finally:
            await _close_codex(h, cx, fake)

    asyncio.run(go())


def test_codex_at_its_deadline_goes_back_to_its_tui(h, monkeypatch, cx_fake):
    fake = cx_fake()
    monkeypatch.setattr(Codex, "permission_deadline", 1.5)
    page(h)

    async def go():
        cx, s = await _codex(h, monkeypatch, fake)
        try:
            await fake.ask()
            assert await until(lambda: bool(s.permission_id))
            rid = s.permission_id
            assert await until(lambda: not s.permission_id, 4)
            [row] = await _inbox(h)  # a read syncs the store
            assert _item(h, s, rid).state == "handed_back" and fake.replies == []
            assert row["trust"] == "reported" and not row["can_approve"] and "terminal" in row["words"]
            await fake.answer_in_tui()
            assert await until(lambda: not s.blocked_on, 3)
        finally:
            await _close_codex(h, cx, fake)

    asyncio.run(go())


def test_codex_with_no_live_screen_is_not_held_and_its_tui_keeps_it(h, monkeypatch, cx_fake):
    fake = cx_fake()

    async def go():
        cx, s = await _codex(h, monkeypatch, fake)
        try:
            await fake.ask()
            assert await until(lambda: s.blocked_on == "permission prompt", 3)
            assert not s.permission_id and fake.replies == []
        finally:
            await _close_codex(h, cx, fake)

    asyncio.run(go())


def test_codex_sends_a_pending_request_again_on_resume_and_it_is_held_once(h, monkeypatch, cx_fake):
    """thread/resume sends the requests still pending to the client that resumes (a reconnect, a call's watcher): one
    request is one item, and once its deadline handed it back it is not held again."""
    fake = cx_fake()
    monkeypatch.setattr(Codex, "permission_deadline", 1.5)
    page(h)

    async def go():
        cx, s = await _codex(h, monkeypatch, fake)
        try:
            await fake.ask()
            assert await until(lambda: bool(s.permission_id))
            rid = s.permission_id
            await fake.ask()  # the same request id again
            await asyncio.sleep(0.5)
            assert s.permission_id == rid and len(await _inbox(h)) == 1
            assert await until(lambda: not s.permission_id, 4)  # its deadline
            await asyncio.sleep(1.2)
            assert not s.permission_id and fake.replies == []
            await fake.ask()  # a reconnect sends it once more: still its TUI's
            await asyncio.sleep(1.2)
            assert not s.permission_id
        finally:
            await _close_codex(h, cx, fake)

    asyncio.run(go())


def test_a_call_that_starts_while_codex_is_held_keeps_it_and_its_tui_still_clears_it(h, monkeypatch, cx_fake):
    """The call's own workers take over the thread; the request already held stays held, and an answer in the TUI
    still ends it."""
    fake = cx_fake()
    page(h)

    async def go():
        cx, s = await _codex(h, monkeypatch, fake)
        try:
            await fake.ask()
            assert await until(lambda: bool(s.permission_id))
            h.state.conn = fake_conn()
            await h._approval_watchers()
            assert THREAD not in h._APPROVAL_WATCH
            await asyncio.sleep(1.2)
            assert s.permission_id
            await fake.answer_in_tui()
            assert await until(lambda: not s.permission_id, 3)
            assert fake.replies == []
        finally:
            h.state.conn = None
            await _close_codex(h, cx, fake)

    asyncio.run(go())


@pytest.mark.parametrize("version", ["0.130.9", None])
def test_a_codex_too_old_or_unknown_is_not_held_or_followed(h, monkeypatch, cx_fake, version):
    fake = cx_fake(version=version)
    page(h)

    async def go():
        await fake.start()
        cx = Codex(Connection(fake.path))
        monkeypatch.setitem(h.harnesses._HARNESSES, "codex", cx)
        s = Session(id=THREAD, name="harbor", cwd="/repo", pid=0, transcript=str(cx.mirror_path(THREAD)), harness="codex")
        h.REGISTRY.add(s)
        try:
            await h._probe_harnesses()
            await h._approval_watchers()
            assert THREAD not in h._APPROVAL_WATCH and h._nobody_hears(s)
            assert not any(m == "thread/resume" for m, _ in fake.calls)
        finally:
            await _close_codex(h, cx, fake)

    asyncio.run(go())


@pytest.mark.parametrize("asked", [
    {"method": "item/fileChange/requestApproval", "grantRoot": "/repo", "reason": "Change files"},  # names no change
    {"networkApprovalContext": {"host": "pypi.org", "protocol": "https"}},  # a yes grants a host, not only the command
    {"kind": "writeStdin"},  # input typed into a command that already runs
])
def test_a_codex_request_whose_card_cannot_show_what_a_yes_grants_is_never_held_with_no_call(h, monkeypatch, cx_fake,
                                                                                             asked):
    """Its TUI shows the diff or the grant; a card here could not. It stays there, and the screens say it waits."""
    fake = cx_fake()
    page(h)

    async def go():
        cx, s = await _codex(h, monkeypatch, fake)
        try:
            await fake.ask(**asked)
            assert await until(lambda: s.blocked_on == "permission prompt", 3)
            assert not s.permission_id and fake.replies == []
        finally:
            await _close_codex(h, cx, fake)

    asyncio.run(go())


# ---------- when the watcher runs ----------

def test_the_liveness_loop_starts_the_approvals_watcher(h, monkeypatch, cx_fake):
    fake = cx_fake()

    async def go():
        await fake.start()
        cx = Codex(Connection(fake.path))
        monkeypatch.setitem(h.harnesses._HARNESSES, "codex", cx)
        h.REGISTRY.add(Session(id=THREAD, name="harbor", cwd="/repo", pid=0, transcript=str(cx.mirror_path(THREAD)),
                               harness="codex"))
        try:
            await h._liveness_round()
            assert THREAD in h._APPROVAL_WATCH
        finally:
            await _close_codex(h, cx, fake)

    asyncio.run(go())


def test_the_approvals_watcher_runs_only_with_no_call_and_holding_on(h, monkeypatch, cx_fake):
    fake = cx_fake()
    terminal = []
    monkeypatch.setattr(h.vendors, "config", lambda: {"approvals": "terminal"} if terminal else {})

    async def go():
        cx, s = await _codex(h, monkeypatch, fake)
        try:
            assert THREAD in h._APPROVAL_WATCH
            for change, undo in ((lambda: h.PREFS.update({"approvals.hold": "call"}),  # the old behaviour: nothing follows it
                                  lambda: h.PREFS.update({"approvals.hold": "present"})),
                                 (lambda: terminal.append(1), terminal.clear),  # every prompt in its terminal
                                 (lambda: setattr(h.state, "conn", fake_conn()),  # a call's own workers follow it
                                  lambda: setattr(h.state, "conn", None)),
                                 (lambda: setattr(s, "machine", "devbox"),  # its node brings its requests
                                  lambda: setattr(s, "machine", None))):
                change()
                await h._approval_watchers()
                assert THREAD not in h._APPROVAL_WATCH
                undo()
                await h._approval_watchers()
                assert THREAD in h._APPROVAL_WATCH
        finally:
            await _close_codex(h, cx, fake)

    asyncio.run(go())


# ---------- a request from before a restart ----------

def test_opencodes_own_list_says_whether_a_request_from_before_the_restart_still_waits(h, monkeypatch, tmp_path, oc_fast):
    from pointe.sessions import ASKED_BEFORE

    fake = Service2()
    page(h)

    async def go():
        runner, oc, s = await _opencode(h, monkeypatch, fake, tmp_path)
        try:
            s.blocked_on, s.blocked_since = ASKED_BEFORE, 1.0
            assert await until(lambda: not s.blocked_on, 3), "nothing is listed: it was answered"
            s.blocked_on, s.blocked_since = ASKED_BEFORE, 1.0
            await fake.ask()
            assert await until(lambda: bool(s.permission_id)), "it still waits: put to the user again"
            assert s.blocked_on == ""
        finally:
            await _close(h, runner, oc)

    asyncio.run(go())


def test_a_resumed_codex_thread_sends_what_still_waits_so_nothing_is_left_to_check(h, monkeypatch, tmp_path):
    from pointe.sessions import ASKED_BEFORE

    codex = Codex()
    s = Session(id=THREAD, name="shop", cwd=str(tmp_path), harness="codex", blocked_on=ASKED_BEFORE, blocked_since=1.0)

    async def request(method, params):
        return {"thread": {"status": {"type": "idle"}}}

    monkeypatch.setattr(codex.link, "request", request)
    asyncio.run(codex._resume(s))
    assert s.blocked_on == "" and s.blocked_since is None
