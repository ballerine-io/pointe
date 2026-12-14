"""An answer given through Pointe in the second after the request was answered at the agent's own prompt (the hold
looks once a second) was delivered to a hold nobody waited on any more, and recorded and said as Approved. It is
now checked as it is delivered: the record and the voice say it was answered in its terminal, and nothing more.

uv run pytest -q tests/test_answered_at_its_prompt.py
"""

import asyncio
import sys
import tempfile
from pathlib import Path

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).parent))

from pointe import approvals  # noqa: E402
from test_orchestrator import add, d, fake_conn  # noqa: E402,F401  (d is the daemon fixture)


def _world(d, monkeypatch):  # noqa: F811
    monkeypatch.setattr(d, "ATTENTION", d.attention.Store(Path(tempfile.mkdtemp(prefix="pointe-attention-"))))
    shop = add(d, "s1", "shop")
    said, lines = [], []

    async def say(text):
        said.append(str(text))

    monkeypatch.setattr(d, "say", say)
    sink = d.logger.add(lambda m: lines.append(m.record["message"]), level="INFO")
    return shop, said, lines, lambda: d.logger.remove(sink)


async def _held(d, shop, there):  # noqa: F811
    """The request held as a harness's hook holds it, and then answered at its own prompt: the hold has not looked yet."""
    async def gone():
        return there[0]

    d.state.conn = fake_conn()
    hold = asyncio.create_task(d._harness_permission(shop, "Bash", {"command": "npm test", "description": "Tests"}, gone))
    for _ in range(300):
        if shop.permission_id:
            break
        await asyncio.sleep(0.01)
    assert shop.permission_id
    there[0] = True
    return hold, shop.permission_id


def test_an_owners_answer_just_after_the_terminal_answered_is_not_recorded_as_given(d, monkeypatch):  # noqa: F811
    shop, said, lines, stop = _world(d, monkeypatch)

    async def go():
        hold, request_id = await _held(d, shop, [False])
        took = await d._apply_answer(shop, request_id, "allow", "user said: 'yes'")
        return took, await asyncio.wait_for(hold, 3)

    try:
        took, verdict = asyncio.run(go())
    finally:
        stop()
    assert (took, verdict) == (False, None)  # the hold went back to its prompt, which had its answer
    assert not [line for line in lines if line.startswith(approvals.MARK)]
    assert not approvals.read([], state=d.ATTENTION.path.parent)
    assert any("already answered in its own terminal" in text for text in said) and shop.permission_id is None


def test_an_owners_answer_while_the_hold_still_waits_is_delivered(d, monkeypatch):  # noqa: F811
    shop, said, lines, stop = _world(d, monkeypatch)

    async def go():
        there = [False]
        hold, request_id = await _held(d, shop, there)
        there[0] = False
        took = await d._apply_answer(shop, request_id, "allow", "user said: 'yes'")
        return took, await asyncio.wait_for(hold, 3)

    try:
        took, verdict = asyncio.run(go())
    finally:
        stop()
    assert (took, verdict) == (True, "allow")
    assert [line for line in lines if line.startswith(approvals.MARK)]


def test_a_persons_answer_just_after_the_terminal_answered_is_not_recorded_as_given(d, monkeypatch):  # noqa: F811
    shop, said, lines, stop = _world(d, monkeypatch)

    async def go():
        hold, request_id = await _held(d, shop, [False])
        took = await d._person_answered(shop, request_id, "allow", "tap", {"id": "p1", "name": "Dana"}, "100.64.0.7")
        return took, await asyncio.wait_for(hold, 3)

    try:
        took, verdict = asyncio.run(go())
    finally:
        stop()
    assert (took, verdict) == (False, None)
    assert not [line for line in lines if line.startswith(approvals.MARK)]


def test_an_answer_for_a_hold_that_ended_meanwhile_is_not_recorded_as_given(d, monkeypatch):  # noqa: F811
    shop, said, lines, stop = _world(d, monkeypatch)

    async def go():
        hold, request_id = await _held(d, shop, [False])
        shop.permission_answer.set_result(None)  # the call ended: the hold hands it back (_hand_prompts_back)
        took = await d._apply_answer(shop, request_id, "allow", "user said: 'yes'")
        return took, await asyncio.wait_for(hold, 3)

    try:
        took, verdict = asyncio.run(go())
    finally:
        stop()
    assert (took, verdict) == (False, None)
    assert not [line for line in lines if line.startswith(approvals.MARK)]


def test_a_hold_that_ended_is_said_as_waiting_in_its_terminal_not_as_answered_there(d, monkeypatch):  # noqa: F811
    shop, said, lines, stop = _world(d, monkeypatch)

    async def go():
        hold, request_id = await _held(d, shop, [False])
        shop.permission_answer.set_result(None)
        await d._apply_answer(shop, request_id, "allow", "user said: 'yes'")
        await asyncio.wait_for(hold, 3)

    try:
        asyncio.run(go())
    finally:
        stop()
    assert any("went back to its terminal" in text for text in said) and not any("already answered" in t for t in said)


def test_a_channel_request_after_an_earlier_hold_is_delivered_to_its_channel(d, monkeypatch):  # noqa: F811
    """The session's last hold left its finished wait behind: it says nothing about a channel's request."""
    shop, said, lines, stop = _world(d, monkeypatch)
    posts = []

    async def channel(session, path, body):
        posts.append(body)
        return True

    monkeypatch.setattr(d, "post_channel", channel)

    async def go():
        there = [False]
        hold, request_id = await _held(d, shop, there)
        there[0] = False
        assert await d._apply_answer(shop, request_id, "deny", "tapped")
        await asyncio.wait_for(hold, 3)
        assert shop.permission_answer.done()  # left behind
        shop.channel_url, shop.permission_id = "http://127.0.0.1:9", "c1"
        return await d._apply_answer(shop, "c1", "allow", "tapped")

    try:
        took = asyncio.run(go())
    finally:
        stop()
    assert took is True and posts == [{"request_id": "c1", "behavior": "allow"}]
