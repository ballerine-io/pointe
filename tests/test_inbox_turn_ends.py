"""Finished and failed turns in the inbox, whatever else goes on (docs/features/inbox.md): each turn once, also when a
call, a night shift or a side chat starts or stops in the middle of it; an error once, with its own words; a closed
terminal not at all. A session joins by its own route (POST /voice/register), its record grows as its agent would write
it, the daemon's own round finds it, and GET /voice/inbox is read. Nothing is handed to the feed. No agent runs.

uv run --locked pytest -q tests/test_inbox_turn_ends.py
"""

import asyncio
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe import follow, since  # noqa: E402
from pointe.harnesses import claude_code  # noqa: E402
from pointe.harnesses.claude_code import ClaudeCode  # noqa: E402
from test_follow_inbox import background, report, turn, write  # noqa: E402
from test_hold_agents import _close_codex, _codex, cx_fake, h  # noqa: E402,F401  (fixtures)
from test_hold_without_call import client, until  # noqa: E402
from test_inbox_auto_mode import codex_ends, shown  # noqa: E402
from test_orchestrator import d, fake_conn  # noqa: E402,F401  (d is a fixture)


@pytest.fixture
def pointe(h, monkeypatch, tmp_path):  # noqa: F811
    async def digest(session, text):
        return {}

    monkeypatch.setitem(h.harnesses._HARNESSES, "claude-code", ClaudeCode())
    monkeypatch.setattr(h, "_digest_turn", digest)
    monkeypatch.setattr(h, "SINCE_ENDS", since.Ends(tmp_path / "since-ends.json"))
    monkeypatch.setattr(follow, "INBOX_POLL_SECS", 0.05)
    monkeypatch.setattr(follow, "ALIVE_EVERY_SECS", 0.05)
    h.record = tmp_path / "projects" / "-repo" / "cc-1.jsonl"
    h.record.parent.mkdir(parents=True)
    h.record.touch()
    return h


async def join(d, pid, *entries, **body):  # noqa: F811
    """What /pointe:voice, or the SessionStart hook, posts."""
    write(d.record, entries)
    async with client(d, cli=True) as c:
        r = await c.post("/voice/register", json={"id": "cc-1", "name": "billing", "cwd": str(d.record.parent), "pid": pid,
                                                  "transcript": str(d.record), "entrypoint": "cli",
                                                  "home": str(d.record.parents[2]), **body})
        assert r.status_code == 200
    return d.REGISTRY.sessions["cc-1"]


async def leave(d) -> None:  # noqa: F811
    d.REGISTRY.sessions.clear()
    d.state.conn = None
    await d._follow(set())


def rows(got: dict) -> tuple:
    return [(g["session"], g["turns"]) for g in got["done"]], [(g["session"], g["turns"]) for g in got["failed"]]


def run(d, go):  # noqa: F811
    async def whole():
        try:
            return await go()
        finally:
            await leave(d)

    return asyncio.run(whole())


@pytest.fixture
def alive():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    yield child
    child.kill()
    child.wait()


# ---------- each of the three comes and goes ----------

@asynccontextmanager
async def call(d, s):  # noqa: F811
    d.state.conn = fake_conn()
    await d._liveness_round()
    worker = [asyncio.create_task(c) for c in d.harnesses.of(s).watch(s, d.feed)]
    await asyncio.sleep(0.4)
    yield
    for t in worker:
        t.cancel()
    await asyncio.gather(*worker, return_exceptions=True)
    d.state.conn = None
    await d._liveness_round()


@asynccontextmanager
async def night(d, s):  # noqa: F811
    real, d._night_fronts = d._night_fronts, lambda shift: {s.id}
    try:
        await d._liveness_round()
        await asyncio.sleep(0.4)
        assert s.id in d._NIGHT_WATCH, "its full watcher runs, as on a shift"
        yield
    finally:
        d._night_fronts = real
        await d._liveness_round()


@asynccontextmanager
async def chat(d, s):  # noqa: F811
    real = d.SIDE.following
    d.SIDE.following = lambda: {s.id}
    try:
        await d._liveness_round()
        await asyncio.sleep(0.4)
        assert s.id in d._NIGHT_WATCH, "its full watcher runs, as in a chat"
        yield
    finally:
        d.SIDE.following = real
        await d._liveness_round()


@pytest.mark.parametrize("other", [call, night, chat])
@pytest.mark.parametrize("end,want", [("finished", ([("billing", 4)], [])), ("failed", ([], [("billing", 4)]))])
def test_each_turn_is_there_once_whatever_starts_or_stops_in_it(pointe, alive, other, end, want):
    async def go():
        s = await join(pointe, alive.pid)
        await pointe._liveness_round()
        before, inside, across, after = (turn(n, end) for n in range(1, 5))
        write(pointe.record, before[:1])
        async with other(pointe, s):  # it starts in the middle of a turn
            write(pointe.record, before[1:])
            await asyncio.sleep(0.5)
            write(pointe.record, inside)
            await asyncio.sleep(0.5)
            write(pointe.record, across[:1])
            await asyncio.sleep(0.2)
        write(pointe.record, across[1:])  # and stops in the middle of another
        await asyncio.sleep(0.3)
        write(pointe.record, after)
        await asyncio.sleep(0.3)
        return rows(await shown(pointe))

    assert run(pointe, go) == want


@pytest.mark.parametrize("gap", [0.0, 0.1, 0.3, 0.6, 1.2])
@pytest.mark.parametrize("way", ["a call starts", "a call ends"])
def test_a_turn_that_ends_as_a_call_starts_or_ends_is_there_once(pointe, alive, way, gap):
    async def go():
        s = await join(pointe, alive.pid)
        await pointe._liveness_round()
        one = turn(1)
        write(pointe.record, one[:1])

        async def ends():
            await asyncio.sleep(gap)
            write(pointe.record, one[1:])

        if way == "a call starts":
            ending = asyncio.create_task(ends())
            async with call(pointe, s):
                await ending
                await asyncio.sleep(1.2)
        else:
            async with call(pointe, s):
                ending = asyncio.create_task(ends())
                await asyncio.sleep(0.3)
            await ending
        await asyncio.sleep(0.4)
        return rows(await shown(pointe))

    assert run(pointe, go) == ([("billing", 1)], [])


@pytest.mark.parametrize("status,want", [("completed", (1, 0)), ("failed", (0, 1)), ("interrupted", (0, 0))])
def test_a_codex_turn_across_the_start_of_a_call_is_there_once(pointe, monkeypatch, cx_fake, status, want):  # noqa: F811
    fake = cx_fake()

    async def go():
        cx, s = await _codex(pointe, monkeypatch, fake)
        try:
            await pointe._liveness_round()
            async with call(pointe, s):
                await codex_ends(fake, status)()
                await asyncio.sleep(1.0)
            done, failed = rows(await shown(pointe))
            return sum(n for _, n in done), sum(n for _, n in failed)
        finally:
            await leave(pointe)
            await _close_codex(pointe, cx, fake)

    assert asyncio.run(go()) == want


# ---------- the turn a session joins in, and leaves in ----------

def test_the_turn_that_ran_the_join_is_not_listed_and_the_next_is(pointe, alive):
    async def go():
        joining = turn(1)
        await join(pointe, alive.pid, *joining[:1])
        write(pointe.record, joining[1:])
        await asyncio.sleep(0.3)
        first = rows(await shown(pointe))
        write(pointe.record, turn(2))
        await asyncio.sleep(0.3)
        return first, rows(await shown(pointe))

    assert run(pointe, go) == (([], []), ([("billing", 1)], []))


@pytest.mark.parametrize("stopped", [False, True], ids=["joined by its start hook", "the join turn was interrupted"])
def test_the_first_real_turn_is_listed(pointe, alive, stopped):
    async def go():
        if stopped:
            await join(pointe, alive.pid, turn(1)[0])
            write(pointe.record, [{"type": "user", "uuid": "i", "message": {"content": "[Request interrupted by user]"}}])
        else:
            await join(pointe, alive.pid, auto=True)
        await asyncio.sleep(0.2)
        write(pointe.record, turn(2))
        await asyncio.sleep(0.3)
        return rows(await shown(pointe))

    assert run(pointe, go) == ([("billing", 1)], [])


@pytest.mark.parametrize("resumed", ["killed in a turn", "left with /exit"])
def test_the_first_turn_of_a_resumed_session_is_listed(pointe, alive, resumed):
    """Its record ends as if a turn ran, but its start hook joined it, not /pointe:voice in a turn."""
    old = time.time() - 3600
    past = turn(1, "working", at=old) if resumed == "killed in a turn" else [
        *turn(1, at=old), {"type": "user", "uuid": "c1", "message": {"content": "<command-name>/exit</command-name>"}},
        {"type": "user", "uuid": "c2", "message": {"content": "<local-command-stdout>Goodbye!</local-command-stdout>"}}]

    async def go():
        await join(pointe, alive.pid, *past, auto=True)
        await asyncio.sleep(0.2)
        write(pointe.record, turn(2))
        await asyncio.sleep(0.3)
        return rows(await shown(pointe))

    assert run(pointe, go) == ([("billing", 1)], [])


@pytest.mark.parametrize("last,want", [(turn(1, "working"), ([], [])), (turn(1), ([("billing", 1)], [])),
                                       (turn(1)[:2], ([("billing", 1)], [])),
                                       (turn(1, "failed"), ([], [("billing", 1)]))],
                         ids=["working", "finished", "answered, its end not written", "failed"])
def test_closing_the_terminal_is_no_failure_and_loses_no_ended_turn(pointe, alive, monkeypatch, last, want):
    """The session is taken off in the same round its exit is seen. It keeps its name, and "Since you were last here"
    says the same."""
    async def go():
        await join(pointe, alive.pid)
        await pointe._liveness_round()
        await asyncio.sleep(0.2)
        monkeypatch.setattr(follow, "INBOX_POLL_SECS", 1.5)  # as shipped: the round comes before the watcher looks again
        await asyncio.sleep(0.2)
        write(pointe.record, last)
        alive.kill()
        alive.wait()
        await pointe._liveness_round()
        assert "cc-1" not in pointe.REGISTRY.sessions
        block = await pointe._since_block(at=time.time() - 60)
        assert bool(block["failed"]) == bool(want[1]) and bool(block["finished"]) == bool(want[0])
        return rows(await shown(pointe))

    assert run(pointe, go) == want


@pytest.mark.parametrize("on", ["no call", "a call"])
def test_a_session_with_a_dev_server_left_running_is_listed(pointe, alive, on):
    async def go():
        s = await join(pointe, alive.pid)
        await pointe._liveness_round()
        one = turn(1)
        entries = [one[0], *background("Bash"), *one[1:], *turn(2)]
        if on == "a call":
            async with call(pointe, s):
                write(pointe.record, entries)
                await asyncio.sleep(0.5)
        else:
            write(pointe.record, entries)
            await asyncio.sleep(0.4)
        return rows(await shown(pointe))

    assert run(pointe, go) == ([("billing", 2)], [])


def test_a_session_whose_background_agent_runs_is_listed_once_it_reported(pointe, alive):
    async def go():
        await join(pointe, alive.pid)
        await pointe._liveness_round()
        one = turn(1, pendingBackgroundAgentCount=1)
        write(pointe.record, [one[0], *background("Agent"), *one[1:]])
        await asyncio.sleep(0.4)
        held = rows(await shown(pointe))
        write(pointe.record, [report(), *turn(2)[1:]])
        await asyncio.sleep(0.4)
        return held, rows(await shown(pointe))

    assert run(pointe, go) == (([], []), ([("billing", 1)], []))


def test_a_session_whose_background_agent_died_is_listed_in_the_end(pointe, alive, monkeypatch):
    monkeypatch.setattr(follow, "HELD_SECS", 0.6)

    async def go():
        await join(pointe, alive.pid)
        await pointe._liveness_round()
        one = turn(1, pendingBackgroundAgentCount=1)
        write(pointe.record, [one[0], *background("Agent"), *one[1:]])
        await asyncio.sleep(0.2)
        held = rows(await shown(pointe))
        await asyncio.sleep(0.8)
        for _ in range(2):
            await pointe._liveness_round()
        return held, rows(await shown(pointe))

    assert run(pointe, go) == (([], []), ([("billing", 1)], []))


# ---------- what the inbox says of a failed turn ----------

def test_an_error_is_one_row_a_session_with_its_last_time_kept_over_a_restart_and_not_working(pointe, alive, monkeypatch):
    async def go():
        began = time.time()
        await join(pointe, alive.pid)
        await pointe._liveness_round()
        write(pointe.record, [*turn(1, "failed"), *turn(2, "failed")])
        assert await until(lambda: len(pointe.SINCE_ENDS.all()) == 2)
        monkeypatch.setattr(pointe, "SINCE_ENDS", since.Ends(pointe.SINCE_ENDS.path))
        await pointe._liveness_round()
        got = await shown(pointe)
        [row] = got["failed"]
        assert set(row) == {"session", "session_id", "machine", "turns", "last_at"} and began <= row["last_at"] <= time.time()
        assert (row["session"], row["turns"]) == ("billing", 2) and got["done"] == []
        assert got["working"] == [] and got["needs_you"] == []
        async with client(pointe, cli=True) as c:
            assert (await c.get(f"/voice/inbox?since={time.time() + 0.0}")).json()["failed"] == []

    run(pointe, go)


@pytest.mark.parametrize("end,still", [("working", True), ("finished", False), ("failed", False)])
def test_the_record_of_a_turn_that_stopped_on_an_error_is_not_read_as_an_open_turn(tmp_path, end, still):
    """With no call the housekeeping reads Working from the record's end, also after the follower said the turn failed."""
    record = tmp_path / "cc-1.jsonl"
    write(record, turn(1, end)[:2])
    assert claude_code.turn_open(str(record)) is still
