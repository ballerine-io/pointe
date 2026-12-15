"""Hold without a call (L2, narrow form; docs/features/inbox.md): the screens' heartbeat, the rule in
`_held_for_screens`, the hold and its hand-back with no call, the answer from the command line, and that
`approvals.hold` = "call" and a call itself behave exactly as before."""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import httpx
import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe import attention  # noqa: E402
from pointe import guards  # noqa: E402
from pointe import presence  # noqa: E402
from pointe import skew  # noqa: E402
from pointe.sessions import Session  # noqa: E402
from test_orchestrator import add as _add, d, fake_conn  # noqa: E402,F401  (d is a fixture)


def add(d, *a, entrypoint: str | None = "cli", **k) -> Session:
    """A session as a Claude Code in a terminal joins it: its entrypoint, from CLAUDE_CODE_ENTRYPOINT, is `cli`."""
    s = _add(d, *a, **k)
    if entrypoint:
        s.harness_data["entrypoint"] = entrypoint
    return s


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def h(d, monkeypatch):
    """The daemon with no screen reported yet, on a clock the test moves."""
    clock = Clock()
    monkeypatch.setattr(d, "PRESENCE", presence.Presence(clock))
    d.PRESENCE.test_clock = clock
    return d


LINE = '{"type": "assistant", "version": "2.1.337"}\n'  # each line Claude Code writes names its version


def page(d, on: bool = True, client: str = "") -> None:
    d.PRESENCE.report("page", on, client)


def client(d, cli: bool = False) -> httpx.AsyncClient:
    """The page (its cookie), or `pointe approve` (the token and voice-ask's client name). The cookie rides along with
    the token: the listener's guard keeps the token of whichever test imported the daemon first in this process."""
    headers = {"Authorization": f"Bearer {d.TOKEN}", "X-Pointe-Client": f"cli/{d.VERSION} api={skew.API}"} if cli else {}
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=d.app), base_url="http://127.0.0.1:7860",
                             cookies={"pointe_local": d.PAGE_KEY}, headers=headers)


async def until(condition, timeout: float = 5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        await asyncio.sleep(0.02)
    return False


# ---------- presence ----------

def test_a_screen_is_live_for_30_seconds_after_it_reports():
    clock = Clock()
    seen = presence.Presence(clock)
    assert seen.live() == []
    seen.report("page", True)
    assert seen.live() == ["page"]
    clock.now += presence.LIVE_SECS
    assert seen.live() == ["page"]
    clock.now += 0.5
    assert seen.live() == []


def test_foreground_false_ends_that_screen_at_once_and_only_that_one():
    seen = presence.Presence(Clock())
    seen.report("phone", True, "a")
    seen.report("page", True, "tab1")
    seen.report("page", True, "tab2")
    seen.report("phone", False, "a")  # the phone went to the background
    seen.report("page", False, "tab1")  # one tab closed
    assert seen.live() == ["page"]


def test_only_the_three_surfaces_report_and_the_clients_are_capped():
    clock = Clock()
    seen = presence.Presence(clock)
    with pytest.raises(ValueError):
        seen.report("watch", True)
    for n in range(presence.MAX_CLIENTS + 10):
        clock.now += 0.01
        seen.report("page", True, f"tab{n}")
    assert len(seen._seen) == presence.MAX_CLIENTS
    seen.report("mac", True, "x" * 500)
    assert ("mac", "x" * presence.MAX_ID) in seen._seen


@pytest.mark.parametrize("setting,live,phone,held", [
    ("present", ["page"], False, True),
    ("present", [], False, False),  # nobody looks: its own prompt, as before
    ("present", [], True, True),  # hold for my phone
    ("call", ["page"], True, False),  # 0.12's behaviour: only a call holds
])
def test_the_rule(setting, live, phone, held):
    assert presence.holds(True, setting, live, phone) is held
    assert presence.holds(False, setting, live, phone) is False  # an agent whose own prompt was not checked: never


@pytest.mark.parametrize("harness,data,held", [
    ("claude-code", {"entrypoint": "cli"}, True),
    ("claude-code", {"entrypoint": "claude-vscode"}, False),  # an IDE: not checked
    ("claude-code", {}, False),  # a kind nobody told us
    ("hermes", {}, False),  # an agent framework: never held for screens
    ("openclaw", {}, False),
])
def test_which_agents_can_be_held(harness, data, held):
    """Codex and OpenCode by their version: tests/test_hold_agents.py."""
    from pointe import harnesses

    s = Session(id="x", name="x", cwd="/tmp", pid=0, transcript="", harness=harness, harness_data=dict(data))
    assert harnesses.of(s).held_without_call(s) is held


# ---------- the route, the status and the settings ----------

def test_a_screen_reports_itself_and_the_status_says_which_are_live(h):
    async def go():
        async with client(h) as c:
            r = await c.post("/voice/presence", json={"surface": "page", "foreground": True, "id": "tab"})
            assert r.status_code == 200 and r.json() == {"live": ["page"], "hold": "present", "hold_for_phone": False}
            for bad in ({"surface": "watch", "foreground": True}, {"surface": "page"}, {"surface": "page", "foreground": 1},
                        {"surface": "page", "foreground": True, "id": 5}, ["page"]):
                assert (await c.post("/voice/presence", json=bad)).status_code == 400
            status = (await c.get("/voice/status")).json()
            assert status["presence"] == {"live": ["page"], "hold": "present", "hold_for_phone": False}

    asyncio.run(go())


def test_the_phone_app_may_report_itself_with_its_key():
    assert guards.phone_path("/voice/presence")


def test_the_two_settings_take_only_their_values(h):
    assert h.PREFS.get("approvals.hold") == "present" and h.PREFS.get("approvals.hold_for_phone") is False
    h.PREFS.update({"approvals.hold": "call", "approvals.hold_for_phone": True})
    with pytest.raises(ValueError):
        h.PREFS.update({"approvals.hold": "always"})


# ---------- who holds a request ----------

def test_with_no_call_a_live_screen_holds_and_nothing_else_changes(h, monkeypatch):
    s = add(h, "s1", "billing")
    assert h.state.conn is None and h._nobody_hears(s) is True  # no screen: its terminal, as before
    page(h)
    assert h._nobody_hears(s) is False
    h.PREFS.update({"approvals.hold": "call"})
    assert h._nobody_hears(s) is True  # call: exactly 0.12
    h.PREFS.update({"approvals.hold": "present"})
    h.PRESENCE.test_clock.now += presence.LIVE_SECS + 1
    assert h._nobody_hears(s) is True
    h.PREFS.update({"approvals.hold_for_phone": True})
    assert h._nobody_hears(s) is False
    monkeypatch.setattr(h.vendors, "config", lambda: {"approvals": "terminal"})
    assert h._nobody_hears(s) is True  # the user approves in terminals: never held


def test_a_session_on_another_machine_or_of_another_agent_is_never_held_for_screens(h):
    page(h)
    remote = add(h, "r1", "shop devbox", machine="devbox")
    hermes = add(h, "a1", "assistant", harness="hermes")
    assert h._nobody_hears(remote) is True and h._nobody_hears(hermes) is True


def test_during_a_call_nothing_changes_whatever_the_setting_or_the_screens(h):
    s = add(h, "s1", "billing")
    h.state.conn = fake_conn()
    for setting in ("present", "call"):
        h.PREFS.update({"approvals.hold": setting})
        for live in (True, False):
            page(h, live)
            assert h._nobody_hears(s) is False and h._held_only_for_screens(s) is False


def test_with_no_screen_the_hook_leaves_the_prompt_to_the_terminal_at_once(h):
    add(h, "cc-1", "billing")

    async def go():
        async with client(h, cli=True) as c:
            t = time.monotonic()
            r = await c.post("/voice/permission-hook", json={"session_id": "cc-1", "tool_name": "Bash",
                                                             "tool_input": {"command": "rm -rf build"}, "cwd": "/tmp"})
            return r.json(), time.monotonic() - t

    got, took = asyncio.run(go())
    assert got == {} and took < 1.0


# ---------- the hold, end to end in the daemon ----------

async def _held(h, s, command="rm -rf build", gone=None):
    task = asyncio.create_task(h._harness_permission(s, "Bash", {"command": command}, gone))
    assert await until(lambda: bool(s.permission_id))
    return task


def _item(h, s, request_id):
    return h.ATTENTION.find(attention.permission_key(s.id, request_id))


def test_a_held_request_shows_everywhere_and_pointe_approve_answers_it(h):
    s = add(h, "s1", "billing")
    page(h)

    async def go():
        task = await _held(h, s)
        rid = s.permission_id
        async with client(h) as page_client, client(h, cli=True) as cli:
            status = (await page_client.get("/voice/status")).json()
            entry = next(a for a in status["attention"] if a["kind"] == "permission")
            assert entry["trust"] == "held" and next(x for x in status["sessions"] if x["name"] == "billing")["waiting"]
            inbox = (await cli.get("/voice/inbox")).json()
            [row] = inbox["needs_you"]
            assert row["n"] == 1 and row["trust"] == "held" and row["can_approve"] and "rm -rf build" in row["request"]
            assert row["action_digest"] == entry["action_digest"] == _item(h, s, rid).action_digest
            r = await cli.post("/voice/approve", json={"session": "billing", "request_id": rid, "decision": "allow",
                                                       "action_digest": row["action_digest"]})
            assert r.status_code == 200
            assert await task == "allow"
            item = _item(h, s, rid)
            assert item.state == "answered" and item.answer.via == "cli" and item.answer.principal == "owner"
            assert not (await page_client.get("/voice/inbox")).json()["needs_you"]
            assert not any(a["kind"] == "permission" for a in (await page_client.get("/voice/status")).json()["attention"])

    asyncio.run(go())


def test_an_answer_naming_another_action_is_refused_and_nothing_is_delivered(h):
    s = add(h, "s1", "billing")
    page(h)

    async def go():
        task = await _held(h, s)
        async with client(h, cli=True) as cli:
            r = await cli.post("/voice/approve", json={"session": "billing", "request_id": s.permission_id,
                                                       "decision": "allow", "action_digest": "0" * 64})
            assert r.status_code == 409
        assert not task.done()
        task.cancel()

    asyncio.run(go())


def test_an_answer_at_its_own_prompt_clears_the_request_everywhere(h):
    s = add(h, "s1", "billing")
    page(h)
    answered_there = []

    async def gone():
        return bool(answered_there)

    async def go():
        task = await _held(h, s, gone=gone)
        rid = s.permission_id
        answered_there.append(True)  # the user answered in the agent's own prompt
        assert await asyncio.wait_for(task, 3) is None
        async with client(h) as c:
            assert not (await c.get("/voice/inbox")).json()["needs_you"]
            status = (await c.get("/voice/status")).json()
        assert not any(a["kind"] == "permission" for a in status["attention"])
        assert _item(h, s, rid).state == "handed_back"

    asyncio.run(go())


def test_once_held_it_is_kept_when_the_screens_go_and_can_still_be_answered(h):
    """No live screen decides only at the start. A held request keeps its deadline when the screens go (a reload, an
    app switch, a screen reader moving away): its dialog is drawn all along, and handing it back only takes Pointe away."""
    s = add(h, "s1", "billing")
    page(h)

    async def go():
        task = await _held(h, s)
        rid = s.permission_id
        h.PRESENCE.test_clock.now += presence.LIVE_SECS + 1
        assert h.PRESENCE.live() == []
        await asyncio.sleep(2.2)
        assert not task.done() and s.permission_id == rid
        async with client(h, cli=True) as cli:
            r = await cli.post("/voice/approve", json={"session": "billing", "request_id": rid, "decision": "allow",
                                                       "action_digest": _item(h, s, rid).action_digest})
            assert r.status_code == 200
        assert await task == "allow"

    asyncio.run(go())


def test_hold_for_my_phone_keeps_it_with_no_screen_until_answered(h):
    s = add(h, "s1", "billing")
    h.PREFS.update({"approvals.hold_for_phone": True})

    async def go():
        task = await _held(h, s)
        await asyncio.sleep(1.2)
        assert not task.done()
        assert await h._apply_answer(s, s.permission_id, "deny", "tapped", via="phone")
        assert await task == "deny"

    asyncio.run(go())


def test_the_call_ending_keeps_what_a_live_screen_can_answer_and_call_hands_it_back(h):
    s = add(h, "s1", "billing")

    async def go(setting):
        h.PREFS.update({"approvals.hold": setting})
        page(h)
        s.permission_answer = asyncio.get_running_loop().create_future()
        h._hand_prompts_back()
        return s.permission_answer.done()

    assert asyncio.run(go("present")) is False
    assert asyncio.run(go("call")) is True


# ---------- the inbox's words ----------

def test_a_reported_item_never_offers_an_answer_and_working_and_done_are_grouped(h):
    s = add(h, "s1", "billing")
    t = add(h, "s2", "docs")
    entries = [{"id": "question:docs:1", "kind": "question", "session": "docs", "title": "docs needs you",
                "body": "Which branch?", "text": "Which branch?", "at": 1.0, "item": "abc", "trust": "reported",
                "action_digest": "d" * 64}]
    got = h.inbox.needs(entries, [s, t], working=lambda x: x is s, online=lambda x: True, asked_first=lambda x: None)
    [row] = got["needs_you"]
    assert row["trust"] == "reported" and row["can_approve"] is False and row["can_deny"] is False
    assert row["words"] == "Which branch?" and "request" not in row
    assert got["working"] == [{"session": "billing"}]


def test_a_cut_short_request_can_be_denied_here_but_not_approved(h):
    s = add(h, "s1", "billing")
    page(h)

    async def go():
        task = await _held(h, s)
        s.permission_truncated = True
        async with client(h, cli=True) as cli:
            [row] = (await cli.get("/voice/inbox")).json()["needs_you"]
            assert row["can_deny"] and not row["can_approve"] and "Cut short" in row["why"]
        task.cancel()

    asyncio.run(go())


# ---------- OpenCode and Codex of a version not known to hold: their prompts stay theirs, a live screen or not ----------

def test_opencode_with_no_call_keeps_its_own_prompt_even_with_a_screen_live(h, tmp_path, monkeypatch):
    """An OpenCode whose service names no version (this fake): when a follower brings its request with no call (a
    night shift's watcher left running), Pointe still leaves it to OpenCode's own prompt. Held ones:
    tests/test_hold_agents.py."""
    from test_opencode import FakeOpenCode, _serve

    monkeypatch.setattr(h.harnesses.HOST, "state_dir", tmp_path)
    monkeypatch.setattr("pointe.harnesses.opencode.RESYNC_SECS", 0.2)
    fake = FakeOpenCode()
    s = Session(id="ses_live", name="shop", cwd=str(tmp_path), pid=0, transcript=str(tmp_path / "oc.jsonl"),
                harness="opencode")
    h.REGISTRY.add(s)
    page(h)
    h.PREFS.update({"approvals.hold_for_phone": True})

    async def go():
        runner, oc = await _serve(fake)
        task = asyncio.create_task(oc.watch(s, lambda *a: asyncio.sleep(0))[0])
        try:
            await asyncio.sleep(0.4)
            request = {"id": "per_1", "sessionID": "ses_live", "action": "read", "resources": ["/etc/hosts"]}
            fake.permissions.append(request)  # pending at OpenCode's prompt, so the poll sees it too
            await fake.events.put({"type": "permission.asked", "data": request})
            await asyncio.sleep(1.0)
            assert not s.permission_id
            async with client(h, cli=True) as cli:
                assert not (await cli.get("/voice/inbox")).json()["needs_you"]
        finally:
            task.cancel()
            await oc.service.close()
            await runner.cleanup()

    asyncio.run(go())
    assert fake.replies == []  # nothing answered for the user: OpenCode's own prompt has it


def test_codex_with_no_call_keeps_its_own_prompt_even_with_a_screen_live(h, tmp_path, monkeypatch):
    """A Codex daemon whose version is unknown (this fake): the same, its TUI keeps it."""
    import tempfile

    from pointe.harnesses.codex import Codex, Connection
    from test_codex import THREAD, FakeCodex

    monkeypatch.setattr(h.harnesses.HOST, "state_dir", tmp_path)
    fake = FakeCodex(Path(tempfile.mkdtemp(prefix="cx", dir="/tmp")) / "s.sock")
    s = Session(id=THREAD, name="harbor", cwd="/repo", pid=0, transcript=str(tmp_path / "cx.jsonl"), harness="codex")
    h.REGISTRY.add(s)
    page(h)
    h.PREFS.update({"approvals.hold_for_phone": True})

    async def go():
        await fake.start()
        cx = Codex(Connection(fake.path))
        task = asyncio.create_task(cx.watch(s, lambda *a: asyncio.sleep(0))[0])
        try:
            await asyncio.sleep(0.4)
            await fake.push("item/commandExecution/requestApproval", {
                "threadId": THREAD, "command": "rm -rf build", "availableDecisions": ["accept", "cancel"]}, request_id=3)
            await asyncio.sleep(1.0)
            assert not s.permission_id
            async with client(h, cli=True) as cli:
                assert not (await cli.get("/voice/inbox")).json()["needs_you"]
        finally:
            task.cancel()
            await cx.link.close()
            await fake.stop()

    asyncio.run(go())
    assert fake.replies == []  # the TUI answers it


# ---------- Claude Code: an answer in its own dialog does not end the hook; its transcript moving does ----------

def test_claude_codes_hook_held_with_no_call_is_handed_back_once_its_transcript_moves(h, tmp_path):
    transcript = tmp_path / "cc.jsonl"
    transcript.write_text(LINE)
    s = add(h, "cc-1", "billing", transcript=str(transcript))
    page(h)

    async def go():
        async with client(h, cli=True) as c:
            hook = asyncio.create_task(c.post("/voice/permission-hook", json={
                "session_id": "cc-1", "tool_name": "Bash", "tool_input": {"command": "touch a.txt"}, "cwd": "/tmp"}))
            assert await until(lambda: bool(s.permission_id))
            rid = s.permission_id
            await asyncio.sleep(1.2)
            assert not hook.done()  # the transcript is still: it waits
            with transcript.open("a") as f:
                f.write('{"type": "user", "message": {"content": [{"type": "tool_result"}]}}\n')  # answered in its dialog
            t = time.monotonic()
            assert (await asyncio.wait_for(hook, 3)).json() == {}
            assert time.monotonic() - t < 2.0
            assert not (await c.get("/voice/inbox")).json()["needs_you"]
            assert _item(h, s, rid).state == "handed_back"

    asyncio.run(go())


def test_on_a_call_an_answer_in_its_own_dialog_ends_the_hold_too(h, tmp_path):
    """The user answered Claude Code's dialog in the terminal while on a call: Pointe let go at once, as with no call,
    instead of holding a request nobody can answer any more until its deadline (and asking about it meanwhile)."""
    transcript = tmp_path / "cc.jsonl"
    transcript.write_text(LINE)
    s = add(h, "cc-1", "billing", transcript=str(transcript))
    h.state.conn = fake_conn()

    async def go():
        async with client(h, cli=True) as c:
            hook = _hook(c)
            assert await until(lambda: bool(s.permission_id))
            rid = s.permission_id
            await asyncio.sleep(1.2)
            assert not hook.done()  # on the call, the voice asks; the transcript is still
            with transcript.open("a") as f:
                f.write('{"type": "user", "message": {"content": [{"type": "tool_result"}]}}\n')  # answered in its dialog
            assert (await asyncio.wait_for(hook, 3)).json() == {}
            assert s.permission_id is None  # nothing left for "yes" to approve, nothing on the card
            assert not [a for a in (await c.get("/voice/status")).json()["attention"] if a["kind"] == "permission"]
            assert _item(h, s, rid).state == "handed_back"

    asyncio.run(go())


def test_the_transcript_signal_needs_a_transcript(tmp_path):
    async def disconnected():
        return False

    assert asyncio.run(presence.answered_at_its_prompt(None, disconnected, lambda: True)()) is False


def test_an_entry_the_store_could_not_open_is_not_listed(h):
    entries = [{"id": "question:docs:1", "kind": "question", "session": "docs", "title": "docs needs you", "at": 1.0}]
    got = h.inbox.needs(entries, [], working=lambda x: False, online=lambda x: True, asked_first=lambda x: None)
    assert got["needs_you"] == []  # nothing an answer could name



# ---------- review fixes: the file the hook names, subagents, who else is offered it, the answer that came first ----------

def _hook(c, sid="cc-1", **extra):
    return asyncio.create_task(c.post("/voice/permission-hook", json={
        "session_id": sid, "tool_name": "Bash", "tool_input": {"command": "touch a.txt"}, "cwd": "/tmp", **extra}))


def test_a_session_moved_to_a_new_file_is_watched_in_the_file_the_hook_names(h, tmp_path):
    """After /clear or /resume with no call, session.transcript still names the old file: the hook's own
    transcript_path is the one its dialog's answer is written to."""
    old, new = tmp_path / "old.jsonl", tmp_path / "new.jsonl"
    old.write_text(LINE)
    new.write_text(LINE)
    s = add(h, "cc-1", "billing", transcript=str(old))
    page(h)

    async def go():
        async with client(h, cli=True) as c:
            hook = _hook(c, transcript_path=str(new))
            assert await until(lambda: bool(s.permission_id))
            rid = s.permission_id
            await asyncio.sleep(1.2)
            with old.open("a") as f:
                f.write("the old file moves: nothing to do with this request\n")
            await asyncio.sleep(1.2)
            assert not hook.done()
            with new.open("a") as f:
                f.write('{"type": "user"}\n')  # answered in its dialog
            assert (await asyncio.wait_for(hook, 3)).json() == {}
            await c.get("/voice/status")  # each status read syncs the store
            assert _item(h, s, rid).state == "handed_back"

    asyncio.run(go())


def test_with_no_path_in_the_hook_the_file_the_session_writes_now_is_watched(h, tmp_path, monkeypatch):
    old, new = tmp_path / "old.jsonl", tmp_path / "new.jsonl"
    old.write_text(LINE)
    new.write_text(LINE)
    s = add(h, "cc-1", "billing", transcript=str(old))
    monkeypatch.setattr(h, "current_transcript", lambda session: str(new) if session is s else session.transcript)
    page(h)

    async def go():
        async with client(h, cli=True) as c:
            hook = _hook(c)
            assert await until(lambda: bool(s.permission_id))
            await asyncio.sleep(1.2)
            with new.open("a") as f:
                f.write("z\n")
            assert (await asyncio.wait_for(hook, 3)).json() == {}

    asyncio.run(go())


def test_a_subagents_request_with_no_call_stays_with_its_terminal(h, tmp_path):
    """A Task subagent runs in the background: its dialog is not drawn in the main view (checked 2026-12-06), so with
    no call its request is never held for the screens, as in 0.12. Its hook names it with `agent_id`."""
    main = tmp_path / "main.jsonl"
    main.write_text(LINE)
    s = add(h, "cc-1", "billing", transcript=str(main))
    page(h)

    async def go():
        async with client(h, cli=True) as c:
            t = time.monotonic()
            hook = _hook(c, transcript_path=str(main), agent_id="a1", agent_type="general-purpose")
            try:
                r = await asyncio.wait_for(asyncio.shield(hook), 2)
            except asyncio.TimeoutError:
                s.permission_answer.set_result(None)  # it was held: let the hook end, and fail below
                r = await hook
            return r.json(), time.monotonic() - t

    got, took = asyncio.run(go())
    assert got == {} and took < 1.0 and not s.permission_id


def test_a_subagents_request_is_held_as_before_on_a_call(h, tmp_path):
    main = tmp_path / "main.jsonl"
    main.write_text(LINE)
    s = add(h, "cc-1", "billing", transcript=str(main))
    h.state.conn = fake_conn()

    async def go():
        async with client(h, cli=True) as c:
            hook = _hook(c, transcript_path=str(main), agent_id="a1", agent_type="general-purpose")
            assert await until(lambda: bool(s.permission_id))
            s.permission_answer.set_result(None)
            await asyncio.wait_for(hook, 3)

    asyncio.run(go())


@pytest.mark.parametrize("setting", ["present", "call"])
@pytest.mark.parametrize("why", ["night shift", "a person"])
def test_a_night_shift_or_person_hold_never_watches_the_transcript(h, tmp_path, monkeypatch, setting, why):
    """0.12: a night shift's request is never handed back, and a request a person on this machine can answer ends only
    when answered or when its hook drops, whatever the screens and the setting. A person hold that loses its person
    goes to its terminal through the people's own path (guests.py), as in 0.12, even with a screen live: it is not
    turned into a screens hold (not literally the same code path, the same outcome)."""
    transcript = tmp_path / "cc.jsonl"
    transcript.write_text(LINE)
    s = add(h, "cc-1", "billing", transcript=str(transcript))
    h.PREFS.update({"approvals.hold": setting})
    page(h)
    if why == "night shift":
        monkeypatch.setattr(h, "_night_parks", lambda session: session is s)
    else:
        monkeypatch.setattr(h.PEOPLE, "can_hold", lambda session: session is s)

    async def go():
        async with client(h, cli=True) as c:
            hook = _hook(c, transcript_path=str(transcript))
            assert await until(lambda: bool(s.permission_id))
            assert not h._held_only_for_screens(s)
            with transcript.open("a") as f:
                f.write("moved\n")
            await asyncio.sleep(2.2)
            assert not hook.done()
            s.permission_answer.set_result(None)
            await asyncio.wait_for(hook, 3)

    asyncio.run(go())


def test_people_are_not_offered_a_request_held_only_for_the_owners_screens(h, monkeypatch):
    s = add(h, "s1", "billing")
    offered = []

    async def offer(session, request_id, *a, **k):
        offered.append(request_id)
        return False

    monkeypatch.setattr(h.PEOPLE, "offer", offer)
    page(h)

    async def go(person):
        monkeypatch.setattr(h.PEOPLE, "can_hold", lambda session: person)
        task = await _held(h, s)
        rid = s.permission_id
        s.permission_answer.set_result(None)
        await task
        return rid

    only_screens = asyncio.run(go(False))
    with_a_person = asyncio.run(go(True))
    assert offered == [with_a_person] and only_screens not in offered


def test_the_call_ending_hands_back_what_people_were_offered_even_with_a_screen_live(h, monkeypatch):
    """A request offered to people during the call ends as it did in 0.12 when none of them can answer any more; a
    screen being live does not keep it for them."""
    from types import SimpleNamespace

    s = add(h, "s1", "billing")
    page(h)

    async def go(offer):
        monkeypatch.setattr(h.PEOPLE, "offers", {s.id: offer} if offer else {})
        s.permission_answer = asyncio.get_running_loop().create_future()
        h._hand_prompts_back()
        return s.permission_answer.done()

    assert asyncio.run(go(SimpleNamespace(done=False))) is True
    assert asyncio.run(go(SimpleNamespace(done=True))) is False
    assert asyncio.run(go(None)) is False


def test_a_tap_after_an_answer_at_its_own_prompt_is_refused_before_the_hold_looks_again(h):
    """The hold looks once a second; a tap in that second must not deliver a second answer."""
    s = add(h, "s1", "billing")
    page(h)
    answered_there = []

    async def gone():
        return bool(answered_there)

    async def go():
        task = await _held(h, s, gone=gone)
        rid = s.permission_id
        await asyncio.sleep(1.1)  # the hold has just looked
        answered_there.append(True)  # "No" in its dialog
        async with client(h, cli=True) as cli:
            r = await cli.post("/voice/approve", json={"session": "billing", "request_id": rid, "decision": "allow",
                                                       "action_digest": _item(h, s, rid).action_digest})
        assert r.status_code == 409 and "answered in its terminal" in r.json()["detail"]
        assert await asyncio.wait_for(task, 3) is None
        async with client(h) as c:
            await c.get("/voice/status")  # each status read syncs the store
        assert _item(h, s, rid).state == "handed_back"

    asyncio.run(go())


def test_the_owner_at_this_machine_may_answer_from_the_command_line_while_a_person_is_asked_first(h):
    """The tap's rule: at its own machine the owner's answer always counts; on another machine whoever is asked first
    goes first."""
    s = add(h, "s1", "billing")
    s.permission_id, s.permission_full, s.permission_note, s.permission_truncated = "r1", "Bash\n{}", "", False
    entry = {"kind": "permission", "trust": "held", "item": "i1", "action_digest": "d" * 64, "session": "billing",
             "session_id": "s1", "title": "t", "at": 1.0, "request_id": "r1"}
    first = {"name": "Dana", "until": 0}
    [row] = h.inbox.needs([entry], [s], working=lambda x: False, online=lambda x: True,
                          asked_first=lambda x: first)["needs_you"]
    assert row["can_approve"] and row["can_deny"] and row["why"] == ""
    s.machine = "devbox"
    [row] = h.inbox.needs([entry], [s], working=lambda x: False, online=lambda x: True,
                          asked_first=lambda x: first)["needs_you"]
    assert not row["can_approve"] and "Dana is asked first" in row["why"]



# ---------- only Claude Code in a terminal: its entrypoint, recorded at join ----------

@pytest.mark.parametrize("entrypoint,held", [("cli", True), ("claude-vscode", False), ("claude-desktop", False),
                                             (None, False), ("", False)])
def test_only_a_claude_code_in_a_terminal_is_held_for_the_screens(h, entrypoint, held):
    """An IDE (VS Code, JetBrains), the desktop app or an unknown kind keeps 0.12: its prompt is its terminal's."""
    s = add(h, "s1", "billing", entrypoint=entrypoint)
    page(h)
    assert h._nobody_hears(s) is (not held)


def test_the_join_records_the_entrypoint_and_a_rejoin_updates_it(h, tmp_path):
    body = {"id": "cc-ep", "name": "billing", "cwd": str(tmp_path), "pid": os.getpid(),
            "transcript": str(tmp_path / "t.jsonl"), "entrypoint": "cli"}

    async def go():
        await h._join(body)
        first = h.REGISTRY.sessions["cc-ep"].harness_data.get("entrypoint")
        await h._join({**body, "entrypoint": "claude-vscode"})
        return first, h.REGISTRY.sessions["cc-ep"].harness_data.get("entrypoint")

    assert asyncio.run(go()) == ("cli", "claude-vscode")


def test_a_join_with_no_entrypoint_or_a_strange_one_is_not_a_terminal(h, tmp_path):
    body = {"id": "cc-ep", "name": "billing", "cwd": str(tmp_path), "pid": os.getpid(),
            "transcript": str(tmp_path / "t.jsonl")}

    async def go(extra):
        await h._join({**body, **extra})
        return h.REGISTRY.sessions["cc-ep"].harness_data.get("entrypoint")

    assert asyncio.run(go({})) is None
    assert asyncio.run(go({"entrypoint": 5})) is None
    assert asyncio.run(go({"entrypoint": "x" * 500})) == "x" * 64


def test_register_session_sends_the_entrypoint_claude_code_gave_it(tmp_path):
    from test_auto_join_hook import _run, _session_env
    from test_scripts_token import FakeDaemon

    for entrypoint in ("cli", "claude-vscode", None):
        fake = FakeDaemon(tmp_path / f"state-{entrypoint}", {"name": "shop", "active": True})
        try:
            env = _session_env(fake)
            if entrypoint is None:
                env.pop("CLAUDE_CODE_ENTRYPOINT")
            else:
                env["CLAUDE_CODE_ENTRYPOINT"] = entrypoint
            _run(env)
            body = __import__("json").loads(fake.requests[0]["body"])
            assert body.get("entrypoint") == entrypoint
        finally:
            fake.close()



# ---------- a Claude Code too old to name a subagent's request is not held ----------

def test_the_version_is_read_from_the_last_line_that_names_one(tmp_path):
    t = tmp_path / "t.jsonl"
    t.write_text('{"version": "2.1.60"}\n{"type": "x"}\n{"version":"2.1.337"}\n{"type": "y"}\n')
    assert presence.version_of(str(t)) == (2, 1, 337)
    t.write_text('{"type": "no version"}\n')
    assert presence.version_of(str(t)) is None
    assert presence.version_of(str(tmp_path / "missing.jsonl")) is None and presence.version_of(None) is None


@pytest.mark.parametrize("line,held", [('{"version": "2.1.69"}', True), ('{"version": "2.1.68"}', False),
                                       ('{"version": "2.0.99"}', False), ('{"type": "no version"}', False)])
def test_only_a_claude_code_that_names_subagent_requests_is_held(h, tmp_path, line, held):
    """Claude Code names a subagent's request (agent_id) from 2.1.69 (its changelog): before that, or with no version
    in the file, a subagent's request could not be told apart, so nothing is held for the screens."""
    transcript = tmp_path / "cc.jsonl"
    transcript.write_text(line + "\n")
    s = add(h, "cc-1", "billing", transcript=str(transcript))
    page(h)

    async def go():
        async with client(h, cli=True) as c:
            hook = _hook(c, transcript_path=str(transcript))
            try:
                r = await asyncio.wait_for(asyncio.shield(hook), 1.5)
                return False, r.json()
            except asyncio.TimeoutError:
                s.permission_answer.set_result(None)
                await hook
                return True, None

    got_held, reply = asyncio.run(go())
    assert got_held is held and (held or reply == {})


def test_a_tap_answers_only_the_request_it_named_even_if_another_came_while_it_was_checked(h, monkeypatch):
    """The route awaits the dialog check; a new request that arrives meanwhile is not answered by a tap on the old one."""
    s = add(h, "s1", "billing")
    page(h)

    async def go():
        task = await _held(h, s)
        old = s.permission_id
        digest = _item(h, s, old).action_digest
        newer = asyncio.get_running_loop().create_future()

        async def checked(session):
            session.permission_id, session.permission_answer = "newer-1", newer  # a second request came meanwhile
            return False

        monkeypatch.setattr(h, "_answered_at_its_prompt", checked)
        async with client(h, cli=True) as cli:
            r = await cli.post("/voice/approve", json={"session": "billing", "request_id": old, "decision": "allow"})
            assert r.status_code == 409 and not newer.done()  # a client of 0.12 sends no digest: it may only deny
            r = await cli.post("/voice/approve", json={"session": "billing", "request_id": old, "decision": "allow",
                                                       "action_digest": digest})
        assert r.status_code == 409 and not newer.done()
        task.cancel()

    asyncio.run(go())


def test_a_held_request_is_never_dismissed_out_of_every_inbox(h):
    """Dismiss is a reported card's (docs/features/inbox.md): a held request waits for Approve, Deny or its terminal.
    A dismiss naming it is refused in words, and it stays on every screen."""
    s = add(h, "s1", "billing")
    page(h)

    async def go():
        task = await _held(h, s)
        async with client(h) as page_client, client(h, cli=True) as cli:
            entry = next(a for a in (await page_client.get("/voice/status")).json()["attention"] if a["kind"] == "permission")
            r = await page_client.post("/voice/attention", json={"id": entry["id"]})
            still = [a["id"] for a in (await cli.get("/voice/status")).json()["attention"] if a["kind"] == "permission"]
            needs = (await cli.get("/voice/inbox")).json()["needs_you"]
            await cli.post("/voice/approve", json={"session": "billing", "request_id": s.permission_id, "decision": "deny"})
            await task
            return r, entry["id"], still, needs

    r, held, still, needs = asyncio.run(go())
    assert r.status_code == 409 and "Approve or Deny" in r.json()["detail"]
    assert still == [held] and [n["trust"] for n in needs] == ["held"]


def _tools(*commands) -> str:
    """The assistant message asking for tools at once, as Claude Code writes it before it asks permission for each."""
    return json.dumps({"type": "assistant", "version": "2.1.337", "message": {"id": "m1", "stop_reason": "tool_use", "content": [
        {"type": "tool_use", "id": f"toolu_{i}", "name": "Bash", "input": {"command": c}} for i, c in enumerate(commands)]}}) + "\n"


def _result(i: int, error: bool = False) -> str:
    return json.dumps({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": f"toolu_{i}", "content": "ok", **({"is_error": True} if error else {})}]}}) + "\n"


def test_the_second_of_two_parallel_requests_is_held_after_the_first_is_answered_not_sent_to_its_terminal(h, tmp_path):
    """Claude Code asked for two tools at once. The first, answered on a screen, ran and wrote its result to the
    transcript while the second waited its turn: that is not an answer to the second, which is held and shown next."""
    transcript = tmp_path / "cc.jsonl"
    transcript.write_text(LINE + _tools("touch a.txt", "touch b.txt"))
    s = add(h, "cc-1", "billing", transcript=str(transcript))
    page(h)

    async def go():
        async with client(h, cli=True) as c:
            first = _hook(c, transcript_path=str(transcript))
            assert await until(lambda: bool(s.permission_id))
            rid = s.permission_id
            second = _hook(c, transcript_path=str(transcript), tool_input={"command": "touch b.txt"})
            await asyncio.sleep(0.3)
            r = await c.post("/voice/approve", json={"session": "billing", "request_id": rid, "decision": "allow",
                                                     "action_digest": _item(h, s, rid).action_digest})
            assert r.status_code == 200
            await asyncio.wait_for(first, 3)
            assert await until(lambda: bool(s.permission_id) and s.permission_id != rid, 3)
            with transcript.open("a") as f:
                f.write(_result(0))  # the first one ran, after the second's hold began
            await asyncio.sleep(1.2)  # the hold looks at the transcript each second
            held = not second.done() and "touch b.txt" in (s.permission_full or "")
            r = await c.post("/voice/approve", json={"session": "billing", "request_id": s.permission_id, "decision": "deny"})
            return held, r.status_code, (await asyncio.wait_for(second, 3)).json()

    held, code, answer = asyncio.run(go())
    assert held and code == 200
    assert answer["hookSpecificOutput"]["decision"]["behavior"] == "deny"


def test_a_request_answered_in_its_own_dialog_is_let_go_by_its_own_result(h, tmp_path):
    """Its tool's result (run, or refused in the dialog) names its tool_use id: that ends its hold at once."""
    transcript = tmp_path / "cc.jsonl"
    transcript.write_text(LINE + _tools("touch a.txt"))
    s = add(h, "cc-1", "billing", transcript=str(transcript))
    page(h)

    async def go():
        async with client(h, cli=True) as c:
            hook = _hook(c, transcript_path=str(transcript))
            assert await until(lambda: bool(s.permission_id))
            with transcript.open("a") as f:
                f.write(_result(0, error=True))  # "No" in its dialog
            return (await asyncio.wait_for(hook, 3)).json(), s.permission_id

    assert asyncio.run(go()) == ({}, None)


def test_a_hook_that_goes_away_clears_its_request_on_the_real_server(h, tmp_path):
    """Over a socket, behind the daemon's own middleware: a faked request said "disconnected", and the real one never did."""
    from test_risky_hook import listening

    s = add(h, "s1", "billing", cwd="/work/shop")
    h.state.conn = fake_conn()  # on a call: an answer in the terminal is not looked for, so only the connection says it
    body = json.dumps({"session_id": "s1", "hook_event_name": "PermissionRequest", "tool_name": "Bash", "cwd": "/work/shop",
                       "tool_input": {"command": "git status"}}).encode()

    async def go():
        async with listening(h, tmp_path) as port:
            _, hook = await asyncio.open_connection("127.0.0.1", port)
            hook.write(f"POST /voice/permission-hook HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nAuthorization: Bearer {h.TOKEN}\r\n"
                       f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
            assert await until(lambda: bool(s.permission_id), 30)
            await asyncio.sleep(1.5)
            assert s.permission_id  # a hook that waits keeps it
            hook.close()
            assert await until(lambda: s.permission_id is None, 10)

    asyncio.run(go())
