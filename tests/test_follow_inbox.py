"""Following every joined session for the inbox (pointe/follow.py, the reason "inbox"): each turn that finished or failed
is told once, whatever else starts, stops or moves meanwhile; what it costs is bounded. The daemon's side, with
/voice/inbox, is tests/test_inbox_turn_ends.py. Synthetic records only: no agent, vendor or model runs.

uv run --locked pytest -q tests/test_follow_inbox.py
"""

import asyncio
import json
import subprocess
import sys
import time
import types
import tracemalloc
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe import follow  # noqa: E402
from pointe.sessions import Session  # noqa: E402
from test_codex import THREAD, _turn  # noqa: E402
from test_follow import CodexAgent, OpenCodeAgent, _cc_session, _codex, _opencode, cx_path, state, until  # noqa: E402,F401
from test_hold_agents import Everyone  # noqa: E402


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(follow, "INBOX_POLL_SECS", 0.02)
    monkeypatch.setattr(follow, "ALIVE_EVERY_SECS", 0.05)
    entry = follow.ClaudeEnds.entry

    def counted(self, *a, **kw):
        self.read = getattr(self, "read", 0) + 1
        return entry(self, *a, **kw)

    monkeypatch.setattr(follow.ClaudeEnds, "entry", counted)


def stamp(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).isoformat().replace("+00:00", "Z")


def turn(n, end="finished", at=None, **duration) -> list[dict]:
    """One turn as Claude Code writes it; `at` stamps its entries."""
    when = {} if at is None else {"timestamp": stamp(at)}
    last = {"finished": {"message": {"id": f"m{n}", "stop_reason": "end_turn", "content": [{"type": "text", "text": "Done."}]}},
            "failed": {"isApiErrorMessage": True, "message": {"id": f"m{n}", "stop_reason": "stop_sequence", "content": []}},
            "working": {"message": {"id": f"m{n}", "stop_reason": "tool_use", "content": []}}}[end]
    return [{"type": "user", "uuid": f"u{n}", **when, "message": {"content": "go on"}},
            {"type": "assistant", "uuid": f"a{n}", **when, **last},
            *([] if end == "working" else [{"type": "system", "subtype": "turn_duration", "uuid": f"d{n}", **when,
                                            "durationMs": 9, **duration}])]


def write(path, entries, mode="a") -> None:
    """Each entry carries the time it is written, as Claude Code's do: one with none, written while the follower still
    opens the record, would be read as its past."""
    with open(path, mode) as f:
        f.writelines(json.dumps({"timestamp": stamp(time.time()), **e}) + "\n" for e in entries)


def follower():
    """A follower and what it tells the inbox: (session id, outcome)."""
    told, f = [], follow.Follower(clock=time.time)
    f.turn_over = lambda session, outcome, event: told.append((session.id, outcome))
    return f, told


async def inbox(f, s, *more):
    await f.update({s.id: s}, {s.id: {"inbox", *more}}, feed=None)


async def caught_up(f, s) -> None:
    """Each line of the record was read, however long that took."""
    lines = len(Path(s.transcript).read_text().splitlines())
    assert lines, "an empty record does not show that it was opened"
    assert await until(lambda: getattr(getattr(f._tracks.get(s.id), "ends", None), "read", 0) >= lines)


async def stop(f):
    await f.update({}, {})


# ---------- Claude Code ----------

def test_each_turn_that_finished_or_failed_is_told_once_and_no_other(state):  # noqa: F811
    s = _cc_session(state)

    async def go():
        f, told = follower()
        await inbox(f, s)
        await asyncio.sleep(0.1)
        write(s.transcript, [*turn(1), *turn(2, "failed"), *turn(3, "working"),
                             {"type": "user", "uuid": "i", "message": {"content": "[Request interrupted by user]"}}, *turn(4)])
        await asyncio.sleep(0.4)
        await inbox(f, s)  # the next rounds change nothing
        await asyncio.sleep(0.1)
        await stop(f)
        return told

    assert asyncio.run(go()) == [("cc-1", "finished"), ("cc-1", "failed"), ("cc-1", None), ("cc-1", "finished")]


def test_a_call_and_a_watch_coming_and_going_change_nothing(state):  # noqa: F811
    """The same watcher runs on: the turn each began or ended in is told once."""
    s = _cc_session(state)

    async def go():
        f, told = follower()
        await inbox(f, s)
        await asyncio.sleep(0.1)
        n = 0
        for change in (lambda: f.update({s.id: s}, {s.id: {"inbox"}}, call_up=True), lambda: inbox(f, s),
                       lambda: f.want(s), lambda: f.drop(s.id)):
            n += 1
            entries = turn(n)
            write(s.transcript, entries[:2])  # the change comes in the middle of the turn
            await change()
            write(s.transcript, entries[2:])
            await asyncio.sleep(0.15)
        await stop(f)
        return told

    assert asyncio.run(go()) == [("cc-1", "finished")] * 4


def test_an_exit_in_the_middle_of_a_turn_is_no_outcome_and_one_after_its_answer_is_a_finished_turn(state):  # noqa: F811
    """Closing a terminal is no failure. A turn whose final answer was written is over, also when its process went
    before anything read it."""
    def exits_after(entries):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        s = _cc_session(state, pid=child.pid)
        write(s.transcript, turn(90), "w")

        async def go():
            f, told = follower()
            await inbox(f, s)
            await caught_up(f, s)
            write(s.transcript, entries)
            child.kill()
            child.wait()
            assert await until(lambda: told)
            await stop(f)
            return told

        return asyncio.run(go())

    assert exits_after(turn(1, "working")) == [("cc-1", None)]
    assert exits_after(turn(1)[:2]) == [("cc-1", "finished")]
    assert exits_after(turn(1)) == [("cc-1", "finished")]
    assert exits_after(turn(1, "failed")) == [("cc-1", "failed")]


def test_a_session_that_went_and_is_still_listed_is_told_once(state):  # noqa: F811
    """Each round that still names it starts nothing: its exit is not told again, to the inbox or to a watch."""
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    s = _cc_session(state, pid=child.pid)

    async def go():
        f, told = follower()
        events = []
        f.listen(events.append)
        await inbox(f, s)
        await asyncio.sleep(0.15)
        write(s.transcript, turn(1, "working"))
        child.kill()
        child.wait()
        await asyncio.sleep(0.3)
        for _ in range(3):
            await inbox(f, s)
            await asyncio.sleep(0.15)
        await stop(f)
        return told, len(events)

    assert asyncio.run(go()) == ([("cc-1", None)], 1)


def test_a_session_taken_off_before_its_last_lines_were_read_still_tells_them(state, monkeypatch):  # noqa: F811
    monkeypatch.setattr(follow, "INBOX_POLL_SECS", 5.0)
    s = _cc_session(state)
    write(s.transcript, turn(90))

    async def go():
        f, told = follower()
        await inbox(f, s)
        await caught_up(f, s)
        write(s.transcript, turn(1))
        await stop(f)
        return told

    assert asyncio.run(go()) == [("cc-1", "finished")]


def test_a_turn_that_ended_before_following_is_not_told_and_one_that_ended_while_it_began_is(state):  # noqa: F811
    s = _cc_session(state)

    async def go():
        f, told = follower()
        write(s.transcript, turn(1, at=time.time() - 60))
        f.follow(s)  # as it registers; its watcher has read nothing yet
        write(s.transcript, turn(2, at=time.time() + 0.01))
        await asyncio.sleep(0.3)
        await stop(f)
        return told

    assert asyncio.run(go()) == [("cc-1", "finished")]


def test_a_turn_that_ended_in_a_new_record_before_it_was_found_is_told(state, monkeypatch):  # noqa: F811
    """/clear moves the session to a new file; a quick first turn there may be over before Pointe asks where it is."""
    monkeypatch.setattr(follow, "REPOINT_SECS", 0.3)
    s = _cc_session(state)
    new = Path(s.transcript).with_name("cc-2.jsonl")

    async def go():
        f, told = follower()
        await inbox(f, s)
        await asyncio.sleep(0.1)
        write(new, [*turn(1, at=time.time() - 3600), *turn(2, at=time.time())])  # the old one: /resume to a long record
        s.transcript = str(new)
        await asyncio.sleep(0.6)
        await stop(f)
        return told

    assert asyncio.run(go()) == [("cc-1", "finished")]


@pytest.mark.parametrize("to", ["/clear", "/resume"])
def test_the_last_lines_of_a_record_the_session_left_are_still_told(state, monkeypatch, to):  # noqa: F811
    """/clear and /resume move the session to another record: what the old one got since the last look is read first."""
    monkeypatch.setattr(follow, "INBOX_POLL_SECS", 0.4)
    monkeypatch.setattr(follow, "REPOINT_SECS", 0.0)
    s = _cc_session(state)
    new = Path(s.transcript).with_name("cc-2.jsonl")

    async def go():
        f, told = follower()
        await inbox(f, s)
        await asyncio.sleep(0.2)
        write(s.transcript, [*turn(1, "failed"), *turn(2)])
        write(new, turn(9, at=time.time() - 3600) if to == "/resume" else [])
        s.transcript = str(new)
        assert await until(lambda: len(told) == 2)
        write(new, turn(3))
        assert await until(lambda: len(told) == 3)
        await stop(f)
        return [o for _, o in told]

    assert asyncio.run(go()) == ["failed", "finished", "finished"]


def background(tool, n=0) -> list[dict]:
    """The agent starts a command or another agent in the background, and Claude Code says it runs."""
    said = {"backgroundTaskId": f"b{n}"} if tool == "Bash" else {"isAsync": True, "agentId": f"b{n}", "status": "async_launched"}
    return [{"type": "assistant", "uuid": f"bg{n}", "timestamp": stamp(time.time()), "message": {
                "id": f"mbg{n}", "stop_reason": "tool_use", "content": [{"type": "tool_use", "id": f"toolu_bg{n}", "name": tool,
                "input": {"command" if tool == "Bash" else "prompt": "work", "run_in_background": True}}]}},
            {"type": "user", "uuid": f"bgr{n}", "toolUseResult": said, "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"toolu_bg{n}", "content": "started"}]}}]


def report(n=0) -> dict:
    return {"type": "user", "uuid": f"rep{n}", "origin": {"kind": "task-notification"}, "message": {
        "content": f"<task-notification><task-id>b{n}</task-id><tool-use-id>toolu_bg{n}</tool-use-id>"
                   "<status>completed</status></task-notification>"}}


@pytest.mark.parametrize("durations", [True, False], ids=["turn_duration", "an older record"])
@pytest.mark.parametrize("tool,want", [("Bash", ["finished"] * 2), ("Agent", [None, "finished"])])
def test_a_background_agent_holds_its_turn_and_a_background_command_does_not(state, monkeypatch, tool, want, durations):  # noqa: F811
    """A dev server never ends: a turn that left one on is over. An agent's report starts the turn that ends it. A
    watch on the session hears "not done" for both, as before."""
    monkeypatch.setattr(follow, "SETTLE_SECS", 0.05)
    s = _cc_session(state)
    agents = {"pendingBackgroundAgentCount": 1} if tool == "Agent" else {}
    whole = lambda n, **more: turn(n, **more) if durations else turn(n)[:-1]  # noqa: E731
    write(s.transcript, [*whole(90), *whole(91)])

    async def go():
        f, told = follower()
        kinds = []
        f.listen(lambda e: kinds.append(e["kind"]))
        await inbox(f, s)
        await asyncio.sleep(0.1)
        first = whole(1, **agents)
        write(s.transcript, [first[0], *background(tool), *first[1:]])
        await asyncio.sleep(0.3)
        assert [o for _, o in told] == want[:1] and kinds == ["partial"]
        write(s.transcript, [report(), *whole(2)[1:]])
        await asyncio.sleep(0.3)
        await stop(f)
        return [o for _, o in told], kinds

    assert asyncio.run(go()) == (want, ["partial", "done_candidate"])


def test_an_agent_started_before_the_part_read_holds_the_turn_by_claude_codes_own_count(state, monkeypatch):  # noqa: F811
    monkeypatch.setattr(follow, "TAIL_BYTES", 20_000)
    s = _cc_session(state)
    filler = {"type": "user", "uuid": "f", "message": {"content": [{"type": "tool_result", "tool_use_id": "t", "content": "x" * 30_000}]}}
    write(s.transcript, [*background("Agent"), filler, *turn(0, pendingBackgroundAgentCount=1)])

    async def go():
        f, told = follower()
        await inbox(f, s)
        await asyncio.sleep(0.1)
        write(s.transcript, [*turn(1, pendingBackgroundAgentCount=1), *turn(2)])
        await asyncio.sleep(0.2)
        await stop(f)
        return [o for _, o in told]

    assert asyncio.run(go()) == [None, "finished"]


@pytest.mark.parametrize("then,want", [("nothing", [None, "finished"]), ("a new turn was stopped", [None, None, "finished"]),
                                       ("a new turn failed", [None, "failed", "finished"]), ("a new turn runs", [None]),
                                       ("a new turn ended", [None, "finished"]), ("it was closed", [None])])
def test_a_turn_held_by_an_agent_that_never_reports_is_told_once_in_the_end(state, then, want):  # noqa: F811
    """An agent that died says nothing, and nothing else would: the session is not silent for good."""
    s = _cc_session(state)

    async def go():
        f, told = follower()
        now = [time.time()]
        f.clock = lambda: now[0]
        await inbox(f, s)
        first = turn(1, pendingBackgroundAgentCount=1)
        write(s.transcript, [first[0], *background("Agent"), *first[1:]])
        await caught_up(f, s)
        now[0] += follow.HELD_SECS - 60
        await inbox(f, s)
        assert [o for _, o in told] == [None]
        if then == "a new turn runs":
            write(s.transcript, turn(2, "working"))
        elif then == "a new turn ended":
            write(s.transcript, turn(2))
        elif then == "a new turn was stopped":
            write(s.transcript, [*turn(2, "working"), {"type": "user", "uuid": "i", "message": {
                "content": "[Request interrupted by user]"}}])
        elif then == "a new turn failed":
            write(s.transcript, turn(2, "failed"))
        elif then == "it was closed":
            await stop(f)
        if then != "it was closed":
            await caught_up(f, s)
        now[0] += 120
        if then != "it was closed":
            for _ in range(3):
                await inbox(f, s)
        got = [o for _, o in told]
        await stop(f)
        return got

    assert asyncio.run(go()) == want


SHAPES = ["the count alone", "the count and the agent", "an older record"]


def held_turn(shape, n, *before, agents=1) -> list[dict]:
    """A turn that ends with a background agent running, as each kind of record says it."""
    one = turn(n, pendingBackgroundAgentCount=agents) if shape != SHAPES[2] else turn(n)[:-1]
    return [one[0], *(before if shape != SHAPES[0] else ()), *one[1:]]


@pytest.mark.parametrize("shape", SHAPES)
def test_turns_are_held_for_one_hour_in_all_and_listed_as_they_end_from_then_on(state, monkeypatch, shape):  # noqa: F811
    """Seven turns in four hours with an agent that never reports, or with one after another: the hour begins with the
    first turn held and no later one restarts it. Once no agent runs, the next one has an hour of its own."""
    monkeypatch.setattr(follow, "SETTLE_SECS", 0.05)
    s = _cc_session(state)
    write(s.transcript, [*held_turn(shape, 90, agents=0), *held_turn(shape, 91, agents=0)])

    async def go():
        f, told = follower()
        now = [time.time()]
        f.clock = lambda: now[0]
        kinds = []
        f.listen(lambda e: kinds.append(e["kind"]))

        async def ends(n, *before, agents=1):
            was = len(told)
            write(s.transcript, held_turn(shape, n, *before, agents=agents))
            await caught_up(f, s)
            now[0] += 1  # it settles
            assert await until(lambda: len(kinds) == n)
            now[0] += 40 * 60
            return [o for _, o in told[was:]]

        await inbox(f, s)
        await caught_up(f, s)
        assert await ends(1, *background("Agent", 1)) == [None]
        assert await ends(2) == [None]
        assert await ends(3) == ["finished"], "the hour is over: told once, with no round in between"
        assert await ends(4, report(1), *background("Agent", 2)) == ["finished"], "another agent restarts nothing"
        for n in (5, 6, 7):
            await inbox(f, s)
            assert await ends(n) == ["finished"]
        assert await ends(8, report(2), agents=0) == ["finished"], "no agent runs"
        assert await ends(9, *background("Agent", 3)) == [None], "an hour of its own"
        assert await ends(10) == [None]
        before = len(told)
        await inbox(f, s)
        assert [o for _, o in told[before:]] == ["finished"], "and the last one held is told when it is over"
        assert [o for _, o in told] == [None] * 2 + ["finished"] * 6 + [None] * 2 + ["finished"], "and none twice"
        await stop(f)
        return kinds

    assert asyncio.run(go()) == ["partial"] * 7 + ["done_candidate"] + ["partial"] * 2, "a watch hears that they are not done"


@pytest.mark.parametrize("seen", ["its exit was seen", "taken off first"])
@pytest.mark.parametrize("after,want", [([], [None, "finished"]), (turn(2, "working"), [None, None, "finished"])],
                         ids=["idle", "a turn runs"])
@pytest.mark.parametrize("shape", SHAPES)
def test_a_held_turn_is_told_when_its_session_exits(state, monkeypatch, shape, after, want, seen):  # noqa: F811
    """Its agent went with the process: nothing is waited for any more."""
    monkeypatch.setattr(follow, "SETTLE_SECS", 0.05)
    if seen == "taken off first":
        monkeypatch.setattr(follow, "ALIVE_EVERY_SECS", 30.0)
        want = [None, "finished"]
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    s = _cc_session(state, pid=child.pid)
    write(s.transcript, [*held_turn(shape, 90, agents=0), *held_turn(shape, 91, agents=0)], "w")

    async def go():
        f, told = follower()
        events = []
        f.turn_over = lambda session, outcome, event: (told.append((session.id, outcome)), events.append(event))
        await inbox(f, s)
        await caught_up(f, s)
        write(s.transcript, held_turn(shape, 1, *background("Agent", 1)))
        assert await until(lambda: told)
        ended = events[0]["at"]
        write(s.transcript, after)
        await caught_up(f, s)
        child.kill()
        child.wait()
        if seen == "its exit was seen":
            assert await until(lambda: len(told) == len(want))
        await stop(f)
        assert events[-1]["at"] == ended, "with when it ended, not when its session went"
        return [o for _, o in told]

    assert asyncio.run(go()) == want


@pytest.mark.parametrize("seen", ["its exit was seen", "taken off first"])
@pytest.mark.parametrize("past", [[*turn(90)[:-1], *turn(91)[:-1]], [*turn(90), *turn(91)[:-1]]],
                         ids=["an older record", "the last end not written"])
def test_an_idle_session_that_exits_does_not_list_its_old_turn(state, monkeypatch, past, seen):  # noqa: F811
    if seen == "taken off first":
        monkeypatch.setattr(follow, "ALIVE_EVERY_SECS", 30.0)
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    s = _cc_session(state, pid=child.pid)
    write(s.transcript, past, "w")

    async def go():
        f, told = follower()
        await inbox(f, s)
        await caught_up(f, s)
        child.kill()
        child.wait()
        if seen == "its exit was seen":
            assert await until(lambda: not f.following(s.id))
        await stop(f)
        return [o for _, o in told if o]

    assert asyncio.run(go()) == []


def test_a_held_turn_outlives_its_watcher_and_waits_for_the_turn_that_runs(state):  # noqa: F811
    """The watcher that began again knows that a turn runs; the one before it cannot."""
    s = _cc_session(state)
    write(s.transcript, turn(90))

    async def go():
        f, told = follower()
        later = [0.0]
        f.clock = lambda: time.time() + later[0]
        await inbox(f, s)
        await caught_up(f, s)
        write(s.transcript, held_turn(SHAPES[0], 1))
        assert await until(lambda: told)
        for task in f._ends[s.id]:
            task.cancel()
        await asyncio.gather(*f._ends[s.id], return_exceptions=True)
        await inbox(f, s)
        write(s.transcript, turn(2, "working"))
        await caught_up(f, s)
        later[0] = follow.HELD_SECS + 1
        await inbox(f, s)
        assert [o for _, o in told] == [None], "its own end is told"
        write(s.transcript, [{"type": "user", "uuid": "i", "message": {"content": "[Request interrupted by user]"}}])
        await caught_up(f, s)
        await inbox(f, s)
        got = [o for _, o in told]
        await stop(f)
        return got

    assert asyncio.run(go()) == [None, None, "finished"], "it gave none: the one held is told after all"


@pytest.mark.parametrize("durations", [True, False], ids=["turn_duration", "an older record"])
def test_a_watch_is_not_told_of_the_turn_that_ended_before_it(state, monkeypatch, durations):  # noqa: F811
    """The session was followed already, so that turn's end may be read, or settle, only after the watch was asked for:
    it still says when it ended, and the watch takes no end from before its own start (handoffs.Handoffs.end)."""
    monkeypatch.setattr(follow, "INBOX_POLL_SECS", 0.4)
    monkeypatch.setattr(follow, "SETTLE_SECS", 0.5)
    s = _cc_session(state)
    whole = lambda n, **k: turn(n, **k) if durations else turn(n, **k)[:-1]  # noqa: E731
    write(s.transcript, [*whole(90), *whole(91)])

    async def go():
        f, told = follower()
        events = []
        f.listen(events.append)
        await inbox(f, s)
        await asyncio.sleep(0.2)
        write(s.transcript, whole(1, at=time.time()))
        await asyncio.sleep(0.01)
        armed_at = time.time()
        assert await f.want(s) is None
        write(s.transcript, turn(2, "working"))
        await asyncio.sleep(1.0)
        first = [(e["kind"], e["at"] < armed_at) for e in events]
        write(s.transcript, whole(3, at=time.time()))
        await asyncio.sleep(1.0)
        await f.drop(s.id)
        await stop(f)
        return first, [e["at"] > armed_at for e in events[1:]], [o for _, o in told]

    assert asyncio.run(go()) == ([("done_candidate", True)], [True], ["finished"] * 2)


def test_a_huge_record_is_read_only_at_its_end(state):  # noqa: F811
    s = _cc_session(state)
    with open(s.transcript, "wb") as f:
        f.truncate(400_000_000)  # a hole: no disk is used, and reading it all would still take 400 MB
        f.seek(0, 2)
        f.write(b"\n")
    write(s.transcript, turn(1))

    async def go():
        f, told = follower()
        tracemalloc.start()
        try:
            await inbox(f, s)
            await asyncio.sleep(0.5)
            write(s.transcript, turn(2))
            assert await until(lambda: told)
            return told, tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
            await stop(f)

    told, peak = asyncio.run(go())
    assert told == [("cc-1", "finished")]
    assert peak < 20_000_000, f"{peak / 1e6:.0f} MB at peak"


def test_a_session_followed_for_the_inbox_only_is_read_slowly_and_a_watched_one_quickly(state, monkeypatch):  # noqa: F811
    monkeypatch.undo()
    assert 1.0 <= follow.INBOX_POLL_SECS <= 2.0
    f, _ = follower()
    assert f._poll("a") == follow.INBOX_POLL_SECS
    f._armed["a"] = {"handoff"}
    assert f._poll("a") == follow.POLL_SECS == 0.3


def test_the_record_is_looked_at_as_often_as_its_reason_needs(state, monkeypatch):  # noqa: F811
    """By the pause it asks for between two looks, never by counting looks: a busy machine makes fewer."""
    slow, quick = 0.0123, 0.0045  # no other pause here is as long
    monkeypatch.setattr(follow, "INBOX_POLL_SECS", slow)
    monkeypatch.setattr(follow, "POLL_SECS", quick)
    s = _cc_session(state)
    pauses, sleep = [], asyncio.sleep

    async def spy(secs, *more):
        if secs in (slow, quick):
            pauses.append(secs)
        return await sleep(secs, *more)

    async def go():
        f, _ = follower()
        monkeypatch.setattr(asyncio, "sleep", spy)
        await inbox(f, s)
        assert await until(lambda: len(pauses) > 3) and set(pauses) == {slow}
        assert await f.want(s) is None
        pauses.clear()
        assert await until(lambda: len(pauses) > 3) and set(pauses[1:]) == {quick}
        await f.drop(s.id)
        pauses.clear()
        assert await until(lambda: len(pauses) > 3) and set(pauses[1:]) == {slow}
        await stop(f)

    asyncio.run(go())


# ---------- Codex ----------

def with_codex(monkeypatch, path, go, **kw):
    fake = CodexAgent(path, **kw)

    async def run():
        cx, s = await _codex(monkeypatch, fake)
        f, told = follower()
        try:
            return await go(fake, f, s, told)
        finally:
            await stop(f)
            await cx.link.close()
            await fake.stop()

    return asyncio.run(run())


def test_codex_turns_are_told_and_one_that_ended_while_following_began_is(state, monkeypatch, cx_path):  # noqa: F811
    async def go(fake, f, s, told):
        now = int(time.time())
        fake.turns += [{**_turn("turn2", "a", "b"), "completedAt": now - 60},
                       {**_turn("turn3", "a", "b"), "completedAt": now + 1}]
        f.follow(s)
        assert await until(lambda: len(told) == 1)
        for tid, status in (("turn4", "completed"), ("turn5", "failed"), ("turn6", "interrupted")):
            await fake.push("turn/completed", {"threadId": THREAD, "turn": {"id": tid, "status": status}})
        await asyncio.sleep(0.2)
        return [outcome for _, outcome in told]

    assert with_codex(monkeypatch, cx_path, go) == ["finished", "finished", "failed", None]


def test_a_thread_a_plain_codex_holds_is_left_alone_for_a_while(state, monkeypatch, cx_path):  # noqa: F811
    """Not asked again each round, and not heard: its turns are written by whoever else follows it."""
    async def go(fake, f, s, told):
        fake.plain_tui = True
        await inbox(f, s)
        assert await until(lambda: not f.hears(s.id))
        asked = [m for m, _ in fake.calls].count("thread/resume")
        for _ in range(3):
            await inbox(f, s)
            await asyncio.sleep(0.05)
        return asked, [m for m, _ in fake.calls].count("thread/resume"), f.hears(s.id)

    assert with_codex(monkeypatch, cx_path, go) == (1, 1, False)


# ---------- OpenCode ----------

class Broadcasting(OpenCodeAgent):
    """OpenCodeAgent with every event sent to every client, and any session id."""

    def __init__(self):
        super().__init__()
        self.events = Everyone(heard=True)

    async def get_session(self, request):
        return web_json({"data": {"id": request.match_info["sid"], "title": "Shop", "time": {"created": 1}}})

    async def job_list(self, request):
        return web_json({"data": []})

    async def event_stream(self, request):
        from aiohttp import web

        self.streams += 1
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await response.prepare(request)
        await response.write(b'data: {"type": "server.connected", "data": {}}\n\n')
        mine = asyncio.Queue()
        self.events.clients.append(mine)
        try:
            while (event := await mine.get()).get("type") != "test.close":
                await response.write(f"data: {json.dumps(event)}\n\n".encode())
            return response
        finally:
            self.streams -= 1
            self.events.clients.remove(mine)


def web_json(body):
    from aiohttp import web

    return web.json_response(body)


def test_fifty_opencode_sessions_share_one_event_stream_also_after_it_dropped(state, monkeypatch):  # noqa: F811
    """One connection each would use up the client's 100 (the approvals watcher has one each too), and then nothing
    could be asked of the service."""
    fake = Broadcasting()

    async def ended(n, sid):
        await fake.events.put({"id": f"evt_{n}_{sid}", "type": "session.execution.succeeded", "data": {"sessionID": sid}})

    async def go():
        runner, oc, _ = await _opencode(monkeypatch, fake)
        f, told = follower()
        all_ = {f"ses_{i}": Session(id=f"ses_{i}", name=f"n{i}", cwd="/", pid=0, transcript="", harness="opencode")
                for i in range(50)}
        try:
            await f.update(all_, {sid: {"inbox"} for sid in all_})
            assert await until(lambda: fake.events.clients)
            await asyncio.sleep(0.3)
            streams = fake.streams
            for sid in all_:
                await ended(1, sid)
            assert await until(lambda: len(told) == 50)
            await fake.events.put({"type": "test.close"})
            assert await until(lambda: fake.streams == 0) and await until(lambda: fake.streams == 1)
            await asyncio.sleep(0.3)
            for sid in all_:
                await ended(2, sid)
            assert await until(lambda: len(told) == 100)
            return streams, fake.streams, sorted(told) == sorted([(sid, "finished") for sid in all_] * 2)
        finally:
            await stop(f)
            left = await until(lambda: all(one._task.done() for one in f._streams.values()))
            await oc.service.close()
            await runner.cleanup()
            assert left, "the last session gone, the stream is closed"

    assert asyncio.run(go()) == (1, 1, True)


def test_opencode_turns_are_told_and_one_that_ended_while_following_began_is(state, monkeypatch):  # noqa: F811
    async def go():
        fake = OpenCodeAgent()
        runner, oc, s = await _opencode(monkeypatch, fake)
        f, told = follower()
        try:
            f.follow(s)
            fake.idle = (time.time() * 1000 + 5, "succeeded")
            assert await until(lambda: len(told) == 1)
            for n, kind in enumerate(("succeeded", "failed", "interrupted")):
                await fake.events.put({"id": f"e{n}", "type": f"session.execution.{kind}", "data": {"sessionID": s.id}})
            assert await until(lambda: len(told) == 4)
            return [outcome for _, outcome in told]
        finally:
            await stop(f)
            await oc.service.close()
            await runner.cleanup()

    assert asyncio.run(go()) == ["finished", "finished", "failed", None]


def test_a_codex_turn_that_ended_in_the_second_following_began_is_told_once_also_after_the_watcher_died(
        state, monkeypatch, cx_path):  # noqa: F811
    """Codex gives whole seconds. A watcher that died and began again tells nothing twice."""
    async def go(fake, f, s, told):
        while time.time() % 1 > 0.5:  # not over the edge of a second
            await asyncio.sleep(0.05)
        f.follow(s)
        fake.turns += [{**_turn("turn3", "a", "b"), "completedAt": int(time.time())}]
        assert await until(lambda: len(told) == 1)
        f._ends[s.id][0].cancel()
        await asyncio.sleep(0.1)
        f.follow(s)
        await asyncio.sleep(0.5)
        return [o for _, o in told]

    assert with_codex(monkeypatch, cx_path, go) == ["finished"]


def test_an_opencode_turn_that_ran_whole_while_the_stream_was_down_is_told(state, monkeypatch):  # noqa: F811
    async def go():
        fake = Broadcasting()
        fake.get_session = types.MethodType(OpenCodeAgent.get_session, fake)
        fake.idle = (time.time() * 1000 - 60_000, "succeeded")
        runner, oc, s = await _opencode(monkeypatch, fake)
        f, told = follower()
        try:
            f.follow(s)
            assert await until(lambda: fake.streams == 1)
            await fake.events.put({"type": "test.close"})
            fake.idle = (time.time() * 1000, "succeeded")
            assert await until(lambda: told and fake.streams == 1, 5)
            await fake.events.put({"type": "test.close"})  # and once only
            await asyncio.sleep(1.5)
            return [o for _, o in told]
        finally:
            await stop(f)
            await oc.service.close()
            await runner.cleanup()

    assert asyncio.run(go()) == ["finished"]


@pytest.mark.parametrize("stamped", [True, False], ids=["its event says when", "it does not"])
@pytest.mark.parametrize("next_turn,want", [(False, ["finished"]), (True, ["finished", "finished"])],
                         ids=["no other turn", "a turn while it was down"])
def test_an_end_the_stream_gave_is_not_told_again_from_the_session_after_a_drop(state, monkeypatch, stamped, next_turn, want):  # noqa: F811
    """The session's own time.idle may still be the turn's before when the end arrives. The newer time read after a drop
    is a missed end only when a turn began (time.busy) after the last end told."""
    async def go():
        fake = Broadcasting()
        fake.get_session = types.MethodType(OpenCodeAgent.get_session, fake)
        now = time.time() * 1000
        fake.idle, fake.busy = (now - 60_000, "succeeded"), now - 1000  # the turn runs
        runner, oc, s = await _opencode(monkeypatch, fake)
        f, told = follower()
        try:
            f.follow(s)
            assert await until(lambda: fake.streams == 1)
            ended = time.time() * 1000
            await fake.events.put({"id": "e1", "type": "session.execution.succeeded", "data": {"sessionID": s.id},
                                   **({"created": ended} if stamped else {})})
            assert await until(lambda: told)
            await asyncio.sleep(0.2)
            fake.idle = (time.time() * 1000, "succeeded") if not stamped else (ended + 1, "succeeded")
            if next_turn:
                fake.busy = time.time() * 1000 + 1
                fake.idle = (fake.busy + 5, "succeeded")
            await fake.events.put({"type": "test.close"})
            assert await until(lambda: fake.streams == 0) and await until(lambda: fake.streams == 1, 5)
            await asyncio.sleep(0.2)
            return [o for _, o in told]
        finally:
            await stop(f)
            await oc.service.close()
            await runner.cleanup()

    assert asyncio.run(go()) == want


@pytest.mark.parametrize("jobs,want", [([{"kind": "shell"}], ["finished"]), ([{"kind": "shell"}, {"kind": "subagent"}], [None]),
                                       (None, [None])], ids=["a dev server", "a subagent", "cannot be read"])
def test_an_opencode_subagent_holds_its_turn_and_a_shell_does_not(state, monkeypatch, jobs, want):  # noqa: F811
    """A held one is told in the end, as Claude Code's: also when OpenCode could not say what still runs."""
    async def go():
        fake = OpenCodeAgent()
        fake.jobs = jobs
        runner, oc, s = await _opencode(monkeypatch, fake)
        f, told = follower()
        now = [time.time()]
        f.clock = lambda: now[0]
        kinds = []
        f.listen(lambda e: kinds.append(e["kind"]))
        try:
            await inbox(f, s)
            assert await until(lambda: fake.streams == 1)
            await fake.events.put({"id": "e1", "type": "session.execution.succeeded", "data": {"sessionID": s.id}})
            assert await until(lambda: len(told) == 1)
            first = [o for _, o in told]
            now[0] += follow.HELD_SECS + 1
            for _ in range(2):
                await inbox(f, s)
            return first, kinds, [o for _, o in told].count("finished")
        finally:
            await stop(f)
            await oc.service.close()
            await runner.cleanup()

    assert asyncio.run(go()) == (want, ["partial"], 1)
