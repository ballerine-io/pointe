"""A spoken yes answers only the request whose read-out it follows. The daemon's own fixed lines (a memory answer, an
agent's reply or error in a direct conversation, a setting changed by voice) are not about that request: said after
its read-out, they close the window as any other speech does, and the request is read again before a yes counts.
Only a line about that same request ("Is that a yes?", "I need the yes after I finish") keeps it; the idle reminder,
which names the session and not the action, closes it too.

uv run pytest -q tests/test_yes_window_fixed_lines.py
"""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).parent))

from test_orchestrator import _read_out_setup, d, verdicts, with_permission  # noqa: E402,F401  (d is the daemon fixture)


def _read_in_full(d, active):  # noqa: F811
    active.permission_read_at = active.permission_delivered_at = d.time.time() - 60
    d.state.conn.injector.bot_started_at = active.permission_delivered_at + 0.1  # the read-out, and nothing since


@pytest.mark.parametrize("line", ["You told me the staging database is read only on Fridays.",
                                  "atlas: the build failed with exit code 2.", "Stopped.", "Okay, I won't join new sessions."])
def test_a_fixed_line_about_something_else_closes_the_window(d, monkeypatch, line):  # noqa: F811
    active, posts, said = _read_out_setup(d, monkeypatch)
    _read_in_full(d, active)
    asyncio.run(d._say_fixed(line))
    asyncio.run(d.on_user_utterance("Yes."))
    assert verdicts(posts) == [] and said[-1] != line and "rm -rf build" in said[-1]  # read again first


def test_a_fixed_line_about_the_request_keeps_its_window(d, monkeypatch):  # noqa: F811
    active, posts, said = _read_out_setup(d, monkeypatch)
    _read_in_full(d, active)
    asyncio.run(d._say_fixed("Is that a yes?", active.permission_id))
    asyncio.run(d.on_user_utterance("Yes."))
    assert verdicts(posts) == [{"request_id": "p1", "behavior": "allow"}]


def test_a_line_about_another_request_closes_the_window(d, monkeypatch):  # noqa: F811
    active, posts, said = _read_out_setup(d, monkeypatch)
    _read_in_full(d, active)
    asyncio.run(d._say_fixed("Is that a yes?", "p0"))  # an earlier request's line, said late
    asyncio.run(d.on_user_utterance("Yes."))
    assert verdicts(posts) == [] and "rm -rf build" in said[-1]


def test_another_sessions_answer_said_after_the_read_out_closes_the_window(d, monkeypatch):  # noqa: F811
    """The answer to one session's request ("Approved.") is not the other's read-out: a yes after it is not for it."""
    active, posts, said = _read_out_setup(d, monkeypatch)
    other = next(s for s in d.REGISTRY.sessions.values() if s is not active)

    async def go():
        with_permission(other, "p2", delivered_at=float("inf"))
        other.permission_answer = asyncio.get_running_loop().create_future()
        d.attention.open_permission(d.ATTENTION, other, "p2", "Bash", '{"command": "ls"}', None)
        _read_in_full(d, active)
        assert await d._apply_answer(other, "p2", "allow", "tapped")
        assert other.permission_answer.result() == "allow" and said[-1] == "Approved."
        await d.on_user_utterance("Yes.")

    asyncio.run(go())
    assert verdicts(posts) == [] and "rm -rf build" in said[-1]


def _early_yes(d):  # noqa: F811
    """A yes begun over the end of the read-out: Pointe asks for it again, in a line about this request."""
    d.ECHO.stopped_at = d.time.time() - 3
    d.state.user_started_at = d.ECHO.stopped_at - 1
    asyncio.run(d.on_user_utterance("yes please"))


def _yes_now(d):  # noqa: F811
    d.ECHO.stopped_at = d.time.time() - 5
    d.state.user_started_at, d.state.words_began_at = d.time.time() - 1, None
    asyncio.run(d.on_user_utterance("Yes."))


def test_the_yes_asked_for_again_after_an_early_one_answers_the_request(d, monkeypatch):  # noqa: F811
    active, posts, said = _read_out_setup(d, monkeypatch)
    _early_yes(d)
    assert said == ["I need the yes after I finish. Say it again."] and verdicts(posts) == []
    _yes_now(d)
    assert verdicts(posts) == [{"request_id": "p1", "behavior": "allow"}]


def test_cutting_the_line_that_asks_for_the_yes_again_keeps_the_window(d, monkeypatch):  # noqa: F811
    """The second half of a split answer cuts that line: the request itself was heard, and is not read again."""
    active, posts, said = _read_out_setup(d, monkeypatch)
    _early_yes(d)
    d._read_out_cut_off()
    _yes_now(d)
    assert verdicts(posts) == [{"request_id": "p1", "behavior": "allow"}]


def test_cutting_a_line_about_something_else_closes_the_window(d, monkeypatch):  # noqa: F811
    active, posts, said = _read_out_setup(d, monkeypatch)
    _read_in_full(d, active)
    d.state.last_line_id = d.keeps("p0")  # a line about an earlier request was being said
    d._read_out_cut_off()
    assert active.permission_delivered_at == float("inf")


def test_the_reminder_said_by_the_daemon_closes_the_window_of_even_the_one_request_read_in_full(d, monkeypatch):  # noqa: F811
    active, posts, said = _read_out_setup(d, monkeypatch)
    _read_in_full(d, active)
    monkeypatch.setattr(d, "pick_nudge", lambda *a: active)
    monkeypatch.setattr(d.state, "connected_at", 0.0)
    real_sleep = asyncio.sleep

    async def one_round(seconds):
        if said:
            raise asyncio.CancelledError
        await real_sleep(0)

    monkeypatch.setattr(d.asyncio, "sleep", one_round)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(d._nudger())
    assert said == [f"{d._spoken_names(active.name)}'s still waiting on your yes or no."]
    d.state.conn.injector.bot_started_at = d.time.time()  # the reminder is being said
    _yes_now(d)
    assert verdicts(posts) == [] and "rm -rf build" in said[-1]  # the request again: the yes after it counts
    d.state.conn.injector.bot_started_at = d.time.time()
    _yes_now(d)
    assert verdicts(posts) == [{"request_id": "p1", "behavior": "allow"}]


def test_a_request_whose_id_is_the_fixed_lines_own_is_never_opened_by_a_fixed_line(d, monkeypatch):  # noqa: F811
    """A channel names its requests as it likes: one named like the id fixed lines are spoken with stays unread."""
    active, posts, said = _read_out_setup(d, monkeypatch)
    with_permission(active, d.FIXED_LINE, delivered_at=float("inf"))
    asyncio.run(d._say_fixed("You told me the staging database is read only on Fridays."))
    assert active.permission_delivered_at == float("inf")
