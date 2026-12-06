"""Hold without a call (L2, narrow form; docs/features/inbox.md): the screens' heartbeat, the rule in
`_held_for_screens`, the hold and its hand-back with no call, the answer from the command line, and that
`approvals.hold` = "call" and a call itself behave exactly as before."""

import asyncio
import os
import sys
import time
from pathlib import Path

import httpx
import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import attention  # noqa: E402
import guards  # noqa: E402
import presence  # noqa: E402
import skew  # noqa: E402
from sessions import Session  # noqa: E402
from test_orchestrator import add, d, fake_conn  # noqa: E402,F401  (d is a fixture)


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


@pytest.mark.parametrize("harness,setting,live,phone,held", [
    ("claude-code", "present", ["page"], False, True),
    ("codex", "present", ["mac"], True, False),  # followed only on a call: its TUI keeps it (the day-1 check)
    ("opencode", "present", ["phone"], True, False),
    ("claude-code", "present", [], False, False),  # nobody looks: the terminal, as before
    ("claude-code", "present", [], True, True),  # hold for my phone
    ("claude-code", "call", ["page"], True, False),  # 0.12's behaviour: only a call holds
    ("hermes", "present", ["page"], True, False),  # an agent not checked for its own prompt: never held for screens
    ("openclaw", "present", ["page"], False, False),
])
def test_the_rule(harness, setting, live, phone, held):
    assert presence.holds(harness, setting, live, phone) is held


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


# ---------- OpenCode and Codex: with no call their prompts stay theirs, a live screen or not ----------

def test_opencode_with_no_call_keeps_its_own_prompt_even_with_a_screen_live(h, tmp_path, monkeypatch):
    """With no call nothing follows an OpenCode session, so its requests never reach Pointe; when something does (a
    follower left running), Pointe still leaves the request to OpenCode's own prompt."""
    from test_opencode import FakeOpenCode, _serve

    monkeypatch.setattr(h.harnesses.HOST, "state_dir", tmp_path)
    monkeypatch.setattr("harnesses.opencode.RESYNC_SECS", 0.2)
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
            await fake.events.put({"type": "permission.asked", "data": {
                "id": "per_1", "sessionID": "ses_live", "action": "bash", "resources": ["rm -rf build"]}})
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
    import tempfile

    from harnesses.codex import Codex, Connection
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
    transcript.write_text('{"type": "assistant"}\n')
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


def test_the_transcript_signal_never_acts_during_a_call(tmp_path):
    transcript = tmp_path / "cc.jsonl"
    transcript.write_text("x\n")
    calling = [True]

    async def disconnected():
        return False

    gone = presence.answered_at_its_prompt(str(transcript), disconnected, lambda: not calling[0])

    async def go():
        transcript.write_text("x\ny\n")
        during = await gone()
        calling[0] = False
        return during, await gone()

    assert asyncio.run(go()) == (False, True)
    assert asyncio.run(presence.answered_at_its_prompt(None, disconnected, lambda: True)()) is False  # no transcript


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
    old.write_text("x\n")
    new.write_text("y\n")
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
    old.write_text("x\n")
    new.write_text("y\n")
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
    main.write_text("x\n")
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
    main.write_text("x\n")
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
    """0.12 exactly: a night shift's request is never handed back, and a request a person on this machine can answer
    ends only when answered or when its hook drops, whatever the screens and the setting."""
    transcript = tmp_path / "cc.jsonl"
    transcript.write_text("x\n")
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
             "title": "t", "at": 1.0, "request_id": "r1"}
    first = {"name": "Dana", "until": 0}
    [row] = h.inbox.needs([entry], [s], working=lambda x: False, online=lambda x: True,
                          asked_first=lambda x: first)["needs_you"]
    assert row["can_approve"] and row["can_deny"] and row["why"] == ""
    s.machine = "devbox"
    [row] = h.inbox.needs([entry], [s], working=lambda x: False, online=lambda x: True,
                          asked_first=lambda x: first)["needs_you"]
    assert not row["can_approve"] and "Dana is asked first" in row["why"]
