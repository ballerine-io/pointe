"""What reaches the inbox when an agent rarely asks (docs/features/inbox.md, "When your agents rarely ask"; the tables
there and in docs/harnesses.md say what these tests show, the "no" rows too).

Claude Code in `auto` or `bypassPermissions`, Codex and OpenCode, each event in three states: no call and no screen open,
no call with the page open, and on a call. An event is only what the agent itself would do: its hook's POST, a line in
its record, an event on its service's stream. Nothing is handed to the daemon's feed: with no call its own housekeeping
(_liveness_round, every 5 seconds) has to find it, and what it found is read from GET /voice/inbox. Then the same with a
watch on the session ("tell me when billing is done"). No agent, vendor or model runs. What each agent does itself (that Claude Code runs its
PermissionRequest hook for a question in auto mode) is its documentation's word, not tested here.

Where the payloads come from:
- Claude Code's hook inputs: the examples in its hooks reference (code.claude.com/docs/en/hooks: PermissionRequest,
  AskUserQuestion, ExitPlanMode, PermissionDenied).
- Its record: tests/fixtures/follow/claude_code_turns.jsonl, with the version and permissionMode its user entries carry
  (tests/test_held_send.py). The refused call is that record's refused tool result with made-up words.
- `claude agents --json`: code.claude.com/docs/en/agent-view, `waitingFor`.
- Codex: the approval tests/test_hold_agents.py sends; ToolRequestUserInputParams and Turn in the app-server's
  schema at 0.160.0.
- OpenCode: tests/fixtures/follow/opencode_events.jsonl; `form.created` in opencode.ai/openapi.json.
"""

import asyncio
import json
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from aiohttp import web

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe import follow, handoffs, inbox  # noqa: E402
from pointe.harnesses import claude_code as cc_module  # noqa: E402
from pointe.harnesses.claude_code import ClaudeCode, mode_of, parse_roster, record_mode  # noqa: E402
from test_codex import THREAD, _turn  # noqa: E402
from test_hold_agents import _close, _close_codex, _codex, _opencode, cx_fake, h, oc_fast  # noqa: E402,F401  (fixtures)
from test_hold_agents import Service2  # noqa: E402
from test_hold_without_call import add, client, page, until  # noqa: E402
from test_opencode import _assistant  # noqa: E402
from test_orchestrator import d, fake_conn  # noqa: E402,F401  (d is a fixture)

ROOT = Path(__file__).resolve().parents[1]
MODES = ("auto", "bypassPermissions")
NO_SCREEN, SCREEN, CALL = STATES = ("no call, no screen", "no call, the page open", "on a call")
NEEDS_APPROVAL, AT_TERMINAL = inbox.COPY["needs_approval"], inbox.COPY["at_terminal"]
# The state a card shows, as the page picks it (ui_inbox.html): a held card's is one word, a reported one's by its kind.
STATE = {"permission": NEEDS_APPROVAL, "terminal": AT_TERMINAL, "question": inbox.COPY["asks"],
         "agent_reply": inbox.COPY["replied"]}

QUESTION = ("AskUserQuestion", {"questions": [{"question": "Which framework?", "header": "Framework", "options": [
    {"label": "React", "description": "Component library"}, {"label": "Vue", "description": "Progressive framework"}],
    "multiSelect": False}]})
PLAN = ("ExitPlanMode", {"plan": "## Refactor auth\n1. Extract the session store",
                         "planFilePath": "/Users/me/.claude/plans/refactor-auth.md"})
SUBAGENT = {"agent_id": "agent-1", "agent_type": "general-purpose"}
ASK_RULE = ("Bash", {"command": "rm -rf node_modules", "description": "Remove node_modules directory"})


# ---------- Claude Code: a session in one of the two modes ----------

def prompt(mode: str, text: str = "fix the checkout bug") -> dict:
    return {"type": "user", "uuid": f"u-{time.time_ns()}", "isSidechain": False, "version": "2.1.337", "entrypoint": "cli",
            "permissionMode": mode, "message": {"role": "user", "content": text}}


def says(text: str, stop: str = "end_turn", **more) -> dict:
    return {"type": "assistant", "uuid": f"a-{time.time_ns()}", "isSidechain": False, "version": "2.1.337", "message": {
        "id": f"msg_{time.time_ns()}", "role": "assistant", "content": [{"type": "text", "text": text}],
        "stop_reason": stop}, **more}


def calls(tool: str, tool_input: dict) -> dict:
    entry = says("", "tool_use")
    entry["message"]["content"] = [{"type": "tool_use", "id": "toolu_1", "name": tool, "input": tool_input}]
    return entry


def over() -> dict:
    return {"type": "system", "subtype": "turn_duration", "uuid": f"s-{time.time_ns()}", "isSidechain": False,
            "durationMs": 1200, "messageCount": 4, "isMeta": False}


FINISHED = (says("Fixed it."), over())
API_ERROR = (says("API Error: 529 overloaded", "stop_sequence", isApiErrorMessage=True, error="overloaded"), over())
REFUSED = (calls("Bash", {"command": "rm -rf /tmp/build", "description": "Clean build directory"}),
           {"type": "user", "uuid": "r-1", "isSidechain": False, "message": {"role": "user", "content": [
               {"type": "tool_result", "tool_use_id": "toolu_1", "is_error": True,
                "content": "Auto mode refused this action: [Irreversible Local Destruction]"}]}})


def write(s, *entries) -> None:
    with open(s.transcript, "a") as f:
        f.writelines(json.dumps(e) + "\n" for e in entries)


@pytest.fixture(params=MODES)
def billing(request, h, monkeypatch, tmp_path):  # noqa: F811
    """A Claude Code session in a terminal, in the middle of a turn, its record saying the mode."""
    monkeypatch.setitem(h.harnesses._HARNESSES, "claude-code", ClaudeCode())
    monkeypatch.setattr(cc_module, "ROSTER", True)
    for wait in ("ROSTER_SECS", "ROSTER_QUIET_SECS"):  # 15 s between reads, 5 s of a still record: not waited for here
        monkeypatch.setattr(cc_module, wait, 0.0)
    monkeypatch.setattr(cc_module, "_stat_of", lambda pid: "S")
    h.roster = []  # what `claude agents --json` answers

    async def roster(home):
        return parse_roster(json.dumps(h.roster))

    async def digest(session, text):  # the reading model's notes: none here
        return {}

    monkeypatch.setattr(cc_module, "_roster", roster)
    monkeypatch.setattr(h, "_digest_turn", digest)
    monkeypatch.setattr(h, "HANDOFFS", handoffs.Handoffs(tmp_path / "watches"))
    monkeypatch.setattr(h, "_TELL_FOLLOWED", set())
    record = tmp_path / "projects" / "-repo" / "cc-1.jsonl"
    record.parent.mkdir(parents=True)
    s = add(h, "cc-1", "billing", transcript=str(record), home=str(tmp_path))
    s.mode = request.param
    write(s, prompt(s.mode), says("Earlier."), over(), prompt(s.mode))
    assert record_mode(record) == s.mode and mode_of(s.mode) == "skips"
    return s


async def hook(c, s, tool: str, tool_input: dict, **who):
    """What bin/voice-permission-hook posts: the hook's input as Claude Code writes it."""
    mode = "plan" if tool == "ExitPlanMode" else s.mode  # a plan is shown on the way out of plan mode
    return await c.post("/voice/permission-hook", json={
        "session_id": s.id, "transcript_path": s.transcript, "cwd": s.cwd, "permission_mode": mode,
        "hook_event_name": "PermissionRequest", "tool_name": tool, "tool_input": tool_input, **who})


async def shown(d) -> dict:  # noqa: F811
    async with client(d, cli=True) as c:
        return (await c.get("/voice/inbox?since=0")).json()


@asynccontextmanager
async def state_of(d, s, state: str):  # noqa: F811
    """One of STATES, entered as the daemon enters it: its round has run, so whatever follows the session follows it."""
    worker = []
    if state == SCREEN:
        page(d)
    if state == CALL:
        d.state.conn = fake_conn()
    await d._liveness_round()
    if state == CALL:  # the call's own worker for this session (Worker.start)
        worker = [asyncio.create_task(c) for c in d.harnesses.of(s).watch(s, d.feed)]
    await asyncio.sleep(0.8)
    try:
        yield
    finally:
        for task in worker:
            task.cancel()
        await asyncio.gather(*worker, return_exceptions=True)
        d.state.conn = None


async def settled(d) -> dict:  # noqa: F811
    """The inbox after the daemon had two more rounds and time to read what happened."""
    await d._liveness_round()
    await asyncio.sleep(1.2)
    await d._liveness_round()
    return await shown(d)


async def watched(d, s, happen) -> dict:  # noqa: F811
    """`happen()` with a watch on the session and no call up; the inbox once it told something."""
    assert d.HANDOFFS.arm(handoffs.source_of(s), "page", follow.followable(s)).kind == "watching"
    try:
        await d._liveness_round()
        await asyncio.sleep(0.6)
        await happen()
        assert await until(lambda: bool(d.HANDOFFS.outcomes))
        return await shown(d)
    finally:
        await d.FOLLOW.drop(s.id)


def nothing(got: dict) -> bool:
    return got["needs_you"] == [] and got["done"] == []


# ---------- what it asks ----------

ASKS = pytest.mark.parametrize("asked,waiting_for", [(QUESTION, "input needed"), (PLAN, "permission prompt"),
                                                     (ASK_RULE, "permission prompt")],
                               ids=["a question", "a plan", "a permission"])


@pytest.mark.parametrize("state", [SCREEN, CALL])
@ASKS
def test_what_claude_code_still_asks_is_held_under_needs_you(h, billing, asked, waiting_for, state):  # noqa: F811
    """All three come through the permission hook, so all three say "Needs approval", a question too."""
    async def go():
        async with state_of(h, billing, state), client(h, cli=True) as c:
            write(billing, calls(*asked))
            waits = asyncio.create_task(hook(c, billing, *asked))
            assert await until(lambda: bool(billing.permission_id))
            [row] = (await shown(h))["needs_you"]
            assert (row["session"], row["trust"], STATE[row["kind"]]) == ("billing", "held", NEEDS_APPROVAL)
            assert next(v for v in ("Which framework?", "Refactor auth", "rm -rf node_modules")
                        if v in json.dumps(asked[1])) in row["request"]
            r = await c.post("/voice/approve", json={"session": "billing", "request_id": row["request_id"],
                                                     "decision": "allow", "action_digest": row["action_digest"]})
            assert r.status_code == 200
            # A whole answer to a permission. Not to a question or a plan: Claude Code's reference says those two need
            # `updatedInput` (the chosen answers) beside "allow", and Pointe sends none. They are answered in the terminal.
            assert (await waits).json()["hookSpecificOutput"]["decision"] == {"behavior": "allow"}

    asyncio.run(go())


@pytest.mark.parametrize("state,who", [(NO_SCREEN, {}), (NO_SCREEN, SUBAGENT), (SCREEN, SUBAGENT)],
                         ids=["no screen", "a subagent's, no screen", "a subagent's, the page open"])
@ASKS
def test_what_is_not_held_goes_back_at_once_and_is_listed_only_once_its_terminal_waits(h, billing, asked,  # noqa: F811
                                                                                       waiting_for, state, who):
    """Nothing is in the inbox until `claude agents` says the session waits (read once its record is still for 5 seconds,
    and every 15 seconds at most) and the wait is 15 seconds old (TERMINAL_NEWS_AFTER_SECS): all three are 0 here. Then
    it is a line to answer there, never one to approve."""
    async def go():
        async with state_of(h, billing, state), client(h, cli=True) as c:
            write(billing, calls(*asked))
            assert (await asyncio.wait_for(hook(c, billing, *asked, **who), 3)).json() == {}  # not held: at once
            assert nothing(await shown(h))
            h.roster = [{"pid": billing.pid, "cwd": billing.cwd, "kind": "interactive", "startedAt": 1, "sessionId": "cc-1",
                         "status": "waiting", "waitingFor": waiting_for}]
            got = await settled(h)
            [row] = got["needs_you"]
            assert (row["session"], row["trust"], STATE[row["kind"]]) == ("billing", "reported", AT_TERMINAL)
            assert row["can_approve"] is False and got["working"] == []

    asyncio.run(go())


def test_on_a_call_a_subagents_request_is_held(h, billing):  # noqa: F811
    async def go():
        async with state_of(h, billing, CALL), client(h, cli=True) as c:
            waits = asyncio.create_task(hook(c, billing, *ASK_RULE, **SUBAGENT))
            assert await until(lambda: bool(billing.permission_id))
            [row] = (await shown(h))["needs_you"]
            assert row["trust"] == "held"
            billing.permission_answer.set_result(None)
            await waits

    asyncio.run(go())


def test_the_hook_runs_for_every_tool_and_no_hook_reports_a_refusal_or_an_end():
    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
    assert all("matcher" not in entry for entry in hooks["PermissionRequest"])  # so a question and a plan reach it
    assert not {"PermissionDenied", "Stop", "StopFailure"} & set(hooks)


@pytest.mark.parametrize("state", [NO_SCREEN, SCREEN])
def test_a_session_idle_at_its_own_empty_prompt_is_not_listed(h, billing, state):  # noqa: F811
    async def go():
        async with state_of(h, billing, state):
            write(billing, *FINISHED)
            h.roster = [{"pid": billing.pid, "cwd": billing.cwd, "kind": "interactive", "startedAt": 1,
                         "sessionId": "cc-1", "status": "idle"}]
            got = await settled(h)
            assert nothing(got) and got["working"] == []

    asyncio.run(go())


# ---------- a turn that ended, well or on an error ----------

@pytest.mark.parametrize("state,done", [(NO_SCREEN, []), (SCREEN, []), (CALL, [("billing", 1)])])
def test_a_finished_turn_is_under_done_since_only_after_a_call(h, billing, state, done):  # noqa: F811
    """With no call nothing follows the record (follow.Follower has no reason to), so nobody hears the turn end."""
    async def go():
        async with state_of(h, billing, state):
            assert (await shown(h))["working"] == [{"session": "billing"}]
            write(billing, *FINISHED)
            got = await settled(h)
        assert [(g["session"], g["turns"]) for g in got["done"]] == done
        assert got["needs_you"] == [] and got["working"] == []

    asyncio.run(go())


@pytest.mark.parametrize("state", STATES)
def test_a_turn_that_ended_on_an_api_error_is_not_in_the_inbox(h, billing, state):  # noqa: F811
    """With no call the session is also still listed as Working (claude_code.turn_open knows only end_turn)."""
    async def go():
        async with state_of(h, billing, state):
            write(billing, *API_ERROR)
            got = await settled(h)
        assert nothing(got)
        if state != CALL:
            assert got["working"] == [{"session": "billing"}]

    asyncio.run(go())


@pytest.mark.parametrize("end,title", [(FINISHED, "finished"), (API_ERROR, "stopped with an error")],
                         ids=["finished", "API error"])
def test_a_watched_session_says_how_its_turn_ended_with_no_call(h, billing, end, title):  # noqa: F811
    """"Tell me when billing is done" (docs/features/handoffs.md): the one way either end reaches the inbox with no call."""
    async def happen():
        write(billing, *end)

    async def go():
        [row] = (await watched(h, billing, happen))["needs_you"]
        assert row["session"] == "billing" and row["trust"] == "reported" and row["title"].endswith(title)

    asyncio.run(go())


# ---------- a command auto mode refused ----------

@pytest.mark.parametrize("state", STATES)
def test_a_command_auto_mode_refused_is_not_in_the_inbox(h, billing, state):  # noqa: F811
    """The refusal is in the session's record and nothing reports it. (Claude Code asks again after repeated refusals:
    then it is a permission like any other, above.) `bypassPermissions` has no such check; its record reads the same."""
    async def go():
        async with state_of(h, billing, state):
            write(billing, *REFUSED)
            assert nothing(await settled(h))

    asyncio.run(go())


# ---------- Codex ----------

async def codex_asks(fake) -> None:
    await fake.push("item/tool/requestUserInput", {
        "threadId": THREAD, "turnId": "turn9", "itemId": "it2", "isBlocking": True, "autoResolutionMs": None,
        "questions": [{"id": "q1", "header": "Framework", "question": "Which framework?", "isOther": True,
                       "isSecret": False, "options": [{"label": "React", "description": "Component library"}]}]}, request_id=7)


def codex_ends(fake, status: str):
    async def happen():
        fake.turns.append(_turn("turn9", "run the tests", "Tests pass." if status == "completed" else "Running them.",
                                status=status))
        await fake.push("turn/started", {"threadId": THREAD, "turn": {"id": "turn9", "status": "inProgress"}})
        await fake.push("turn/completed", {"threadId": THREAD, "turn": {"id": "turn9", "status": status}})
    return happen


def with_codex(h, monkeypatch, fake, tmp_path, go) -> None:  # noqa: F811
    async def run():
        monkeypatch.setattr(h, "HANDOFFS", handoffs.Handoffs(tmp_path / "watches"))
        monkeypatch.setattr(h, "_TELL_FOLLOWED", set())

        async def digest(session, text):
            return {}

        monkeypatch.setattr(h, "_digest_turn", digest)
        cx, s = await _codex(h, monkeypatch, fake)
        try:
            await go(s)
        finally:
            await _close_codex(h, cx, fake)

    asyncio.run(run())


FILE_CHANGE = {"method": "item/fileChange/requestApproval", "command": None, "cwd": None, "grantRoot": "/repo"}


@pytest.mark.parametrize("state,asked,says_", [
    (NO_SCREEN, {}, AT_TERMINAL), (SCREEN, {}, NEEDS_APPROVAL), (CALL, {}, NEEDS_APPROVAL),
    (NO_SCREEN, FILE_CHANGE, AT_TERMINAL), (SCREEN, FILE_CHANGE, AT_TERMINAL), (CALL, FILE_CHANGE, NEEDS_APPROVAL)],
    ids=lambda v: v if isinstance(v, str) else "a file change" if v else "a command")
def test_what_codex_asks_is_under_needs_you(h, monkeypatch, tmp_path, cx_fake, state, asked, says_):  # noqa: F811
    fake = cx_fake()

    async def go(s):
        async with state_of(h, s, state):
            await fake.ask(**asked)
            assert await until(lambda: bool(s.permission_id or s.blocked_on))
            [row] = (await shown(h))["needs_you"]
            assert row["session"] == s.name and STATE[row["kind"]] == says_

    with_codex(h, monkeypatch, fake, tmp_path, go)


@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("happens", ["a question", "completed", "failed"])
def test_of_a_codex_question_and_turn_end_only_a_completed_turn_on_a_call_is_in_the_inbox(  # noqa: F811
        h, monkeypatch, tmp_path, cx_fake, happens, state):  # noqa: F811
    fake = cx_fake()

    async def go(s):
        async with state_of(h, s, state):
            assert fake.clients, "nobody listens: a test that expects nothing would prove nothing"
            await (codex_asks(fake) if happens == "a question" else codex_ends(fake, happens)())
            got = await settled(h)
        assert got["needs_you"] == []
        assert [g["session"] for g in got["done"]] == ([s.name] if (state, happens) == (CALL, "completed") else [])

    with_codex(h, monkeypatch, fake, tmp_path, go)


@pytest.mark.parametrize("status,title", [("completed", "finished"), ("failed", "stopped with an error")])
def test_a_watched_codex_session_says_how_its_turn_ended(h, monkeypatch, tmp_path, cx_fake, status, title):  # noqa: F811
    fake = cx_fake()

    async def go(s):
        [row] = (await watched(h, s, codex_ends(fake, status)))["needs_you"]
        assert row["session"] == s.name and row["title"].endswith(title)

    with_codex(h, monkeypatch, fake, tmp_path, go)


# ---------- OpenCode ----------

class Everyone:
    """An event stream every client gets whole, as OpenCode's service sends it: the approvals watcher and a call's or a
    watch's each have their own connection."""

    def __init__(self):
        self.clients, self.written = [], []

    async def put(self, event: dict) -> None:
        assert self.clients, "nobody listens: a test that expects nothing would prove nothing"
        for client_ in self.clients:
            client_.put_nowait(event)


class Service3(Service2):
    """Service2 whose events reach every client, with no background work left, so a turn that succeeded is done."""

    def __init__(self):
        super().__init__()
        self.events = Everyone()

    def app(self):
        async def jobs(request):
            return web.json_response({"data": []})

        app = super().app()
        app.router.add_get("/api/experimental/job", jobs)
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


async def opencode_asks(fake) -> None:
    await fake.events.put({"id": "evt_q", "created": 1, "type": "form.created", "data": {"form": {
        "id": "frm_1", "sessionID": "ses_live", "title": "Framework", "fields": [{
            "key": "q1", "type": "string", "title": "Which framework?", "custom": True,
            "options": [{"value": "react", "label": "React"}]}]}}})


def opencode_ends(fake, outcome: str):
    async def happen():
        text, finish = ("Tests pass.", "stop") if outcome == "succeeded" else ("Running them.", "error")
        fake.messages += [{"id": "msg_3", "type": "user", "text": "run the tests", "time": {"created": 3}},
                          _assistant("msg_4", text, finish, created=4)]
        error = {"error": {"type": "provider.overloaded", "message": "Overloaded", "status": 529}} if outcome == "failed" else {}
        for kind, data in (("started", {}), (outcome, error)):
            await fake.events.put({"id": f"evt_{kind}", "created": 1, "type": f"session.execution.{kind}",
                                   "data": {"sessionID": "ses_live", **data}})
    return happen


def with_opencode(h, monkeypatch, fake, tmp_path, go) -> None:  # noqa: F811
    async def run():
        monkeypatch.setattr(h, "HANDOFFS", handoffs.Handoffs(tmp_path / "watches"))
        monkeypatch.setattr(h, "_TELL_FOLLOWED", set())

        async def digest(session, text):
            return {}

        monkeypatch.setattr(h, "_digest_turn", digest)
        runner, oc, s = await _opencode(h, monkeypatch, fake, tmp_path)
        try:
            await go(s)
        finally:
            await _close(h, runner, oc)

    asyncio.run(run())


EDIT = {"action": "edit", "resources": ["src/app.py"]}


@pytest.mark.parametrize("state,asked,says_", [
    (NO_SCREEN, {}, AT_TERMINAL), (SCREEN, {}, NEEDS_APPROVAL), (CALL, {}, NEEDS_APPROVAL),
    (NO_SCREEN, EDIT, AT_TERMINAL), (SCREEN, EDIT, AT_TERMINAL), (CALL, EDIT, NEEDS_APPROVAL)],
    ids=lambda v: v if isinstance(v, str) else "an edit" if v else "a read")
def test_what_opencode_asks_is_under_needs_you(h, monkeypatch, tmp_path, oc_fast, state, asked, says_):  # noqa: F811
    fake = Service3()

    async def go(s):
        async with state_of(h, s, state):
            await fake.ask(**asked)
            assert await until(lambda: bool(s.permission_id or s.blocked_on))
            [row] = (await shown(h))["needs_you"]
            assert row["session"] == s.name and STATE[row["kind"]] == says_

    with_opencode(h, monkeypatch, fake, tmp_path, go)


@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("happens", ["a question", "succeeded", "failed"])
def test_of_an_opencode_question_and_turn_end_only_a_turn_that_succeeded_on_a_call_is_in_the_inbox(  # noqa: F811
        h, monkeypatch, tmp_path, oc_fast, happens, state):  # noqa: F811
    fake = Service3()

    async def go(s):
        async with state_of(h, s, state):
            await (opencode_asks(fake) if happens == "a question" else opencode_ends(fake, happens)())
            got = await settled(h)
        assert fake.events.written, "the daemon's watcher was sent it"
        assert got["needs_you"] == []
        assert [g["session"] for g in got["done"]] == ([s.name] if (state, happens) == (CALL, "succeeded") else [])

    with_opencode(h, monkeypatch, fake, tmp_path, go)


@pytest.mark.parametrize("outcome,title", [("succeeded", "finished"), ("failed", "stopped with an error")])
def test_a_watched_opencode_session_says_how_its_turn_ended(h, monkeypatch, tmp_path, oc_fast, outcome,  # noqa: F811
                                                            title):
    fake = Service3()

    async def go(s):
        [row] = (await watched(h, s, opencode_ends(fake, outcome)))["needs_you"]
        assert row["session"] == s.name and row["title"].endswith(title)

    with_opencode(h, monkeypatch, fake, tmp_path, go)
